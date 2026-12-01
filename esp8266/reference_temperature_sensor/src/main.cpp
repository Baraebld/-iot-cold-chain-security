// IoT Cold-Chain Security - ESP8266 NodeMCU + DHT11 independent PHYSICAL reference sensor (Task 3.2).
//
// Publishes to lab/fridge01/sensors/reference (MQTT user esp8266, QoS 0) every PUBLISH_INTERVAL_MS, and at
// once when sensor_status changes. The DHT11 is read every READ_INTERVAL_MS (5 s; the DHT11 allows >= 2 s).
//
// Published value = the LATEST valid read (not a median): with 2 reads per 10 s a median adds nothing over
// the DHT11's 1 C resolution but would add lag; smoothing is done on the receiving side (docs/reference_sensor.md).
//
// sensor_status of the latest read:
//   ok           : valid read, T_MIN_C <= T <= T_MAX_C and RH_MIN_PCT <= RH <= RH_MAX_PCT
//   invalid      : a value outside those ranges, or |T - previous read| > MAX_JUMP_C
//   disconnected : NaN (failed read) on >= DISCONNECT_AFTER_FAILS reads in a row
//   1-2 failed reads in a row keep the previous status; with "ok" the last valid read (<= 10 s old) is sent
//   and consecutive_read_failures shows the glitch. Whenever the status is not ok, temperature_c and
//   humidity_pct are null (the last good value is never sent).
//
// Time: SNTP from the Pi (chrony). Until synced: "timestamp": null, "time_synced": false (never a 1970 time).
// Main loop is non-blocking (millis() timers, no delay()); Wi-Fi reconnects by itself, MQTT is retried every
// MQTT_RETRY_MS. boot_id = 32-bit hardware random number per boot; sequence restarts at 1 on every boot.

#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <coredecls.h>  // settimeofday_cb
#include <sys/time.h>
#include <time.h>

#include "config.h"
#include "dht11_reader.h"  // own reader: the Adafruit library cannot use D0/GPIO16
#include "secrets.h"  // WIFI_SSID, WIFI_PSK, MQTT_USER, MQTT_PASSWORD (gitignored)

enum SensorStatus { ST_NONE, ST_OK, ST_INVALID, ST_DISCONNECTED };
static const char* statusName(SensorStatus s) {
  switch (s) {
    case ST_OK: return "ok";
    case ST_INVALID: return "invalid";
    case ST_DISCONNECTED: return "disconnected";
    default: return "none";
  }
}

static Dht11Reader dht(DHT_PIN);
static WiFiClient net;
static PubSubClient mqtt(net);
static WiFiEventHandler onGotIp, onDisconnected;

static char bootId[9];
static uint32_t sequence = 0;
static uint32_t mqttConnects = 0;

static SensorStatus status = ST_NONE;
static uint32_t consecutiveFails = 0;
static float lastRawT = NAN;   // previous non-NaN read (for the jump rule)
static float validT = NAN, validRH = NAN;

static unsigned long lastRead = 0, lastPublish = 0, lastMqttTry = 0, lastWifiLog = 0;
static bool firstRead = true;
static volatile bool ntpEvent = false;

static bool timeSynced() { return time(nullptr) > 1704067200;  /* 2024-01-01: anything earlier = not synced */ }

static bool isoNow(char* out, size_t n) {
  if (!timeSynced()) return false;
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  struct tm tmv;
  gmtime_r(&tv.tv_sec, &tmv);
  size_t k = strftime(out, n, "%Y-%m-%dT%H:%M:%S", &tmv);
  snprintf(out + k, n - k, ".%03ldZ", (long)(tv.tv_usec / 1000));
  return true;
}

static void fmtNum(char* out, size_t n, float v) {
  if (isnan(v)) {
    strncpy(out, "null", n);
  } else {
    dtostrf(v, 0, 1, out);
  }
}

static void readSensor() {
  float t = NAN, rh = NAN;
  bool ok = dht.read(t, rh);  // false = no response / bad checksum (treated like the library's NaN)
  SensorStatus prev = status;
  const char* why = "";
  if (!ok || isnan(t) || isnan(rh)) {
    consecutiveFails++;
    if (consecutiveFails >= DISCONNECT_AFTER_FAILS) {
      status = ST_DISCONNECTED;
      validT = validRH = NAN;
      why = "no response";
    } else {
      why = "failed read (glitch, status kept)";
    }
    Serial.printf("[read] FAILED (NaN) fails=%u status=%s (%s)\n", consecutiveFails, statusName(status), why);
  } else {
    consecutiveFails = 0;
    bool jump = !isnan(lastRawT) && fabsf(t - lastRawT) > MAX_JUMP_C;
    lastRawT = t;
    if (t < T_MIN_C || t > T_MAX_C || rh < RH_MIN_PCT || rh > RH_MAX_PCT) {
      status = ST_INVALID;
      why = "out of DHT11 range";
    } else if (jump) {
      status = ST_INVALID;
      why = "jump > 5 C";
    } else {
      status = ST_OK;
    }
    if (status == ST_OK) {
      validT = t;
      validRH = rh;
    } else {
      validT = validRH = NAN;
    }
    Serial.printf("[read] T=%.1f C RH=%.0f %% status=%s %s\n", t, rh, statusName(status), why);
  }
  if (status != prev && prev != ST_NONE) {
    Serial.printf("[read] status change %s -> %s\n", statusName(prev), statusName(status));
  }
}

