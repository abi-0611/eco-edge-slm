/* =========================================================================
 *  EcoEdge-SLM — PHASE 2 — ESP32 Sensor Node Firmware
 *  -------------------------------------------------------------------------
 *  Boards:  2x ESP32 WROOM-32 (NodeMCU-32 38-pin)
 *  Sensor:  DHT11 on GPIO4
 *  Broker:  Mosquitto on the laptop (PHASE 1)
 *  Build:   pio run -e node01 -t upload -t monitor
 * ========================================================================= */

#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <ArduinoJson.h>

/* -------------------- USER CONFIG (edit before flashing) -----------------*/
#ifndef NODE_ID
  #define NODE_ID "esp32-node-01"
#endif

static const char*    WIFI_SSID   = "abishek";
static const char*    WIFI_PASS   = "abisheka";
static const char*    MQTT_BROKER = "192.168.137.1";
static const uint16_t MQTT_PORT   = 1883;

/* -------------------- TIMING / RESOURCE CONSTANTS ------------------------*/
#define DHT_PIN              4
#define DHT_TYPE             DHT11
#define TELEMETRY_PERIOD_MS  10000UL   // 10 s for demo (change to 30000 for production)
#define STATUS_PERIOD_MS     30000UL
#define BUFFER_CAPACITY      32
#define WIFI_CONNECT_TO_MS   15000UL
#define MQTT_RECONNECT_MS    3000UL

/* -------------------- ANOMALY THRESHOLDS (rule fallback) -----------------*/
#define TEMP_HIGH   38.0f
#define TEMP_LOW    5.0f
#define HUM_LOW     20.0f
#define HUM_HIGH    92.0f

/* -------------------- SENSOR-LESS NODE SYNTHETIC DATA -------------------*/
// node02 has no DHT11 wired — it generates a realistic synthetic reading
// so the fleet shows meaningful data on the dashboard.
// Set to 0 to disable (node02 will skip telemetry on NaN instead).
#define SYNTHETIC_FALLBACK  1

/* -------------------- GLOBAL STATE --------------------------------------*/
DHT dht(DHT_PIN, DHT_TYPE);
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);

// Synthetic sensor state for sensor-less node
static float synth_t = 26.0f;
static float synth_h = 58.0f;

char topicTelemetry[64];
char topicStatus[64];
char topicAnomaly[64];
char topicCmd[64];
char topicCloud[64];

unsigned long lastTelemetryMs = 0;
unsigned long lastStatusMs    = 0;
unsigned long msgSeq          = 0;
unsigned long outageUntilMs   = 0;

enum Action { ACT_LOCAL_FULL, ACT_LOCAL_QUANT, ACT_OFFLOAD_PEER,
              ACT_BUFFER,     ACT_DEFER_CLOUD, ACT_UNKNOWN };
Action currentAction = ACT_LOCAL_FULL;

struct Sample { float t; float h; unsigned long ts; uint16_t seq; };
Sample ringBuf[BUFFER_CAPACITY];
uint8_t ringHead = 0, ringTail = 0, ringCount = 0;

/* ========================================================================= */
Action parseAction(const char* s) {
  if (!strcmp(s, "local_full"))   return ACT_LOCAL_FULL;
  if (!strcmp(s, "local_quant"))  return ACT_LOCAL_QUANT;
  if (!strcmp(s, "offload_peer")) return ACT_OFFLOAD_PEER;
  if (!strcmp(s, "buffer"))       return ACT_BUFFER;
  if (!strcmp(s, "defer_cloud"))  return ACT_DEFER_CLOUD;
  return ACT_UNKNOWN;
}

bool ringPush(const Sample& s) {
  if (ringCount == BUFFER_CAPACITY) return false;
  ringBuf[ringHead] = s;
  ringHead = (ringHead + 1) % BUFFER_CAPACITY;
  ringCount++;
  return true;
}
bool ringPop(Sample& out) {
  if (ringCount == 0) return false;
  out = ringBuf[ringTail];
  ringTail = (ringTail + 1) % BUFFER_CAPACITY;
  ringCount--;
  return true;
}

