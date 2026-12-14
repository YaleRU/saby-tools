#!/usr/bin/env python3
"""saby-tools: настройка MCP-серверов и окружения разработчика Saby.

  saby-tools init                 спросить логины/пароли/токены и сохранить в каталог пользователя
  saby-tools set KEY [VALUE]      поменять одну настройку (секрет без VALUE спрашивается скрыто)
  saby-tools show                 показать настройки (секреты замаскированы)
  saby-tools paths                где лежат настройки
  saby-tools ca-fetch [HOST]      скачать цепочку корпоративного CA Тензора (нужен VPN)
  saby-tools mcp-config [--client cursor|claude|vscode] [--write [PATH]]
                                  сгенерировать конфиг MCP-клиента (без секретов внутри)
  saby-tools run-mcp saby|jenkins|tensor-search|sabyverter [--http]
                                  запустить MCP-сервер (это команда для mcp.json)
  saby-tools jenkins TOOL [JSON]  вызвать инструмент Jenkins MCP
  saby-tools doctor               проверить всё и подсказать, что чинить
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.parse
from pathlib import Path

import sabycfg

SERVERS = ("saby-tasks", "jenkins", "tensor-search", "sabyverter")


# ---------------------------------------------------------------- init / set / show
def cmd_init(args: list[str]) -> int:
    non_interactive = "--non-interactive" in args
    s = sabycfg.load_settings()
    print(f"Настройки: {sabycfg.config_dir()}")
    for key, prompt, required in sabycfg.INIT_FIELDS:
        cur = s.get(key, "")
        if non_interactive:
            continue
        secret = key in sabycfg.SECRET_KEYS
        hint = " [задано, Enter — оставить]" if cur and secret else (f" [{cur}]" if cur else "")
        val = (getpass.getpass if secret else input)(f"{prompt}{hint}: ").strip()
        if val:
            sabycfg.set_value(key, val)
        elif required and not cur:
            print(f"  ! {key} пока не задан, его можно задать позже: saby-tools set {key}")
    return cmd_show([])


def cmd_set(args: list[str]) -> int:
    if not args:
        print("usage: saby-tools set KEY [VALUE]   (пустое значение удаляет ключ)")
        return 64
    key = args[0]
    if len(args) > 1:
        if key in sabycfg.SECRET_KEYS:
            print("Секрет в аргументах виден в списке процессов; лучше `saby-tools set KEY` без значения.",
                  file=sys.stderr)
        val = args[1]
    else:
        val = (getpass.getpass if key in sabycfg.SECRET_KEYS else input)(f"{key}: ").strip()
    path = sabycfg.set_value(key, val)
    print(f"{key} -> {path}")
    return 0


def cmd_show(args: list[str]) -> int:
    s = sabycfg.load_settings()
    keys = [k for k, _, _ in sabycfg.INIT_FIELDS] + list(sabycfg.DEFAULTS) + [
        k for k in sorted(s) if k.startswith("VPN_") and k not in ("VPN_LOGIN", "VPN_PASSWORD")]
    seen = set()
    for k in keys:
        if k in seen:
            continue
        seen.add(k)
        print(f"  {k:24} {sabycfg.mask(k, s.get(k))}")
    ca = sabycfg.ca_file(s)
    print(f"  {'CA':24} {ca if ca else '(нет; saby-tools ca-fetch)'}")
    return 0


def cmd_paths(args: list[str]) -> int:
    print(f"repo     {sabycfg.REPO}")
    print(f"config   {sabycfg.config_file()}")
    print(f"secrets  {sabycfg.secrets_file()}")
    print(f"ca       {sabycfg.config_dir() / 'corp-ca.pem'}")
    print(f"vpn      {sabycfg.config_dir() / 'vpn'}")
    return 0


# ---------------------------------------------------------------- CA
def fetch_chain(host: str, port: int = 443, timeout: float = 15) -> list[bytes]:
    """Цепочка сертификатов сервера (DER) без проверки доверия: Python 3.13+."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with ctx.wrap_socket(raw, server_hostname=host) as tls:
            if not hasattr(tls, "get_unverified_chain"):
                raise RuntimeError("нужен Python 3.13+ (uv run --python 3.13)")
            return [c if isinstance(c, bytes) else c.public_bytes(ssl._ssl.ENCODING_DER)
                    for c in tls.get_unverified_chain()]


def cmd_ca_fetch(args: list[str]) -> int:
    host = args[0] if args else urllib.parse.urlparse(sabycfg.load_settings()["JENKINS_URL"]).hostname
    chain = fetch_chain(host)
    if len(chain) < 2:
        print(f"Сервер {host} отдал {len(chain)} сертификат(ов), цепочки нет.")
        return 1
    pems = [ssl.DER_cert_to_PEM_cert(der) for der in chain[1:]]  # без листового сертификата сервера
    out = sabycfg.config_dir() / "corp-ca.pem"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(pems), encoding="ascii")
    root = hashlib.sha256(chain[-1]).hexdigest().upper()
    print(f"Сохранено {len(pems)} сертификат(ов) CA с {host} в {out}")
    print(f"SHA-256 последнего (корневого) сертификата: {':'.join(root[i:i+2] for i in range(0, 64, 2))}")
    print("Сверьте отпечаток с корпоративным корневым CA Тензора (доверие при первом подключении).")
    return 0


