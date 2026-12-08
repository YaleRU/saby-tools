#!/usr/bin/env bash
# VPN Тензора на Linux: OpenVPN (опционально через Stunnel) + одноразовый код (OTP) + split DNS.
#
#   saby-vpn up [--force]   поднять; печатает need_otp, если сервер просит код (exit 10)
#   saby-vpn otp 123456     передать одноразовый код
#   saby-vpn wait           дождаться connected (до 4 минут)
#   saby-vpn status         UP/DOWN
#   saby-vpn down           погасить ТОЛЬКО то, что поднял этот скрипт, и вернуть DNS
#   saby-vpn check          проверить, что всё нужное для подключения на месте (ничего не запускает)
#
# Файлы разработчика (секреты, в репозиторий не кладутся) — в $CFG/vpn:
#   client.ovpn                 профиль OpenVPN из вашего VPN-комплекта
#   stunnel-cert.pem, stunnel-key.pem, stunnel-ca.pem   только если VPN_STUNNEL_CONNECT задан
# Пароль VPN: переменная окружения VPN_PASSWORD (или TENSOR_VPN_PASSWORD) либо secrets.env.
set -u
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
CFG=${SABY_TOOLS_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/saby-tools}
VDIR=$CFG/vpn
STATE=${SABY_VPN_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/saby-tools/vpn}
ST=$STATE/status

# Безопасное чтение KEY=VALUE (без source: файл не исполняется). Окружение важнее файла.
load_env() {
  [ -f "$1" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line#export }
    case "$line" in ''|'#'*) continue;; esac
    k=${line%%=*}; v=${line#*=}
    [[ "$k" =~ ^[A-Z_][A-Z0-9_]*$ ]] || continue
    v=${v%\"}; v=${v#\"}; v=${v%\'}; v=${v#\'}
    [ -n "${!k:-}" ] || export "$k=$v"
  done < "$1"
}
load_env "$CFG/secrets.env"; load_env "$CFG/config.env"
VPN_PASSWORD=${VPN_PASSWORD:-${TENSOR_VPN_PASSWORD:-}}
VPN_DNS_MODE=${VPN_DNS_MODE:-auto}
VPN_CORP_DOMAINS=${VPN_CORP_DOMAINS:-sbis.ru tensor.ru saby.ru sabyget.ru tensor.local sbis.local}
VPN_PUBLIC_DOMAINS=${VPN_PUBLIC_DOMAINS:-online.saby.ru online.sbis.ru}
VPN_ROUTES=${VPN_ROUTES:-10.0.0.0/8}
VPN_KEEPALIVE=${VPN_KEEPALIVE:-1}

state() { cat "$ST" 2>/dev/null || echo unknown; }
pid_alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
read_pid() {
  local f=$1
  [ -f "$f" ] || return 1
  if [ -r "$f" ]; then cat "$f"; else sudo -n cat "$f" 2>/dev/null; fi
}
ovpn_alive() {
  local pid
  pid=$(read_pid "$STATE/openvpn.pid") || return 1
  [ -n "$pid" ] && ps -p "$pid" >/dev/null 2>&1
}
tun_dev() { local d; d=$(grep -ao 'TUN/TAP device [A-Za-z0-9_.-]* opened' "$STATE/openvpn.log" 2>/dev/null | tail -1 | awk '{print $3}'); echo "${d:-tun0}"; }
up_now() { ovpn_alive && case "$(state)" in connected*) true;; *) false;; esac; }

check() {
  local ok=0
  have() { command -v "$1" >/dev/null || [ -x "/usr/sbin/$1" ] || [ -x "/sbin/$1" ]; }
  for b in openvpn python3 sudo; do have $b || { echo "нет $b (apt install openvpn python3 sudo)"; ok=1; }; done
  [ -f "$VDIR/client.ovpn" ] || { echo "нет $VDIR/client.ovpn — положите профиль OpenVPN из своего VPN-комплекта"; ok=1; }
  [ -n "${VPN_LOGIN:-}" ] || { echo "нет VPN_LOGIN (saby-tools set VPN_LOGIN)"; ok=1; }
  if [ -n "${VPN_STUNNEL_CONNECT:-}" ]; then
    have stunnel || { echo "нет stunnel (apt install stunnel4)"; ok=1; }
    for f in stunnel-cert.pem stunnel-key.pem stunnel-ca.pem; do [ -f "$VDIR/$f" ] || { echo "нет $VDIR/$f"; ok=1; }; done
  fi
  [ $ok = 0 ] && echo "check: OK"
  return $ok
}

