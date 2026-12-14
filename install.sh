#!/usr/bin/env bash
# Установка saby-tools на Linux/macOS. Повторный запуск безопасен: делается только недостающее.
#   ./install.sh                 интерактивно
#   ./install.sh --cursor        ещё и прописать серверы в ~/.cursor/mcp.json (с копией .bak)
#   ./install.sh --non-interactive   ничего не спрашивать (CI, агенты)
#   ./install.sh --vpn-packages  поставить openvpn/stunnel/dnsmasq через apt (нужен sudo)
set -euo pipefail
ROOT=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
CURSOR=0; NONINT=0; VPNPKG=0
for a in "$@"; do case "$a" in
  --cursor) CURSOR=1;; --non-interactive) NONINT=1;; --vpn-packages) VPNPKG=1;;
  -h|--help) sed -n '2,7p' "$0"; exit 0;; *) echo "неизвестный флаг $a"; exit 64;; esac; done
step() { printf '\n== %s\n' "$*"; }

step "uv (запуск Python-частей без системного Python)"
if ! command -v uv >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
uv --version
uv python install 3.13 >/dev/null 2>&1 || true

step "Node.js (для mcp-remote: Jenkins, tensor-search и sabyverter)"
if command -v npx >/dev/null; then node --version; else echo "Node.js не найден: поставьте Node 20+ (https://nodejs.org или пакетный менеджер)."; fi

step "Команды в ~/.local/bin"
mkdir -p "$HOME/.local/bin"
for c in saby-tools jenkins-wait saby-vpn vpn-wait-down; do ln -sfn "$ROOT/bin/$c" "$HOME/.local/bin/$c"; echo "  $c -> $ROOT/bin/$c"; done
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Добавьте в PATH: export PATH=\"\$HOME/.local/bin:\$PATH\"";; esac
ST="$ROOT/bin/saby-tools"

step "Уже лежащие конфиги"
CFG_DIR="${SABY_TOOLS_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/saby-tools}"
python3 "$ROOT/tools/import_existing.py" "$CFG_DIR" "$HOME"

step "Настройки разработчика (логины, пароли, токены — только у вас локально)"
if [ $NONINT = 1 ]; then "$ST" show; else "$ST" init; fi

if [ $VPNPKG = 1 ]; then
  step "Пакеты VPN"
  sudo apt-get update
  sudo apt-get install -y openvpn stunnel4 dnsmasq-base
fi

step "Корпоративный CA Тензора"
if [ -f "$("$ST" paths | awk '$1=="ca"{print $2}')" ]; then echo "уже есть"
elif "$ST" ca-fetch 2>/dev/null; then :
else echo "не скачан (нужен VPN). Позже: saby-tools ca-fetch"; fi

step "Навыки для ИИ-агента (~/.cursor/skills: правила качества кода, git, wasaby-cli)"
uv run --no-project --python 3.13 python "$ROOT/tools/install_skills.py" || echo "Навыки не установлены — см. сообщение выше."

step "Конфиг MCP-клиента"
if [ $CURSOR = 1 ]; then "$ST" mcp-config --client cursor --write
else echo "Посмотреть: saby-tools mcp-config   Записать в Cursor: saby-tools mcp-config --client cursor --write"; fi

step "Проверка"
"$ST" doctor || echo "Есть проблемы — см. подсказки выше."
