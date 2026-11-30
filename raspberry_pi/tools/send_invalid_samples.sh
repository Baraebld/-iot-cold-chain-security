#!/usr/bin/env bash
# Publish 5 deliberately invalid messages to the primary topic (Task 1.2 ingestion test).
# Runs ON THE PI. Usage: send_invalid_samples.sh <env file with MQTT_ADMIN_PASSWORD> [host]
# Uses the admin account (simulator payloads are expected to be valid).
set -eu
source "${1:?usage: $0 <admin env file> [host]}"
HOST="${2:-127.0.0.1}"
T=lab/fridge01/sensors/primary
TS=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)
pub() { mosquitto_pub -h "$HOST" -u admin -P "$MQTT_ADMIN_PASSWORD" -q 1 -t "$T" -m "$2" && echo "sent: $1"; }

pub "1 bad JSON"           '{"device_id": "fridge01-simulator", "run_id": "invalid-test", "sequence": 1,'
pub "2 missing field"      '{"device_id":"fridge01-simulator","run_id":"invalid-test","sequence":2,"timestamp":"'"$TS"'","sim_time_s":20.0}'
pub "3 wrong type"         '{"device_id":"fridge01-simulator","run_id":"invalid-test","sequence":"3","timestamp":"'"$TS"'","sim_time_s":30.0,"temperature_c":4.1}'
pub "4 string temperature" '{"device_id":"fridge01-simulator","run_id":"invalid-test","sequence":4,"timestamp":"'"$TS"'","sim_time_s":40.0,"temperature_c":"4.2"}'
pub "5 unknown device_id"  '{"device_id":"fridge99-rogue","run_id":"invalid-test","sequence":5,"timestamp":"'"$TS"'","sim_time_s":50.0,"temperature_c":4.3}'
