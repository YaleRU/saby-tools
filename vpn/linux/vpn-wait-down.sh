#!/usr/bin/env bash
# Ждать, пока VPN Тензора отвалится, и выйти. Не переподключает VPN и не спрашивает код.
# Запускать фоновой командой: пока скрипт спит, агент не тратит токены.
#
#   vpn-wait-down [interval_sec=60]
#
# VPN считается поднятым, если работает процесс openvpn и у интерфейса tun/tap есть адрес 10.x.
# Код выхода 0: VPN не поднят. Последняя строка: DOWN ...
set -u
INT="${1:-60}"
case "$INT" in
  ''|*[!0-9]*) echo "usage: vpn-wait-down [interval_sec=60]"; exit 64;;
esac

up() {
  pgrep -x openvpn >/dev/null 2>&1 || return 1
  ip -4 -o addr show 2>/dev/null | awk '$2 ~ /^(tun|tap)/ && $4 ~ /^10\./ { found=1 } END { exit found ? 0 : 1 }'
}

while up; do
  sleep "$INT"
done
echo "$(date '+%H:%M') DOWN: VPN is not up"
exit 0
