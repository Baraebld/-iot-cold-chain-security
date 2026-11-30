#!/usr/bin/env bash
# Install / update the Pi services (Task 3.1). Run ON THE PI from ~/coldchain/app:
#     sudo bash raspberry_pi/services/install_services.sh
# Installs coldchain-ingest.service and coldchain-detect.service for the user who ran sudo, enables them at
# boot and (re)starts them. A manually started subscriber (nohup, Task 1.2) is stopped first: it uses the
# same MQTT client id as coldchain-ingest. mosquitto is not touched.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
U="${SUDO_USER:?run with sudo from the service user}"
H="$(getent passwd "$U" | cut -d: -f6)"
SRC="$(cd "$(dirname "$0")" && pwd)"
[ -x "$H/coldchain/venv/bin/python" ] || { echo "missing $H/coldchain/venv (scripts/deploy_pi.sh --venv)" >&2; exit 1; }
[ -f "$H/coldchain/config/secrets.env" ] || { echo "missing $H/coldchain/config/secrets.env (deploy_pi.sh --secrets)" >&2; exit 1; }
install -d -o "$U" -g "$U" "$H/coldchain/data" "$H/coldchain/data/logs" "$H/coldchain/data/raw" "$H/coldchain/data/detect"

if pgrep -u "$U" -f "python -m raspberry_pi.mqtt.subscriber" >/dev/null && ! systemctl is-active -q coldchain-ingest; then
  echo "stopping manually started subscriber: $(pgrep -u "$U" -f 'python -m raspberry_pi.mqtt.subscriber' | tr '\n' ' ')"
  pkill -u "$U" -f "python -m raspberry_pi.mqtt.subscriber" || true
  sleep 2
fi

for s in coldchain-ingest coldchain-detect; do
  sed -e "s#@USER@#$U#g" -e "s#@HOME@#$H#g" "$SRC/$s.service" > "/etc/systemd/system/$s.service"
  chmod 644 "/etc/systemd/system/$s.service"
  systemd-analyze verify "/etc/systemd/system/$s.service" 2>&1 | grep -v "^$" || true
done
systemctl daemon-reload
systemctl enable coldchain-ingest coldchain-detect
systemctl restart coldchain-ingest coldchain-detect
sleep 3
systemctl --no-pager --lines=0 status mosquitto coldchain-ingest coldchain-detect | grep -E "^●|Active:|Main PID"