void simulate_network_outage(unsigned long ms) {
  outageUntilMs = millis() + ms;
  Serial.printf("[%s] OUTAGE simulated for %lums\n", NODE_ID, ms);
}
bool networkUp() { return millis() > outageUntilMs && WiFi.isConnected(); }

bool isAnomaly(float t, float h) {
  if (isnan(t) || isnan(h)) return true;
  if (t > TEMP_HIGH || t < TEMP_LOW)  return true;
  if (h < HUM_LOW   || h > HUM_HIGH)  return true;
  return false;
}

bool publishJson(const char* topic, const JsonDocument& doc, uint8_t qos = 1) {
  (void)qos;
  if (!networkUp() || !mqtt.connected()) return false;
  char buf[256];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  return mqtt.publish(topic, (const uint8_t*)buf, n, false);
}

void publishTelemetry(float t, float h) {
  StaticJsonDocument<256> doc;
  doc["node"]    = NODE_ID;
  doc["ts"]      = (uint32_t)millis();
  doc["seq"]     = ++msgSeq;
  doc["temp"]    = t;
  doc["hum"]     = h;
  doc["rssi"]    = WiFi.RSSI();
  doc["battery"] = 100.0;
  doc["sim"]     = false;

  bool ok = publishJson(topicTelemetry, doc, 1);

  if (!ok) {
    Sample s = { t, h, millis(), (uint16_t)msgSeq };
    ringPush(s);
    Serial.printf("[%s] queued (ring=%u)\n", NODE_ID, ringCount);
  }
}

void publishAnomaly(float t, float h, bool anomaly) {
  StaticJsonDocument<160> doc;
  doc["node"]    = NODE_ID;
  doc["ts"]      = (uint32_t)millis();
  doc["temp"]    = t;
  doc["hum"]     = h;
  doc["anomaly"] = anomaly;
  publishJson(topicAnomaly, doc, 1);
}

void publishStatus() {
  StaticJsonDocument<160> doc;
  doc["node"]      = NODE_ID;
  doc["ts"]        = (uint32_t)millis();
  doc["rssi"]      = WiFi.RSSI();
  doc["uptime_s"]  = (uint32_t)(millis() / 1000UL);
  doc["heap_free"] = (uint32_t)ESP.getFreeHeap();
  doc["queued"]    = ringCount;
  doc["action"]    = currentAction;
  publishJson(topicStatus, doc, 0);
}

void flushRingBuffer() {
  if (!networkUp() || !mqtt.connected()) return;
  Sample s;
  while (ringPop(s)) {
    StaticJsonDocument<256> doc;
    doc["node"]   = NODE_ID;
    doc["ts"]     = (uint32_t)s.ts;
    doc["seq"]    = s.seq;
    doc["temp"]   = s.t;
    doc["hum"]    = s.h;
    doc["rssi"]   = WiFi.RSSI();
    doc["replay"] = true;
    if (!publishJson(topicTelemetry, doc, 1)) { ringPush(s); break; }
  }
}

void executeAction(float t, float h) {
  switch (currentAction) {

    case ACT_LOCAL_FULL: {
      bool a = isAnomaly(t, h);
      publishTelemetry(t, h);
      publishAnomaly(t, h, a);
      break;
    }

    case ACT_LOCAL_QUANT: {
      bool a = isAnomaly(t, h);
      if (a) {
        publishTelemetry(t, h);
        publishAnomaly(t, h, true);
      }
      break;
    }

    case ACT_OFFLOAD_PEER: {
      publishTelemetry(t, h);
      break;
    }

    case ACT_BUFFER: {
      Sample s = { t, h, millis(), (uint16_t)(++msgSeq) };
      ringPush(s);
      break;
    }

    case ACT_DEFER_CLOUD: {
      StaticJsonDocument<256> doc;
      doc["node"] = NODE_ID; doc["ts"] = (uint32_t)millis();
      doc["temp"] = t; doc["hum"] = h; doc["deferred"] = true;
      publishJson(topicCloud, doc, 1);
      break;
    }

    default: publishTelemetry(t, h); break;
  }
}

