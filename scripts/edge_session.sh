#!/usr/bin/env bash
# Task 3.6 edge session phases (run from the repo root in Git Bash on the PC). See docs/edge_operation.md.
#
#   scripts/edge_session.sh live     standalone live runs (replay, controller manipulation, short-cycle, degraded)
#   scripts/edge_session.sh fault    fault-isolation run: detect service restarted with the test flag, then restored
#   scripts/edge_session.sh load     load test 1 / 10 / 50 / 100 / 300 / 1000 msg/s
#
# The reference-coupled run (needs the ESP8266) is started separately:
#   .venv/Scripts/python.exe -m pc.attacks.attack_runner experiments/configurations/edge/live-ref-edge-spoof-001.yaml --out-root datasets/edge
# `fault` restarts coldchain-detect twice (sudo on the Pi): set PI_SUDO_PASS in the environment or type it when asked.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/Scripts/python.exe
OUT=experiments/results/edge
mkdir -p "$OUT"

run() {  # run <config> [run-id]
  local cfg=$1 rid=${2:-}
  echo "==> $(date -u +%FT%TZ) $cfg ${rid}"
  $PY -m pc.attacks.attack_runner "experiments/configurations/edge/$cfg.yaml" --out-root datasets/edge --overwrite \
      ${rid:+--run-id "$rid"} > "$OUT/run_${rid:-$cfg}.log" 2>&1
  tail -1 "$OUT/run_${rid:-$cfg}.log"
  sleep 20   # let the Pi finish and keep phases apart in the resource CSV
}

pi_sudo() {  # pi_sudo <command...>
  if [ -n "${PI_SUDO_PASS:-}" ]; then
    ssh coldpi "sudo -S -p '' $*" <<< "$PI_SUDO_PASS"
  else
    ssh -t coldpi "sudo $*"
  fi
}

case "${1:-}" in
  live)
    for c in edge-replay-001 edge-ctrl-001 edge-shortcycle-001 edge-degraded-001; do run "$c"; done ;;
  fault)
    FLAG=${FAULT_FLAG:-energy_monitor:300}
    echo "==> fault injection $FLAG (TEST FLAG)"
    pi_sudo systemctl set-environment "COLDCHAIN_FAULT_INJECT=$FLAG"
    pi_sudo systemctl restart coldchain-detect
    sleep 3
    run edge-ctrl-001 edge-fi-001 || true
    echo "==> restoring normal operation"
    pi_sudo systemctl unset-environment COLDCHAIN_FAULT_INJECT
    pi_sudo systemctl restart coldchain-detect
    sleep 3
    # the restarted process must not carry the flag any more (0 = restored)
    ssh coldpi 'pid=$(systemctl show -p MainPID --value coldchain-detect); echo "flag in detect env: $(tr "\0" "\n" < /proc/$pid/environ | grep -c COLDCHAIN_FAULT_INJECT || true)"; systemctl is-active coldchain-detect' ;;
  load)
    $PY -m pc.tools.load_test --rates 1 10 50 100 300 1000 --step-s 60 --out "$OUT/load_test_sent.csv" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
