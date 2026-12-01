#!/usr/bin/env bash
# Deploy the Pi-side code to the Raspberry Pi.
#
#   scripts/deploy_pi.sh            sync code only (shared/, raspberry_pi/, pyproject.toml)
#   scripts/deploy_pi.sh --venv     also create/update ~/coldchain/venv from raspberry_pi/requirements.txt
#   scripts/deploy_pi.sh --secrets  also push ONLY the detector credentials to ~/coldchain/config/secrets.env
#   scripts/deploy_pi.sh --test     also run the Pi unit tests in the Pi venv
#
# Layout on the Pi:
#   ~/coldchain/app/      code (mirror of the repo subset; files removed here are removed there)
#   ~/coldchain/venv/     Pi Python venv
#   ~/coldchain/config/   Pi-only secrets (mode 600; outside app/ so a sync never deletes it)
#   ~/coldchain/data/     data written by Pi services
#
# Uses rsync when available on this machine; otherwise falls back to tar over ssh
# (Git for Windows has no rsync). Both give the same result: app/ == repo subset.
# Env: PI_HOST (default coldpi, an ~/.ssh/config alias).
set -euo pipefail

PI_HOST="${PI_HOST:-coldpi}"
REMOTE_APP="coldchain/app"
ITEMS=(shared raspberry_pi pyproject.toml)
# small DEVELOPMENT-derived files the Pi detectors cite as the source of their thresholds (Tasks 3.3-3.5)
for f in datasets/processed/baseline_stats.json datasets/processed/reference_agreement.json \
         datasets/processed/energy_baseline.json; do
  [ -f "$f" ] && ITEMS+=("$f")
done
EXCLUDES=(__pycache__ '*.pyc' .pytest_cache 'secrets.env' '*.env')

DO_VENV=0; DO_SECRETS=0; DO_TEST=0
for arg in "$@"; do
  case "$arg" in
    --venv) DO_VENV=1 ;;
    --secrets) DO_SECRETS=1 ;;
    --test) DO_TEST=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."
echo "==> deploying to $PI_HOST:~/$REMOTE_APP"
ssh -o BatchMode=yes "$PI_HOST" "mkdir -p ~/$REMOTE_APP ~/coldchain/data/raw ~/coldchain/config && chmod 700 ~/coldchain/config"

if command -v rsync >/dev/null 2>&1; then
  ex=(); for e in "${EXCLUDES[@]}"; do ex+=(--exclude "$e"); done
  rsync -az --delete "${ex[@]}" "${ITEMS[@]}" "$PI_HOST:$REMOTE_APP/"
  echo "    synced with rsync"
else
  ex=(); for e in "${EXCLUDES[@]}"; do ex+=(--exclude="$e"); done
  tar -czf - "${ex[@]}" "${ITEMS[@]}" | ssh -o BatchMode=yes "$PI_HOST" "
    set -e
    rm -rf ~/$REMOTE_APP.new && mkdir -p ~/$REMOTE_APP.new
    tar -xzf - -C ~/$REMOTE_APP.new
    rm -rf ~/$REMOTE_APP && mv ~/$REMOTE_APP.new ~/$REMOTE_APP"
  echo "    synced with tar-over-ssh (rsync not installed locally)"
fi
ssh -o BatchMode=yes "$PI_HOST" "cd ~/$REMOTE_APP && echo \"    files on Pi: \$(find . -type f | wc -l)\""

if [ "$DO_SECRETS" = 1 ]; then
  [ -f shared/config/secrets.env ] || { echo "shared/config/secrets.env missing" >&2; exit 1; }
  # least privilege: the Pi only needs the detector account
  grep -E '^MQTT_DETECTOR_(USERNAME|PASSWORD)=' shared/config/secrets.env \
    | ssh -o BatchMode=yes "$PI_HOST" 'umask 077; cat > ~/coldchain/config/secrets.env && echo "    secrets: $(grep -c = ~/coldchain/config/secrets.env) lines (detector only), mode $(stat -c %a ~/coldchain/config/secrets.env)"'
fi

if [ "$DO_VENV" = 1 ]; then
  ssh -o BatchMode=yes "$PI_HOST" '
    set -e
    [ -x ~/coldchain/venv/bin/python ] || python3 -m venv ~/coldchain/venv
    ~/coldchain/venv/bin/python -m pip install -q --upgrade pip
    ~/coldchain/venv/bin/python -m pip install -q -r ~/coldchain/app/raspberry_pi/requirements.txt
    ~/coldchain/venv/bin/python -m pip freeze > ~/coldchain/venv/requirements-lock.txt
    echo "    venv: $(~/coldchain/venv/bin/python --version)"; sed "s/^/      /" ~/coldchain/venv/requirements-lock.txt'
fi

if [ "$DO_TEST" = 1 ]; then
  ssh -o BatchMode=yes "$PI_HOST" 'cd ~/coldchain/app && ~/coldchain/venv/bin/python -m pytest raspberry_pi/tests -p no:cacheprovider'
fi
echo "==> done"
