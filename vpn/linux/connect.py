#!/usr/bin/env python3
"""Менеджер OpenVPN через management-сокет: логин/пароль, затем OTP (CRV1 challenge).

usage: connect.py LOGIN CLIENT_OVPN STATE_DIR [extra openvpn args...]
Пароль — из переменной VPN_PASSWORD. Код OTP читается из STATE_DIR/otp, когда сервер его попросит.
Состояние пишется в STATE_DIR/status: connecting | need_otp: ... | otp sent | connected ... | auth failed ...
"""
import os
import re
import signal
import socket
import subprocess
import sys
import time

signal.signal(signal.SIGHUP, signal.SIG_IGN)
user, ovpn, state_dir, extra = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
pw = os.environ.pop("VPN_PASSWORD", "")
SOCK, OTP, STATUS = (os.path.join(state_dir, n) for n in ("mgmt.sock", "otp", "status"))


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


for f in (SOCK, OTP):
    try:
        os.remove(f)
    except FileNotFoundError:
        pass
subprocess.run(["sudo", "openvpn", "--config", ovpn, "--daemon", "saby-vpn",
                "--log", os.path.join(state_dir, "openvpn.log"), "--writepid", os.path.join(state_dir, "openvpn.pid"),
                "--management", SOCK, "unix", "--management-query-passwords", "--management-hold",
                "--auth-retry", "interact", "--script-security", "1", *extra], check=True)
for _ in range(50):
    if os.path.exists(SOCK):
        break
    time.sleep(0.2)
# сокет создаёт root: отдаём его текущему пользователю, а не всем (не chmod 666)
subprocess.run(["sudo", "chown", f"{os.getuid()}", SOCK], check=True)
subprocess.run(["sudo", "chmod", "600", SOCK], check=True)
# pid и лог тоже пишет root с правами 0600: без этого status не видит поднятый VPN
for name in ("openvpn.pid", "openvpn.log"):
    path = os.path.join(state_dir, name)
    if os.path.exists(path):
        subprocess.run(["sudo", "chown", f"{os.getuid()}", path], check=True)
        subprocess.run(["sudo", "chmod", "600", path], check=True)

s = socket.socket(socket.AF_UNIX)
s.connect(SOCK)
f = s.makefile("rw", newline="\n")


def send(c):
    f.write(c + "\n")
    f.flush()


status = open(STATUS, "w")


def st(x):
    status.seek(0)
    status.truncate()
    status.write(x)
    status.flush()
    print(time.strftime("%H:%M:%S"), x, flush=True)


send("state on")
send("hold release")
crv = None
st("connecting")
while True:
    line = f.readline()
    if not line:
        st("mgmt closed")
        break
    line = line.strip()
    if line.startswith(">PASSWORD:Verification Failed") and "CRV1" in line:
        m = re.search(r"CRV1:([^:]*):([^:]*):([^:]*):(.*?)'?\]?$", line)
        crv = (m.group(2), m.group(4))
        st("need_otp: " + m.group(4))
    elif line.startswith(">PASSWORD:Verification Failed"):
        st("auth failed: " + line)
        break
    elif line.startswith(">PASSWORD:Need 'Auth'"):
        if crv:
            t0 = time.time()
            while not os.path.exists(OTP):
                if time.time() - t0 > 600:
                    st("otp timeout")
                    sys.exit(3)
                time.sleep(0.5)
            code = open(OTP).read().strip()
            os.remove(OTP)
            send(f"username Auth {q(user)}")
            send(f"password Auth {q('CRV1::' + crv[0] + '::' + code)}")
            st("otp sent")
        else:
            send(f"username Auth {q(user)}")
            send(f"password Auth {q(pw)}")
    elif line.startswith(">HOLD:"):
        send("hold release")
    elif line.startswith(">STATE:"):
        parts = line.split(",")
        if len(parts) > 1 and parts[1] == "CONNECTED":
            st("connected " + ",".join(parts[1:4]))
        elif len(parts) > 1 and parts[1] == "EXITING":
            st("exiting " + line)
            break