# ---------------------------------------------------------------- MCP config
def _launcher() -> tuple[str, list[str]]:
    py = sabycfg.load_settings().get("SABY_MCP_PYTHON", "3.13")
    return "uv", ["run", "--no-project", "--quiet", "--python", py, str(sabycfg.REPO / "tools" / "saby_tools.py"),
                  "run-mcp"]


def mcp_config(client: str = "cursor") -> dict:
    cmd, base = _launcher()
    servers = {}
    for name in SERVERS:
        entry = {"command": cmd, "args": base + [name]}
        if client == "vscode":
            entry = {"type": "stdio", **entry}
        servers[name] = entry
    return {"servers": servers} if client == "vscode" else {"mcpServers": servers}


def default_config_path(client: str) -> Path:
    home = Path.home()
    if client == "cursor":
        return home / ".cursor" / "mcp.json"
    if client == "claude":
        if sys.platform == "win32":
            return Path(os.environ.get("APPDATA", home)) / "Claude" / "claude_desktop_config.json"
        if sys.platform == "darwin":
            return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return home / ".config" / "Claude" / "claude_desktop_config.json"
    return Path.cwd() / ".vscode" / "mcp.json"


def merge_config(path: Path, generated: dict) -> Path | None:
    """Добавляет/обновляет только наши три сервера, остальное не трогает. Делает .bak."""
    backup = None
    data: dict = {}
    if path.exists():
        text = path.read_text(encoding="utf-8")
        data = json.loads(text) if text.strip() else {}
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
    key = next(iter(generated))
    data.setdefault(key, {}).update(generated[key])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return backup


def cmd_mcp_config(args: list[str]) -> int:
    client, write, target = "cursor", False, None
    it = iter(args)
    for a in it:
        if a == "--client":
            client = next(it)
        elif a == "--write":
            write = True
        elif write and target is None:
            target = Path(a)
    if client not in ("cursor", "claude", "vscode"):
        print("client: cursor | claude | vscode")
        return 64
    gen = mcp_config(client)
    if not write:
        print(json.dumps(gen, ensure_ascii=False, indent=2))
        return 0
    path = target or default_config_path(client)
    backup = merge_config(path, gen)
    print(f"Записано: {path}" + (f" (копия: {backup})" if backup else ""))
    return 0


# ---------------------------------------------------------------- run MCP servers
def _node_env(s: dict) -> dict:
    env = dict(os.environ)
    ca = sabycfg.ca_file(s)
    if ca and ca.exists():
        env["NODE_EXTRA_CA_CERTS"] = str(ca)
    return env


def _run(argv: list[str], env: dict) -> int:
    exe = shutil.which(argv[0])
    if not exe:
        print(f"saby-tools: не найден {argv[0]} в PATH", file=sys.stderr)
        return 127
    return subprocess.call([exe] + argv[1:], env=env)


def cmd_run_mcp(args: list[str]) -> int:
    if not args or args[0] not in SERVERS + ("saby",):
        print("usage: saby-tools run-mcp saby-tasks|jenkins|tensor-search|sabyverter [--http]", file=sys.stderr)
        return 64
    name = "saby-tasks" if args[0] == "saby" else args[0]
    s = sabycfg.load_settings()
    if name == "saby-tasks":
        env = {k: v for k, v in os.environ.items() if not k.startswith(("JENKINS_", "VPN_"))}
        for k, v in s.items():
            if k.startswith("SABY_") and not k.startswith("SABY_TOOLS_"):
                env[k] = v
        env.pop("SABY_ENV_FILE", None)
        if "--http" in args:
            if not env.get("SABY_MCP_TOKEN"):
                env["SABY_MCP_TOKEN"] = secrets.token_urlsafe(32)
                sabycfg.set_value("SABY_MCP_TOKEN", env["SABY_MCP_TOKEN"])
                print(f"SABY_MCP_TOKEN создан и сохранён в {sabycfg.secrets_file()}", file=sys.stderr)
            env["SABY_MCP_TRANSPORT"] = "http"
        missing = [k for k in ("SABY_LOGIN", "SABY_PASSWORD") if not env.get(k)]
        if missing:
            print(f"saby-tools: не заданы {', '.join(missing)} (saby-tools init)", file=sys.stderr)
            return 2
        py = s.get("SABY_MCP_PYTHON", "3.13")
        return _run(["uv", "run", "--quiet", "--python", py, str(sabycfg.REPO / "saby-mcp" / "server.py")], env)
    env = _node_env(s)
    if name == "jenkins":
        user, token = s.get("JENKINS_USER"), s.get("JENKINS_API_TOKEN")
        if not user or not token:
            print("saby-tools: не заданы JENKINS_USER / JENKINS_API_TOKEN (saby-tools init)", file=sys.stderr)
            return 2
        import base64
        # Значение заголовка передаётся через окружение, а не в аргументах: его не видно в списке процессов.
        env["SABY_TOOLS_JENKINS_AUTH"] = "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()
        return _run(["npx", "-y", "mcp-remote", s["JENKINS_MCP_URL"], "--transport", "http-only",
                     "--header", "Authorization:${SABY_TOOLS_JENKINS_AUTH}"], env)
    if name == "sabyverter":
        # conv.tensor.ru: без авторизации, конфиг с сайта сервиса — {"mcpServers": {"sabyverter": {"url": "https://conv.tensor.ru/mcp"}}}
        return _run(["npx", "-y", "mcp-remote", s["SABYVERTER_MCP_URL"], "--transport", "http-only"], env)
    return _run(["npx", "-y", "mcp-remote", s["TENSOR_SEARCH_MCP_URL"], "--transport", "http-only"], env)


