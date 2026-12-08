#!/usr/bin/env python3
"""Подхватить уже лежащие конфиги в каталог saby-tools. Ничего существующего не перезаписывает.
Печатает только имена ключей и файлов, без значений.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SECRET_KEYS = {"SABY_PASSWORD", "JENKINS_API_TOKEN", "VPN_PASSWORD", "SABY_MCP_TOKEN"}


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            out[key] = value
    return out


def write_env(path: Path, data: dict[str, str]) -> None:
    lines = ["# saby-tools: настройки без секретов"]
    for key in sorted(data):
        lines.append(f"{key}={data[key]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def copy_if_missing(src: Path, dst: Path) -> bool:
    if not src.is_file() or dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    os.chmod(dst, 0o600)
    return True


def main() -> int:
    cfg = Path(sys.argv[1])
    home = Path(sys.argv[2])
    cfg.mkdir(parents=True, exist_ok=True)
    config = cfg / "config.env"
    vpn = cfg / "vpn"
    cur = read_env(config)
    taken: list[str] = []

    src_config = home / "saby-mcp-run" / "config.env"
    if src_config.is_file():
        for key, value in read_env(src_config).items():
            if key in SECRET_KEYS or not value or cur.get(key):
                continue
            if key.startswith(("SABY_", "JENKINS_", "VPN_", "TENSOR_")):
                cur[key] = value
                taken.append(f"{key} из {src_config}")

    vpn_home = home / "tensor-vpn"
    login = vpn_home / "login"
    if login.is_file() and not cur.get("VPN_LOGIN"):
        value = login.read_text(encoding="utf-8", errors="replace").strip()
        if value:
            cur["VPN_LOGIN"] = value
            taken.append(f"VPN_LOGIN из {login}")

    stunnel = vpn_home / "stunnel.conf"
    if stunnel.is_file() and not cur.get("VPN_STUNNEL_CONNECT"):
        for raw in stunnel.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line.lower().startswith("connect"):
                _, _, value = line.partition("=")
                value = value.strip()
                if value:
                    cur["VPN_STUNNEL_CONNECT"] = value
                    taken.append(f"VPN_STUNNEL_CONNECT из {stunnel}")
                break

    dns = vpn_home / "dnsmasq.conf"
    if dns.is_file() and not cur.get("VPN_CORP_DNS"):
        for raw in dns.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line.startswith("server=/"):
                continue
            parts = line.split("/")
            if len(parts) >= 3 and parts[2] and not parts[2].startswith("198.18."):
                cur["VPN_CORP_DNS"] = parts[2]
                taken.append(f"VPN_CORP_DNS из {dns}")
                break

    if cur:
        write_env(config, cur)

    copied: list[str] = []
    mapping = [
        (vpn_home / "tensor.ovpn", vpn / "client.ovpn"),
        (vpn_home / "clientcert.pem", vpn / "stunnel-cert.pem"),
        (vpn_home / "clientkey.pem", vpn / "stunnel-key.pem"),
        (vpn_home / "servercert.pem", vpn / "stunnel-ca.pem"),
        (vpn_home / "corp-chain.pem", cfg / "corp-ca.pem"),
    ]
    for src, dst in mapping:
        if copy_if_missing(src, dst):
            copied.append(dst.name)

    if taken:
        print("взял настройки:")
        for item in taken:
            print("  " + item)
    else:
        print("готовых настроек не нашёл или они уже были")
    if copied:
        print("скопировал файлы: " + ", ".join(copied))
    else:
        print("файлы VPN уже на месте или исходников нет")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