start_stunnel() {
  [ -n "${VPN_STUNNEL_CONNECT:-}" ] || return 0
  pid_alive "$STATE/stunnel.pid" && return 0
  umask 077
  cat > "$STATE/stunnel.conf" <<CONF
foreground = no
pid = $STATE/stunnel.pid
output = $STATE/stunnel.log
client = yes
[openvpn]
verify = 2
CAfile = $VDIR/stunnel-ca.pem
cert = $VDIR/stunnel-cert.pem
key = $VDIR/stunnel-key.pem
accept = 127.0.0.1:${VPN_STUNNEL_LOCAL_PORT:-1194}
connect = $VPN_STUNNEL_CONNECT
CONF
  setsid nohup stunnel "$STATE/stunnel.conf" </dev/null >/dev/null 2>&1 &
  for _ in 1 2 3 4 5; do pid_alive "$STATE/stunnel.pid" && return 0; sleep 1; done
  echo "stunnel не стартовал, см. $STATE/stunnel.log"; return 1
}

dns_up() {
  [ -n "${VPN_CORP_DNS:-}" ] || { echo "VPN_CORP_DNS не задан: split DNS пропущен"; return 0; }
  local mode=$VPN_DNS_MODE dev; dev=$(tun_dev)
  if [ "$mode" = auto ]; then
    if command -v resolvectl >/dev/null && systemctl is-active -q systemd-resolved 2>/dev/null; then mode=resolvectl
    elif command -v dnsmasq >/dev/null || [ -x /usr/sbin/dnsmasq ]; then mode=dnsmasq; else mode=none; fi
  fi
  case "$mode" in
    resolvectl)
      sudo resolvectl dns "$dev" "$VPN_CORP_DNS"
      sudo resolvectl domain "$dev" $(for d in $VPN_CORP_DOMAINS; do printf '~%s ' "$d"; done)
      echo resolvectl > "$STATE/dns-mode";;
    dnsmasq)
      pid_alive "$STATE/dnsmasq.pid" && return 0
      [ -f "$STATE/resolv.conf.orig" ] || cp /etc/resolv.conf "$STATE/resolv.conf.orig"
      local up; up=$(awk '/^nameserver/ && $2!="127.0.0.1"{print $2; exit}' "$STATE/resolv.conf.orig")
      { echo "listen-address=127.0.0.1"; echo bind-interfaces; echo no-resolv; echo no-hosts; echo cache-size=1000
        echo "server=$up"
        for d in $VPN_PUBLIC_DOMAINS; do echo "server=/$d/$up"; done
        for d in $VPN_CORP_DOMAINS; do echo "server=/$d/$VPN_CORP_DNS"; done
        echo "pid-file=$STATE/dnsmasq.pid"; } > "$STATE/dnsmasq.conf"
      sudo /usr/sbin/dnsmasq --conf-file="$STATE/dnsmasq.conf" --user="$(id -un)"
      printf 'nameserver 127.0.0.1\n' | sudo tee /etc/resolv.conf >/dev/null
      echo dnsmasq > "$STATE/dns-mode";;
    none) echo "split DNS выключен (VPN_DNS_MODE=none)";;
  esac
}

dns_down() {
  case "$(cat "$STATE/dns-mode" 2>/dev/null)" in
    resolvectl) sudo resolvectl revert "$(tun_dev)" 2>/dev/null;;
    dnsmasq)
      pid_alive "$STATE/dnsmasq.pid" && sudo kill "$(cat "$STATE/dnsmasq.pid")"
      [ -f "$STATE/resolv.conf.orig" ] && sudo cp "$STATE/resolv.conf.orig" /etc/resolv.conf && rm -f "$STATE/resolv.conf.orig";;
  esac
  rm -f "$STATE/dns-mode"
}

