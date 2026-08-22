#include <WiFi.h>
#include <HTTPClient.h>
#include <SPI.h>
#include <Preferences.h>
#include <GxEPD2_7C.h>
#include <esp_heap_caps.h>
#include <esp_sleep.h>
#include <driver/rtc_io.h>
#include <time.h>
#include "config.h"

// Waveshare 5.65" 7-colour ACeP / Good Display GDEP0565D90 (AB1024 flex)
#define EPD_BUSY  7
#define EPD_RST   8
#define EPD_DC    9
#define EPD_CS   10
#define EPD_MOSI 11
#define EPD_SCK  12

#define BTN_PHOTO     4
#define BTN_ART       5
#define BTN_NATURE    6
#define STATUS_LED   14
#define BAT_ADC       1

constexpr float R_TOP = 220000.0f;
constexpr float R_BOTTOM = 100000.0f;
constexpr size_t FRAME_BYTES = 600UL * 448UL / 2UL;
constexpr uint64_t BUTTON_WAKE_MASK =
  (1ULL << BTN_PHOTO) | (1ULL << BTN_ART) | (1ULL << BTN_NATURE);

GxEPD2_7C<GxEPD2_565c_GDEP0565D90, 1> display(
  GxEPD2_565c_GDEP0565D90(EPD_CS, EPD_DC, EPD_RST, EPD_BUSY)
);

Preferences prefs;

enum Mode : uint8_t { MODE_PHOTO = 0, MODE_ART = 1, MODE_NATURE = 2 };

const char* modeName(Mode m) {
  switch (m) {
    case MODE_ART: return "abstract"; // API compatibility: this mode contains curated Art.
    case MODE_NATURE: return "nature";
    default: return "photo";
  }
}

uint32_t crc32(const uint8_t* data, size_t len) {
  uint32_t crc = 0xFFFFFFFFUL;
  for (size_t i = 0; i < len; ++i) {
    crc ^= data[i];
    for (int b = 0; b < 8; ++b) {
      crc = (crc >> 1) ^ (0xEDB88320UL & (-(int32_t)(crc & 1)));
    }
  }
  return ~crc;
}

void initBatteryAdc() {
  pinMode(BAT_ADC, INPUT);
  analogReadResolution(12);
  analogSetAttenuation(ADC_6db);
  (void)analogRead(BAT_ADC);
  delay(10);
}

float readBatteryVoltage() {
  uint32_t sumMv = 0;
  constexpr int samples = 32;
  for (int i = 0; i < samples; ++i) {
    sumMv += analogReadMilliVolts(BAT_ADC);
    delay(2);
  }
  const float adcMv = sumMv / (float)samples;
  return (adcMv * (R_TOP + R_BOTTOM) / R_BOTTOM / 1000.0f) * BAT_CAL;
}

int batteryPercent(float v) {
  struct Point { float v; int p; };
  static const Point curve[] = {
    {4.20f,100}, {4.10f,90}, {4.00f,80}, {3.90f,70}, {3.80f,55},
    {3.70f,35},  {3.60f,20}, {3.50f,10}, {3.40f,5},  {3.30f,0}
  };
  constexpr int n = sizeof(curve) / sizeof(curve[0]);
  if (v >= curve[0].v) return 100;
  if (v <= curve[n - 1].v) return 0;
  for (int i = 0; i < n - 1; ++i) {
    if (v <= curve[i].v && v >= curve[i + 1].v) {
      const float t = (v - curve[i + 1].v) / (curve[i].v - curve[i + 1].v);
      return (int)round(curve[i + 1].p + t * (curve[i].p - curve[i + 1].p));
    }
  }
  return 0;
}

bool connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  const unsigned long started = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - started < 15000) {
    delay(250);
  }
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi connection failed");
    return false;
  }
  Serial.print("WiFi IP: ");
  Serial.println(WiFi.localIP());
  return true;
}

void waitForRealBusyEnd() {
  const unsigned long started = millis();
  while (digitalRead(EPD_BUSY) == LOW && millis() - started < 10000) {
    delay(50);
  }
}

bool downloadFrame(Mode mode, const char* action, int batteryPct, uint8_t* frame) {
  String url = String(SERVER_BASE) + "/api/frame?mode=" + modeName(mode) +
               "&action=" + action + "&battery=" + String(batteryPct);

  HTTPClient http;
  http.setConnectTimeout(8000);
  http.setTimeout(30000);
  const char* keys[] = {"X-Frame-Bytes", "X-CRC32"};
  http.collectHeaders(keys, 2);
  if (!http.begin(url)) return false;

  const int code = http.GET();
  if (code != HTTP_CODE_OK) {
    Serial.printf("HTTP %d\n", code);
    http.end();
    return false;
  }

  if (http.header("X-Frame-Bytes").toInt() != (int)FRAME_BYTES) {
    http.end();
    return false;
  }

  WiFiClient* stream = http.getStreamPtr();
  size_t total = 0;
  unsigned long lastData = millis();
  while (total < FRAME_BYTES) {
    const int available = stream->available();
    if (available > 0) {
      const size_t want = min((size_t)available, FRAME_BYTES - total);
      const int got = stream->readBytes(frame + total, want);
      if (got > 0) {
        total += got;
        lastData = millis();
      }
    } else {
      if (!http.connected() || millis() - lastData > 7000) break;
      delay(1);
    }
  }

  const String crcHeader = http.header("X-CRC32");
  http.end();
  if (total != FRAME_BYTES || crcHeader.length() != 8) return false;
  return crc32(frame, FRAME_BYTES) == strtoul(crcHeader.c_str(), nullptr, 16);
}