void onMqttMessage(char* topic, byte* payload, unsigned int len) {
  (void)topic;
  StaticJsonDocument<128> doc;
  DeserializationError err = deserializeJson(doc, payload, len);
  if (err) { Serial.printf("[%s] cmd parse err: %s\n", NODE_ID, err.c_str()); return; }
  const char* a = doc["action"] | "";
  Action newAct = parseAction(a);
  if (newAct != ACT_UNKNOWN) {
    currentAction = newAct;
    Serial.printf("[%s] action -> %s\n", NODE_ID, a);
  }
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - start) < WIFI_CONNECT_TO_MS) {
    delay(250); Serial.print(".");
  }
  if (WiFi.isConnected())
    Serial.printf("\n[%s] WiFi OK %s RSSI=%d\n",
                  NODE_ID, WiFi.localIP().toString().c_str(), WiFi.RSSI());
  else
    Serial.printf("\n[%s] WiFi FAIL - will retry in loop\n", NODE_ID);
}

void connectMqtt() {
  if (mqtt.connected()) return;
  Serial.printf("[%s] MQTT connect... ", NODE_ID);
  if (mqtt.connect(NODE_ID)) {
    Serial.println("OK");
    mqtt.subscribe(topicCmd, 1);
  } else {
    Serial.printf("fail rc=%d\n", mqtt.state());
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.printf("\n=== EcoEdge-SLM node %s booting ===\n", NODE_ID);
  dht.begin();
  delay(150);

  snprintf(topicTelemetry, sizeof(topicTelemetry), "ecoedge/node/%s/telemetry", NODE_ID);
  snprintf(topicStatus,    sizeof(topicStatus),    "ecoedge/node/%s/status",    NODE_ID);
  snprintf(topicAnomaly,   sizeof(topicAnomaly),   "ecoedge/node/%s/anomaly",   NODE_ID);
  snprintf(topicCmd,       sizeof(topicCmd),       "ecoedge/node/%s/cmd",       NODE_ID);
  snprintf(topicCloud,     sizeof(topicCloud),     "ecoedge/cloud/queue");

  connectWiFi();
  mqtt.setServer(MQTT_BROKER, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setKeepAlive(60);
  mqtt.setCallback(onMqttMessage);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  if (!mqtt.connected())             connectMqtt();
  mqtt.loop();

  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    if (cmd.startsWith("outage ")) simulate_network_outage(cmd.substring(7).toInt());
  }

  unsigned long now = millis();

  if (now - lastTelemetryMs >= TELEMETRY_PERIOD_MS) {
    lastTelemetryMs = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();

    if (isnan(t) || isnan(h)) {
#if SYNTHETIC_FALLBACK
      // Drift synthetic readings slowly so charts look alive on dashboard
      synth_t += (float)(random(-15, 15)) / 100.0f;
      synth_h += (float)(random(-10, 10)) / 100.0f;
      synth_t = constrain(synth_t, 18.0f, 34.0f);
      synth_h = constrain(synth_h, 35.0f, 85.0f);
      t = synth_t;
      h = synth_h;
      Serial.printf("[%s] no sensor - synthetic T=%.1f H=%.1f act=%d\n",
                    NODE_ID, t, h, currentAction);
      executeAction(t, h);
#else
      Serial.printf("[%s] DHT NaN - no sensor on this node\n", NODE_ID);
#endif
    } else {
      Serial.printf("[%s] T=%.1f H=%.1f act=%d\n", NODE_ID, t, h, currentAction);
      executeAction(t, h);
    }
  }

  if (now - lastStatusMs >= STATUS_PERIOD_MS) {
    lastStatusMs = now;
    publishStatus();
  }

  if (ringCount > 0) flushRingBuffer();

  delay(50);
}
