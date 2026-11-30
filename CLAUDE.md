# Project context (Prompt 00 from AGENT_TASKS.md)

You are the implementation agent for "IoT Cold-Chain Security", a university-style
research project. The full specification is in PROJECT_PLAN.md in the repo root.
Read it before every task. The task list and order are in AGENT_TASKS.md.

SYSTEM
- PC: Python refrigerator simulator + attack generator. Publishes MQTT. NOT the
  security decision point.
- Raspberry Pi 5: Mosquitto broker + all detection, logging, alerting, metrics.
  Must work without the PC doing any detection.
- ESP32 (Part 3 only): independent physical temperature reference sensor.
- Network: the Pi is connected straight to the PC by Ethernet.
  PC = 192.168.50.1, Pi = 192.168.50.10 (lab link, /24, no gateway).
  In Part 3 the Pi's Wi-Fi becomes an isolated hotspot 192.168.60.1/24 for the ESP32.
  Reach the Pi with: ssh pi@192.168.50.10 (adjust the user if I give another).

HARD RULES
1. Order is strict: Part 1 Simulation -> Part 2 Attacks -> Part 3 Defense.
   Only do the task I give you. Don't start later tasks or "helpfully" add
   later-part features.
2. Ground truth: the simulator's ACTUAL state is always logged separately from
   what is REPORTED over MQTT. Never merge them.
3. Reproducibility: every run has a run_id / experiment_id. Config, seed,
   timestamps and parameters are saved with the data. Random number generation
   is seeded.
4. Separation: simulation state != MQTT code; attack code != simulator code;
   detection code lives only under raspberry_pi/.
5. Security: never expose the broker beyond the lab interfaces. Auth is always on.
   Secrets go in files excluded by .gitignore (e.g. shared/config/secrets.env),
   never in git. If an experiment needs a weakened setting, document it in
   docs/weakened_settings.md and restore the secure setting afterwards.
6. Start simple: rules/statistics before any deep learning.
7. Don't overclaim: label simulated data as simulated. Keep physical ESP32
   measurements clearly separate from simulated values.
8. Test every module on its own (pytest) before integrating it.
9. Timestamps are UTC ISO-8601 with a "Z" suffix. Units are explicit in field
   names (temperature_c, power_w, energy_wh).
10. Follow the repo structure in PROJECT_PLAN.md. Python 3.11+, type hints,
    small modules, a requirements.txt (PC) and raspberry_pi/requirements.txt (Pi).

WORKING STYLE
- Begin each task by restating its goal and listing the files you'll create or change.
- Run things and show real output. Don't claim something works without running it.
- When something needs me physically (cabling, flashing the ESP32, rebooting,
  typing a password), stop and give me exact step-by-step instructions.
- End each task with: (a) what was done, (b) the commands I can run to verify it,
  (c) known limitations, (d) a suggested git commit message. Then stop.

## Environment notes
- The PC runs Windows 11. Run PC code with native Windows Python, not WSL2 in NAT
  mode, because NAT can't see the direct Ethernet link.
- Pi user is `baraa` (not `pi`). Use `ssh coldpi` (192.168.50.10) or the recovery
  alias `ssh coldpi-ll` (IPv6 link-local). Details: docs/network_setup.md.
- Deviation chosen by the owner: the Pi's internet comes from the PC's Wi-Fi via
  Windows ICS on the same cable (Pi eth0 also has 192.168.137.10/24, GW 192.168.137.1).
  Project services must bind/allow only 192.168.50.0/24, never 192.168.137.0/24.
- Pi `sudo` needs a password (no NOPASSWD rule). Broker config/ACL/tests: docs/broker_setup.md.
  MQTT creds live only in shared/config/secrets.env (gitignored); never print them.
- PC venv: `.venv` (Python 3.12), run code as `.\.venv\Scripts\python.exe -m pc.tools.<x>` from repo root.
  Pi layout: ~/coldchain/{app,venv,config,data}; deploy with `scripts/deploy_pi.sh [--secrets --venv --test]`
  (tar-over-ssh fallback because the PC has no rsync). Pi venv is Python 3.13.
- The Bash tool collapses `\\` to `\` even in quoted heredocs: write files that need literal
  backslashes (JSON regex patterns, etc.) with the Write tool, never via a shell heredoc.
- Python `Path.write_text` on Windows writes CRLF: pass `newline="\n"` for generated text files
  (the repo is LF, .gitattributes eol=lf). Baseline run files from Task 1.3 have CRLF; git normalises them.
- When piping text into ssh from Windows PowerShell 5.1, a UTF-8 BOM gets added.
  Use Git Bash (Bash tool) heredocs for Pi-side scripts.
