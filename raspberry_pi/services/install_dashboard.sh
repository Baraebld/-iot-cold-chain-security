#!/usr/bin/env bash
# Install / update the lab dashboard service (Task 3.8). Run ON THE PI from ~/coldchain/app:
#     sudo bash raspberry_pi/services/install_dashboard.sh
# Needs ~/coldchain/config/dashboard.env (user + PBKDF2 hash; scripts/deploy_pi.sh --secrets puts it there).
# Installs coldchain-dashboard.service, opens TCP 8080 in ufw ONLY on eth0 for 192.168.50.0/24 -> 192.168.50.10,
# enables the service at boot and (re)starts it. mosquitto / ingest / detect are not touched.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
U="${SUDO_USER:?run with sudo from the service user}"
H="$(getent passwd "$U" | cut -d: -f6)"
SRC="$(cd "$(dirname "$0")" && pwd)"
PORT=8080
[ -x "$H/coldchain/venv/bin/python" ] || { echo "missing $H/coldchain/venv (scripts/deploy_pi.sh --venv)" >&2; exit 1; }
[ -f "$H/coldchain/config/dashboard.env" ] || { echo "missing $H/coldchain/config/dashboard.env (deploy_pi.sh --secrets)" >&2; exit 1; }
chmod 600 "$H/coldchain/config/dashboard.env"
sed -e "s#@USER@#$U#g" -e "s#@HOME@#$H#g" "$SRC/coldchain-dashboard.service" > /etc/systemd/system/coldchain-dashboard.service
chmod 644 /etc/systemd/system/coldchain-dashboard.service
systemd-analyze verify /etc/systemd/system/coldchain-dashboard.service 2>&1 | grep -v "^$" || true
if command -v ufw >/dev/null; then
  ufw allow in on eth0 from 192.168.50.0/24 to 192.168.50.10 port "$PORT" proto tcp comment "Dashboard from lab link" >/dev/null
  ufw status | grep -E "$PORT/tcp" || true
fi
systemctl daemon-reload
systemctl enable coldchain-dashboard
systemctl restart coldchain-dashboard
sleep 2
systemctl --no-pager --lines=3 status coldchain-dashboard | grep -E "^●|Active:|Main PID|dashboard on"
ss -ltnp 2>/dev/null | grep ":$PORT " || true
