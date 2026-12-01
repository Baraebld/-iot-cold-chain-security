#!/usr/bin/env bash
# Broker auth + ACL test suite (Task 0.2). Runs ON THE PI with mosquitto-clients.
# Usage: test_broker_acl.sh <secrets.env> [host]
#   <secrets.env>  file with MQTT_<USER>_PASSWORD=... lines (keep it on tmpfs, delete after)
#   host           broker address, default 192.168.50.10 (lab listener)
# Exit code 0 only if every test passes.
set -u
ENV_FILE="${1:?usage: $0 <secrets.env> [host]}"
HOST="${2:-192.168.50.10}"
PORT=1883
# shellcheck disable=SC1090
source "$ENV_FILE"

PASS=0; FAIL=0
ok()   { echo "PASS  $1"; PASS=$((PASS+1)); }
bad()  { echo "FAIL  $1  ($2)"; FAIL=$((FAIL+1)); }
pw()   { local v="MQTT_${1^^}_PASSWORD"; printf '%s' "${!v}"; }
TS()   { date -u +%Y-%m-%dT%H:%M:%SZ; }

# expect_delivery NAME PUB_USER SUB_USER TOPIC [SUB_HOST]
# subscriber must receive exactly the payload the publisher sent
expect_delivery() {
  local name=$1 pu=$2 su=$3 topic=$4 shost=${5:-$HOST}
  local payload="{\"test\":\"$name\",\"timestamp\":\"$(TS)\"}" out
  out=$(mktemp)
  mosquitto_sub -h "$shost" -p $PORT -u "$su" -P "$(pw "$su")" -i "t-sub-$su" -t "$topic" -C 1 -W 5 >"$out" 2>&1 &
  local spid=$!; sleep 0.7
  mosquitto_pub -h "$HOST" -p $PORT -u "$pu" -P "$(pw "$pu")" -i "t-pub-$pu" -q 1 -t "$topic" -m "$payload" 2>&1
  wait $spid
  if [ "$(cat "$out")" = "$payload" ]; then ok "$name"; else bad "$name" "got: $(cat "$out")"; fi
  rm -f "$out"
}

# expect_no_delivery NAME PUB_USER SUB_USER TOPIC [SUB_FILTER]
#   The subscriber must receive nothing. Used for two cases:
#   - publish denied: PUB_USER lacks write (MQTT v5 PUBACK shows "Not authorized")
#   - read denied:    SUB_USER lacks read. Mosquitto 2.0 ACCEPTS the SUBSCRIBE but never
#                     delivers messages the user may not read, so the test is on delivery.
#   Only the test's OWN message (unique nonce) counts: legitimate devices keep publishing on the same topics (since
#   Task 3.2 the ESP8266 sends on sensors/reference every 10 s), and their messages are not a failure of a
#   publish-denied test. A read leak is still caught, because the test's own message would then arrive as well.
expect_no_delivery() {
  local name=$1 pu=$2 su=$3 topic=$4 filter=${5:-$4} out pubout nonce
  nonce="acl-test-$(date +%s%N)-$RANDOM"
  out=$(mktemp)
  mosquitto_sub -h "$HOST" -p $PORT -u "$su" -P "$(pw "$su")" -i "t-sub-$su" -t "$filter" -W 3 >"$out" 2>&1 &
  local spid=$!; sleep 0.7
  pubout=$(mosquitto_pub -V 5 -h "$HOST" -p $PORT -u "$pu" -P "$(pw "$pu")" -i "t-pub-$pu" -q 1 -t "$topic" -m "{\"test\":\"$name\",\"nonce\":\"$nonce\"}" 2>&1)
  wait $spid
  if ! grep -qF "$nonce" "$out"; then
    ok "$name  [publisher saw: ${pubout:-<nothing>}; other messages seen: $(grep -vc "Timed out" "$out")]"
  else bad "$name" "subscriber received the test message: $(grep -F "$nonce" "$out")"; fi
  rm -f "$out"
}

# expect_connect_refused NAME ARGS... : connection must be refused
expect_connect_refused() {
  local name=$1; shift
  local o; o=$(mosquitto_pub -h "$HOST" -p $PORT "$@" -t lab/fridge01/sensors/primary -m x 2>&1); local rc=$?
  if [ $rc -ne 0 ] && echo "$o" | grep -qiE "not authori[sz]ed|refused|bad user"; then ok "$name  [$o]"
  else bad "$name" "rc=$rc out=$o"; fi
}

echo "# broker ACL tests against $HOST:$PORT at $(TS)"
echo "## positive"
expect_delivery "P1 simulator -> primary, admin receives"            simulator admin    lab/fridge01/sensors/primary
expect_delivery "P2 simulator -> ctrl/telemetry, detector receives"  simulator detector lab/fridge01/ctrl/telemetry
expect_delivery "P3 simulator -> energy, detector receives"          simulator detector lab/fridge01/energy
expect_delivery "P4 detector -> security/alerts, admin receives"     detector  admin    lab/fridge01/security/alerts
expect_delivery "P5 esp8266 -> sensors/reference, detector receives" esp8266   detector lab/fridge01/sensors/reference
expect_delivery "P8 esp8266 -> sensors/reference, simreader receives" esp8266  simreader lab/fridge01/sensors/reference
expect_delivery "P6 attacker -> primary, detector receives"          attacker  detector lab/fridge01/sensors/primary
expect_delivery "P7 loopback listener 127.0.0.1 (detector)"          simulator detector lab/fridge01/sensors/primary 127.0.0.1

echo "## negative"
expect_connect_refused "N1 anonymous connect refused"
expect_connect_refused "N2 wrong password refused"            -u simulator -P "wrong-$(date +%s)"
expect_connect_refused "N3 unknown user refused"              -u nobody -P whatever
# read denied (authorized publisher, subscriber without read right)
expect_no_delivery     "N4 simulator cannot read alerts"           detector  simulator lab/fridge01/security/alerts
expect_no_delivery     "N5 attacker cannot read anything (lab/fridge01/#)" simulator attacker lab/fridge01/sensors/primary 'lab/fridge01/#'
expect_no_delivery     "N6 esp8266 cannot read primary"            simulator esp8266   lab/fridge01/sensors/primary
expect_no_delivery     "N11 simreader cannot read primary"         simulator simreader lab/fridge01/sensors/primary
expect_no_delivery     "N12 simreader cannot read alerts (lab/fridge01/#)" detector simreader lab/fridge01/security/alerts 'lab/fridge01/#'
# publish denied (publisher without write right, authorized subscriber)
expect_no_delivery     "N7 esp8266 cannot publish to primary"      esp8266   detector  lab/fridge01/sensors/primary
expect_no_delivery     "N13 simreader cannot publish to reference" simreader detector  lab/fridge01/sensors/reference
expect_connect_refused "N14 old esp32 account no longer exists"     -u esp32 -P whatever
expect_no_delivery     "N8 simulator cannot publish fake alerts"   simulator detector  lab/fridge01/security/alerts
expect_no_delivery     "N9 attacker cannot publish to reference"   attacker  detector  lab/fridge01/sensors/reference
expect_no_delivery     "N10 detector cannot publish to primary"    detector  admin     lab/fridge01/sensors/primary

echo "## result: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