stop_all() {
  pid_alive "$STATE/connect.pid" && kill "$(cat "$STATE/connect.pid")" 2>/dev/null
  ovpn_alive && sudo kill "$(read_pid "$STATE/openvpn.pid")"
  dns_down
  pid_alive "$STATE/stunnel.pid" && kill "$(cat "$STATE/stunnel.pid")"
  rm -f "$STATE/connect.pid" "$STATE/otp"; echo down > "$ST"
}

wait_connected() {
  for _ in $(seq 1 240); do
    case "$(state)" in
      connected*) dns_up; echo "$(state)"; return 0;;
      "auth failed"*|exiting*|"mgmt closed"*|"otp timeout"*) echo "FAILED: $(state)"; return 1;;
    esac; sleep 1
  done; echo "TIMEOUT: $(state)"; return 1
}

mkdir -p "$STATE"; chmod 700 "$STATE"
case "${1:-}" in
  check) check; exit $?;;
  status) if up_now; then echo "UP ($(state); $(tun_dev) $(ip -4 -o addr show "$(tun_dev)" 2>/dev/null | awk '{print $4}'))"; else echo "DOWN: $(state)"; fi; exit 0;;
  otp) [[ "${2:-}" =~ ^[0-9]{4,8}$ ]] || { echo "usage: saby-vpn otp <цифры>"; exit 64; }
       umask 077; printf '%s' "$2" > "$STATE/otp"; echo "код передан, теперь: saby-vpn wait"; exit 0;;
  wait) wait_connected; exit $?;;
  down) stop_all; echo "VPN погашен"; exit 0;;
  up) ;;
  *) sed -n '2,15p' "$0"; exit 64;;
esac

# --- up ---
if up_now && [ "${2:-}" != --force ]; then dns_up; echo "уже подключено: $(state)"; exit 0; fi
check >/dev/null || { check; exit 2; }
[ -n "$VPN_PASSWORD" ] || { echo "нет пароля VPN: export VPN_PASSWORD=... или saby-tools set VPN_PASSWORD"; exit 2; }
stop_all >/dev/null 2>&1
start_stunnel || exit 1
EXTRA=(--pull-filter ignore redirect-gateway --pull-filter ignore dhcp-option)
[ "$VPN_KEEPALIVE" = 1 ] && EXTRA+=(--pull-filter ignore ping --ping 10 --ping-restart 120)
for r in $VPN_ROUTES; do
  read -r net mask < <(python3 -c "import ipaddress,sys;n=ipaddress.ip_network(sys.argv[1]);print(n.network_address,n.netmask)" "$r") || { echo "плохой маршрут в VPN_ROUTES: $r"; exit 64; }
  EXTRA+=(--route "$net" "$mask")
done
[ -n "${VPN_STUNNEL_CONNECT:-}" ] && EXTRA+=(--remote 127.0.0.1 "${VPN_STUNNEL_LOCAL_PORT:-1194}" --proto tcp4)
echo connecting > "$ST"
# Полностью отвязанный процесс: переживает закрытие терминала / завершение команды агента.
setsid nohup env VPN_PASSWORD="$VPN_PASSWORD" python3 "$HERE/connect.py" "$VPN_LOGIN" "$VDIR/client.ovpn" "$STATE" "${EXTRA[@]}" \
  </dev/null >>"$STATE/connect.out" 2>&1 &
echo $! > "$STATE/connect.pid"; disown
for _ in $(seq 1 60); do
  case "$(state)" in
    need_otp*) echo "need_otp: введите код: saby-vpn otp <код>, затем saby-vpn wait"; exit 10;;
    connected*) dns_up; echo "$(state)"; exit 0;;
    "auth failed"*|exiting*|"mgmt closed"*) echo "FAILED: $(state)"; exit 1;;
  esac; sleep 1
done
echo "нет ответа сервера: $(state) (см. $STATE/openvpn.log)"; exit 1
