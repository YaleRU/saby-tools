"""Пути и настройки saby-tools. Секреты лежат только в каталоге пользователя, не в репозитории.

Порядок: переменные окружения > secrets.env > config.env > значения по умолчанию.
"""
from __future__ import annotations

import os
import ssl
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "SABY_BASE_URL": "https://online.saby.ru",
    "JENKINS_URL": "https://ci-platform.sbis.ru",
    "JENKINS_MCP_URL": "https://ci-platform.sbis.ru/mcp-server/mcp",
    "TENSOR_SEARCH_MCP_URL": "https://s.tensor.ru/mcp",
    "SABYVERTER_MCP_URL": "https://conv.tensor.ru/mcp",
    "SABY_MCP_PYTHON": "3.13",
}

# Ключи, которые считаются секретами: пишутся только в secrets.env (0600) и никогда не печатаются.
SECRET_KEYS = {"SABY_PASSWORD", "JENKINS_API_TOKEN", "VPN_PASSWORD", "SABY_MCP_TOKEN"}

# Что спрашивает `saby-tools init`: ключ, подсказка, обязательный ли.
INIT_FIELDS = [
    ("SABY_LOGIN", "Логин online.saby.ru (телефон, почта или логин)", True),
    ("SABY_PASSWORD", "Пароль online.saby.ru", True),
    ("SABY_ACCOUNT", "Номер аккаунта Saby (Enter — не задавать)", False),
    ("JENKINS_USER", "Пользователь Jenkins ci-platform.sbis.ru (обычно доменный логин, напр. ii.ivanov)", True),
    ("JENKINS_API_TOKEN", "API token Jenkins (Jenkins → ваш профиль → Security → API Token)", True),
    ("VPN_LOGIN", "Логин VPN Тензора (Linux-скрипт VPN; Enter — пропустить)", False),
]


def config_dir(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    explicit = (env.get("SABY_TOOLS_HOME") or "").strip()
    if explicit:
        return Path(explicit).expanduser()
    if sys.platform == "win32":
        base = env.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "saby-tools"
    xdg = (env.get("XDG_CONFIG_HOME") or "").strip()
    return (Path(xdg).expanduser() if xdg else Path.home() / ".config") / "saby-tools"


def config_file(env=None) -> Path:
    return config_dir(env) / "config.env"


def secrets_file(env=None) -> Path:
    return config_dir(env) / "secrets.env"


def parse_env_text(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key.replace("_", "a").isalnum() or key[0].isdigit():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def load_env_file(path: Path) -> dict[str, str]:
    try:
        return parse_env_text(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _quote(value: str) -> str:
    if value == "" or any(c in value for c in " #'\"\t"):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def write_env_file(path: Path, values: dict[str, str], *, secret: bool, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(path.parent, 0o700)
    lines = [f"# {header}"] if header else []
    lines += [f"{k}={_quote(v)}" for k, v in sorted(values.items()) if v is not None]
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if secret or os.name != "posix" else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    if secret and os.name == "posix":
        os.chmod(path, 0o600)


def set_value(key: str, value: str, env=None) -> Path:
    path = secrets_file(env) if key in SECRET_KEYS else config_file(env)
    data = load_env_file(path)
    if value == "":
        data.pop(key, None)
    else:
        data[key] = value
    write_env_file(path, data, secret=key in SECRET_KEYS,
                   header="saby-tools: секреты, не коммитить" if key in SECRET_KEYS else "saby-tools: настройки без секретов")
    return path


def load_settings(env: dict | None = None) -> dict[str, str]:
    env = dict(os.environ if env is None else env)
    merged = dict(DEFAULTS)
    merged.update(load_env_file(config_file(env)))
    merged.update(load_env_file(secrets_file(env)))
    for k, v in env.items():
        if v != "" and (k in merged or k.startswith(("SABY_", "JENKINS_", "VPN_", "TENSOR_"))):
            merged[k] = v
    return merged


def ca_file(settings: dict[str, str], env=None) -> Path | None:
    explicit = (settings.get("SABY_TOOLS_CA_FILE") or "").strip()
    if explicit:
        return Path(explicit).expanduser()
    p = config_dir(env) / "corp-ca.pem"
    return p if p.exists() else None


def ssl_context(settings: dict[str, str]) -> ssl.SSLContext:
    ctx = ssl.create_default_context()  # на Windows подтягивает системное хранилище
    ca = ca_file(settings)
    if ca and ca.exists():
        ctx.load_verify_locations(cafile=str(ca))
    return ctx


def mask(key: str, value: str | None) -> str:
    if not value:
        return "(не задано)"
    return "*** (задано)" if key in SECRET_KEYS else value