static void publish() {
  if (status == ST_NONE || !mqtt.connected()) return;
  sequence++;
  char ts[32], tbuf[12], hbuf[12], payload[400];
  bool synced = isoNow(ts, sizeof(ts));
  bool sendValue = status == ST_OK;
  fmtNum(tbuf, sizeof(tbuf), sendValue ? validT : NAN);
  fmtNum(hbuf, sizeof(hbuf), sendValue ? validRH : NAN);
  char tsField[40];
  if (synced) {
    snprintf(tsField, sizeof(tsField), "\"%s\"", ts);
  } else {
    strcpy(tsField, "null");
  }
  int n = snprintf(payload, sizeof(payload),
                   "{\"device_id\":\"%s\",\"boot_id\":\"%s\",\"sequence\":%u,\"timestamp\":%s,"
                   "\"time_synced\":%s,\"temperature_c\":%s,\"humidity_pct\":%s,\"sensor_model\":\"%s\","
                   "\"sensor_status\":\"%s\",\"consecutive_read_failures\":%u}",
                   DEVICE_ID, bootId, sequence, tsField, synced ? "true" : "false", tbuf, hbuf, SENSOR_MODEL,
                   statusName(status), consecutiveFails);
  bool sent = n > 0 && n < (int)sizeof(payload) && mqtt.publish(MQTT_TOPIC, payload, false);
  Serial.printf("[mqtt] publish seq=%u %s %s\n", sequence, sent ? "ok" : "FAILED", payload);
}

static void mqttMaintain(unsigned long now) {
  if (WiFi.status() != WL_CONNECTED) return;
  if (mqtt.connected()) {
    mqtt.loop();
    return;
  }
  if (lastMqttTry != 0 && now - lastMqttTry < MQTT_RETRY_MS) return;
  lastMqttTry = now;
  Serial.printf("[mqtt] connecting to %s:%d as %s ...\n", MQTT_HOST, MQTT_PORT, MQTT_USER);
  if (mqtt.connect(MQTT_CLIENT_ID, MQTT_USER, MQTT_PASSWORD)) {
    mqttConnects++;
    Serial.printf("[mqtt] MQTT connected (connect #%u)\n", mqttConnects);
  } else {
    // -4 timeout, -2 connect failed, 4 bad credentials, 5 not authorized (PubSubClient state codes)
    Serial.printf("[mqtt] MQTT connect failed, state=%d; retry in %lu s\n", mqtt.state(), MQTT_RETRY_MS / 1000);
  }
}

void setup() {
  Serial.begin(115200);
  Serial.println();
  Serial.printf("\n[boot] %s DHT11 reference sensor, reset reason: %s\n", DEVICE_ID, ESP.getResetReason().c_str());

  WiFi.persistent(false);  // do not wear the flash with Wi-Fi settings
  WiFi.mode(WIFI_STA);
  WiFi.setSleepMode(WIFI_NONE_SLEEP);
  WiFi.hostname(DEVICE_ID);
  WiFi.setAutoReconnect(true);
  // hardware RNG (random once the RF is on) mixed with the cycle counter
  snprintf(bootId, sizeof(bootId), "%08x", (unsigned)(ESP.random() ^ ESP.getCycleCount()));
  Serial.printf("[boot] boot_id=%s, DHT11 on pin %d, read every %lu s, publish every %lu s\n", bootId, DHT_PIN,
                READ_INTERVAL_MS / 1000, PUBLISH_INTERVAL_MS / 1000);

  onGotIp = WiFi.onStationModeGotIP([](const WiFiEventStationModeGotIP& e) {
    Serial.printf("[wifi] WiFi connected, ip=%s rssi=%d dBm\n", e.ip.toString().c_str(), WiFi.RSSI());
  });
  onDisconnected = WiFi.onStationModeDisconnected([](const WiFiEventStationModeDisconnected& e) {
    Serial.printf("[wifi] WiFi disconnected (reason %d), reconnecting automatically\n", e.reason);
  });
  settimeofday_cb([]() { ntpEvent = true; });
  configTime(0, 0, NTP_SERVER);  // UTC, SNTP server = the Pi
  WiFi.begin(WIFI_SSID, WIFI_PSK);
  Serial.printf("[wifi] connecting to \"%s\" ...\n", WIFI_SSID);

  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);
  mqtt.setSocketTimeout(3);
  mqtt.setBufferSize(512);

  dht.begin();
  lastRead = millis();  // first read READ_INTERVAL_MS after boot (DHT11 needs ~1 s after power-up)
}

void loop() {
  unsigned long now = millis();

  if (ntpEvent) {
    ntpEvent = false;
    char ts[32];
    if (isoNow(ts, sizeof(ts))) Serial.printf("[ntp] NTP synced from %s: %s\n", NTP_SERVER, ts);
  }

  if (now - lastRead >= READ_INTERVAL_MS) {
    lastRead = now;
    SensorStatus before = status;
    readSensor();
    if (firstRead || status != before) {  // first determination or a status change: publish at once
      firstRead = false;
      lastPublish = now;
      publish();
    }
  }

  mqttMaintain(now);

  if (now - lastPublish >= PUBLISH_INTERVAL_MS) {
    lastPublish = now;
    publish();
  }

  if (now - lastWifiLog >= WIFI_STATUS_LOG_MS && WiFi.status() != WL_CONNECTED) {
    lastWifiLog = now;
    Serial.printf("[wifi] not connected (status %d)\n", WiFi.status());
  }
  yield();
}