bool showFrame(Mode mode, const char* action) {
  digitalWrite(STATUS_LED, HIGH);
  const float volts = readBatteryVoltage();
  const int pct = batteryPercent(volts);
  Serial.printf("Battery %.3f V / %d%%\n", volts, pct);

  if (!connectWiFi()) return false;

  uint8_t* frame = (uint8_t*)heap_caps_malloc(FRAME_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (!frame) {
    Serial.println("PSRAM allocation failed");
    return false;
  }

  const bool ok = downloadFrame(mode, action, pct, frame);
  if (!ok) {
    free(frame);
    return false;
  }

  Serial.println("Refreshing panel...");
  display.epd2.drawNative(frame, nullptr, 0, 0, 600, 448, false, false, false);
  waitForRealBusyEnd();
  free(frame);
  return true;
}

uint64_t secondsUntilNextNightlyWake() {
#if DEBUG_TIMER_SECONDS > 0
  return DEBUG_TIMER_SECONDS;
#else
  configTzTime(FRAME_TZ, "pool.ntp.org", "time.google.com");
  struct tm nowTm {};
  if (!getLocalTime(&nowTm, 7000)) {
    Serial.println("NTP failed; fallback sleep 24h");
    return 24ULL * 60ULL * 60ULL;
  }

  time_t now = mktime(&nowTm);
  struct tm target = nowTm;
  target.tm_hour = NIGHT_HOUR;
  target.tm_min = NIGHT_MINUTE;
  target.tm_sec = 0;
  time_t next = mktime(&target);
  if (next <= now) {
    target.tm_mday += 1;
    next = mktime(&target);
  }
  return (uint64_t)max((time_t)60, next - now);
#endif
}

void prepareButtonsForSleep() {
  const gpio_num_t pins[] = {
    (gpio_num_t)BTN_PHOTO, (gpio_num_t)BTN_ART, (gpio_num_t)BTN_NATURE
  };
  for (auto pin : pins) {
    rtc_gpio_deinit(pin);
    rtc_gpio_init(pin);
    rtc_gpio_set_direction(pin, RTC_GPIO_MODE_INPUT_ONLY);
    rtc_gpio_pullup_en(pin);
    rtc_gpio_pulldown_dis(pin);
  }
}

void enterDeepSleep() {
  digitalWrite(STATUS_LED, LOW);
  const uint64_t seconds = secondsUntilNextNightlyWake();
  Serial.printf("Sleeping for %llu s\n", (unsigned long long)seconds);

  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  display.hibernate();

  prepareButtonsForSleep();
  esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);
  esp_sleep_enable_ext1_wakeup(BUTTON_WAKE_MASK, ESP_EXT1_WAKEUP_ANY_LOW);
  esp_sleep_enable_timer_wakeup(seconds * 1000000ULL);
  Serial.flush();
  esp_deep_sleep_start();
}

Mode modeFromWake(uint64_t wakeBits, Mode current, bool& sameMode) {
  sameMode = false;
  if (wakeBits & (1ULL << BTN_PHOTO)) {
    sameMode = current == MODE_PHOTO;
    return MODE_PHOTO;
  }
  if (wakeBits & (1ULL << BTN_ART)) {
    sameMode = current == MODE_ART;
    return MODE_ART;
  }
  if (wakeBits & (1ULL << BTN_NATURE)) {
    sameMode = current == MODE_NATURE;
    return MODE_NATURE;
  }
  return current;
}

void setup() {
  Serial.begin(115200);
  delay(300);

  rtc_gpio_deinit((gpio_num_t)BTN_PHOTO);
  rtc_gpio_deinit((gpio_num_t)BTN_ART);
  rtc_gpio_deinit((gpio_num_t)BTN_NATURE);
  pinMode(BTN_PHOTO, INPUT_PULLUP);
  pinMode(BTN_ART, INPUT_PULLUP);
  pinMode(BTN_NATURE, INPUT_PULLUP);
  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, LOW);

  pinMode(EPD_CS, OUTPUT);
  pinMode(EPD_DC, OUTPUT);
  pinMode(EPD_RST, OUTPUT);
  pinMode(EPD_BUSY, INPUT);
  digitalWrite(EPD_CS, HIGH);
  digitalWrite(EPD_DC, HIGH);
  digitalWrite(EPD_RST, HIGH);
  SPI.begin(EPD_SCK, -1, EPD_MOSI, EPD_CS);
  display.init(115200, true, 10, false);

  initBatteryAdc();
  Serial.printf("PSRAM: %s / %u MB\n", psramFound() ? "OK" : "missing",
                psramFound() ? ESP.getPsramSize() / 1024 / 1024 : 0);

  prefs.begin("pfv4", false);
  Mode current = (Mode)min((uint8_t)MODE_NATURE, prefs.getUChar("mode", MODE_PHOTO));

  const esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
  const uint64_t wakeBits = (cause == ESP_SLEEP_WAKEUP_EXT1) ? esp_sleep_get_ext1_wakeup_status() : 0;

  Mode requested = current;
  const char* action = "current";

  if (cause == ESP_SLEEP_WAKEUP_TIMER) {
    action = "next";
  } else if (cause == ESP_SLEEP_WAKEUP_EXT1) {
    bool sameMode = false;
    requested = modeFromWake(wakeBits, current, sameMode);
    action = sameMode ? "next" : "current";
  }

  if (showFrame(requested, action)) {
    prefs.putUChar("mode", (uint8_t)requested);
  }

  enterDeepSleep();
}

void loop() {}
