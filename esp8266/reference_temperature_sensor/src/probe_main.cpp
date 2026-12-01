// DHT11 pin finder (Task 3.2). No legacy sketch was available, so this env tries a DHT11 read on every
// NodeMCU pin that is safe to use as an input and prints which one answers.
//     pio run -e probe -t upload && pio device monitor -b 115200
// Skipped: D0/GPIO16 (no pull-up), D8/GPIO15 (boot strap, pulled low), RX/TX (serial), SD pins (flash).
#include <Arduino.h>
#include <DHT.h>

struct Candidate {
  const char* label;
  uint8_t pin;
  DHT* dht;
  uint32_t ok;
};

static Candidate pins[] = {
    {"D1 (GPIO5)", D1, nullptr, 0}, {"D2 (GPIO4)", D2, nullptr, 0},   {"D3 (GPIO0)", D3, nullptr, 0},
    {"D4 (GPIO2)", D4, nullptr, 0}, {"D5 (GPIO14)", D5, nullptr, 0}, {"D6 (GPIO12)", D6, nullptr, 0},
    {"D7 (GPIO13)", D7, nullptr, 0},
};
static uint32_t round_ = 0;
static unsigned long last = 0;

void setup() {
  Serial.begin(115200);
  Serial.println("\n[probe] DHT11 pin finder");
  for (auto& c : pins) {
    c.dht = new DHT(c.pin, DHT11);
    c.dht->begin();
  }
  last = millis();
}

void loop() {
  if (millis() - last < 3000) {
    yield();
    return;
  }
  last = millis();
  round_++;
  Serial.printf("[probe] round %u\n", round_);
  for (auto& c : pins) {
    bool ok = c.dht->read(true);
    float t = c.dht->readTemperature(), h = c.dht->readHumidity();
    if (ok && !isnan(t) && !isnan(h)) {
      c.ok++;
      Serial.printf("[probe]   %-12s FOUND  T=%.1f C RH=%.0f %%  (ok %u/%u)\n", c.label, t, h, c.ok, round_);
    } else {
      Serial.printf("[probe]   %-12s -\n", c.label);
    }
    yield();
  }
}