def cmd_jenkins(args: list[str]) -> int:
    import jenkins_mcp
    return jenkins_mcp.main(args)


# ---------------------------------------------------------------- doctor
def cmd_doctor(args: list[str]) -> int:
    s = sabycfg.load_settings()
    fails = 0
    warns = 0

    def rep(level: str, what: str, hint: str = ""):
        nonlocal fails, warns
        fails += level == "FAIL"
        warns += level == "WARN"
        print(f"[{level:4}] {what}" + (f"  → {hint}" if hint else ""))

    rep("OK" if sys.version_info >= (3, 11) else "FAIL", f"Python {sys.version.split()[0]}")
    for tool, why in (("uv", "запуск saby-mcp"), ("node", "Jenkins/tensor-search/sabyverter MCP"), ("npx", "mcp-remote")):
        rep("OK" if shutil.which(tool) else ("FAIL" if tool == "uv" else "WARN"), f"{tool}: {shutil.which(tool) or 'нет'}",
            "" if shutil.which(tool) else f"нужен для: {why}")
    rep("OK" if sabycfg.config_file().exists() else "WARN", f"config: {sabycfg.config_file()}",
        "" if sabycfg.config_file().exists() else "saby-tools init")
    sf = sabycfg.secrets_file()
    if sf.exists() and os.name == "posix" and (sf.stat().st_mode & 0o077):
        rep("WARN", f"права {sf} шире 0600", f"chmod 600 {sf}")
    for key, _, required in sabycfg.INIT_FIELDS:
        if s.get(key):
            rep("OK", f"{key} задан")
        elif required:
            rep("WARN", f"{key} не задан", f"saby-tools set {key}")
    rep("OK" if (sabycfg.REPO / "saby-mcp" / "server.py").exists() else "FAIL", "saby-mcp/server.py на месте")
    ca = sabycfg.ca_file(s)
    rep("OK" if ca and ca.exists() else "WARN", f"корпоративный CA: {ca or 'нет'}",
        "" if ca else "saby-tools ca-fetch (при поднятом VPN); на Windows CA обычно уже в системном хранилище")

    vpn_ok = True
    for url in (s["JENKINS_URL"], s["TENSOR_SEARCH_MCP_URL"], s["SABYVERTER_MCP_URL"]):
        host = urllib.parse.urlparse(url).hostname
        try:
            ip = socket.gethostbyname(host)
            with socket.create_connection((ip, 443), timeout=5):
                rep("OK", f"{host} → {ip}:443 доступен")
        except OSError as e:
            vpn_ok = False
            rep("FAIL", f"{host}: {e}", "поднимите VPN Тензора (см. README, раздел VPN)")
    if vpn_ok and s.get("JENKINS_USER") and s.get("JENKINS_API_TOKEN"):
        import jenkins_mcp
        try:
            who = jenkins_mcp.from_settings(s).call_tool("whoAmI")
            name = who.get("result", who) if isinstance(who, dict) else who
            if isinstance(name, dict):
                name = name.get("id") or name.get("fullName") or name.get("name")
            rep("OK", f"Jenkins MCP: whoAmI = {name}")
        except Exception as e:  # noqa: BLE001
            rep("FAIL", f"Jenkins MCP: {str(e)[:200]}", "проверьте JENKINS_USER/JENKINS_API_TOKEN и CA")
    print(f"\nИтог: {fails} ошибок, {warns} предупреждений")
    return 1 if fails else 0


COMMANDS = {
    "init": cmd_init, "set": cmd_set, "show": cmd_show, "paths": cmd_paths, "ca-fetch": cmd_ca_fetch,
    "mcp-config": cmd_mcp_config, "run-mcp": cmd_run_mcp, "jenkins": cmd_jenkins, "doctor": cmd_doctor,
}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help") or argv[0] not in COMMANDS:
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help", "help") else 64
    return COMMANDS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
