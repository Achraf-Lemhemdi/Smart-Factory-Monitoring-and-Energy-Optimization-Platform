"""
============================================================
  Smart Factory Monitoring and Energy Optimization Platform
  ESP32 + MQTT + Node-RED + Cloud Computing + Industrial Sensors
============================================================

PROJECT STRUCTURE:
  1. ESP32 Firmware (MicroPython)
  2. MQTT Broker Configuration (Mosquitto)
  3. Node-RED Flow (JSON Export)
  4. Cloud Backend (Python/Flask + MQTT)
  5. Dashboard HTML (served via Node-RED / Cloud)
  6. Alert & Threshold Engine
"""

# ─────────────────────────────────────────────────────────────
# FILE 1: ESP32 FIRMWARE  →  main.py  (MicroPython)
# Flash this onto the ESP32 using Thonny or esptool
# ─────────────────────────────────────────────────────────────
ESP32_MAIN_PY = '''
import time
import ujson
import network
import machine
from umqtt.simple import MQTTClient

# ── WiFi Configuration ────────────────────────────────────────
WIFI_SSID     = "YOUR_WIFI_SSID"
WIFI_PASSWORD = "YOUR_WIFI_PASSWORD"

# ── MQTT Broker Configuration ─────────────────────────────────
MQTT_BROKER   = "mqtt.your-cloud-broker.com"   # e.g. HiveMQ, AWS IoT
MQTT_PORT     = 1883
MQTT_USER     = "iot_user"
MQTT_PASSWORD = "iot_password"
MQTT_CLIENT_ID = "esp32_factory_01"

# ── MQTT Topics ───────────────────────────────────────────────
TOPIC_TEMPERATURE = b"factory/zone1/temperature"
TOPIC_HUMIDITY    = b"factory/zone1/humidity"
TOPIC_PRESSURE    = b"factory/zone1/pressure"
TOPIC_VIBRATION   = b"factory/zone1/vibration"
TOPIC_CURRENT     = b"factory/zone1/current"
TOPIC_STATUS      = b"factory/zone1/status"
TOPIC_ALERT       = b"factory/zone1/alert"
TOPIC_CMD         = b"factory/zone1/cmd"       # subscribe for commands

# ── Sensor Pins ───────────────────────────────────────────────
PIN_DHT22       = 4     # DHT22 Temperature & Humidity
PIN_VIBRATION   = 34    # ADXL345 or analog vibration sensor
PIN_CURRENT     = 35    # ACS712 Current Sensor (analog)
PIN_PRESSURE_SDA = 21   # BMP280 SDA
PIN_PRESSURE_SCL = 22   # BMP280 SCL
PIN_STATUS_LED  = 2     # Built-in LED

# ── Thresholds ────────────────────────────────────────────────
TEMP_MAX    = 75.0    # °C
HUMID_MAX   = 85.0    # %
VIBRATION_MAX = 2.5   # g-force
CURRENT_MAX   = 15.0  # Amperes

# ── Global Variables ──────────────────────────────────────────
client = None
led    = machine.Pin(PIN_STATUS_LED, machine.Pin.OUT)

# ─────────────────────────────────────────────────────────────
def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("[WiFi] Connecting to", WIFI_SSID)
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        timeout = 15
        while not wlan.isconnected() and timeout > 0:
            time.sleep(1)
            timeout -= 1
            led.value(not led.value())
    if wlan.isconnected():
        print("[WiFi] Connected:", wlan.ifconfig())
        led.value(1)
    else:
        print("[WiFi] FAILED — restarting")
        machine.reset()

# ─────────────────────────────────────────────────────────────
def connect_mqtt():
    global client
    client = MQTTClient(
        MQTT_CLIENT_ID, MQTT_BROKER,
        port=MQTT_PORT,
        user=MQTT_USER,
        password=MQTT_PASSWORD,
        keepalive=60
    )
    client.set_callback(on_message)
    client.connect()
    client.subscribe(TOPIC_CMD)
    print("[MQTT] Connected to broker:", MQTT_BROKER)
    publish_status("online")

# ─────────────────────────────────────────────────────────────
def on_message(topic, msg):
    """Handle incoming MQTT commands from Node-RED / Cloud."""
    print("[CMD]", topic, msg)
    cmd = ujson.loads(msg)
    if cmd.get("action") == "reboot":
        machine.reset()
    elif cmd.get("action") == "led_on":
        led.value(1)
    elif cmd.get("action") == "led_off":
        led.value(0)

# ─────────────────────────────────────────────────────────────
def read_dht22():
    """Read temperature and humidity from DHT22."""
    import dht
    sensor = dht.DHT22(machine.Pin(PIN_DHT22))
    sensor.measure()
    return sensor.temperature(), sensor.humidity()

def read_bmp280():
    """Read barometric pressure from BMP280 via I2C."""
    from machine import I2C, Pin
    i2c = I2C(0, sda=Pin(PIN_PRESSURE_SDA), scl=Pin(PIN_PRESSURE_SCL))
    # BMP280 address = 0x76
    BMP280_ADDR = 0x76
    raw = i2c.readfrom_mem(BMP280_ADDR, 0xF7, 6)
    adc_P = (raw[0] << 12) | (raw[1] << 4) | (raw[2] >> 4)
    pressure = adc_P / 100.0  # simplified conversion → hPa
    return round(pressure, 2)

def read_vibration():
    """Read vibration level from analog sensor (0-4095 → g-force)."""
    adc = machine.ADC(machine.Pin(PIN_VIBRATION))
    adc.atten(machine.ADC.ATTN_11DB)
    raw = adc.read()
    g_force = (raw / 4095.0) * 4.0   # 0–4 g scale
    return round(g_force, 3)

def read_current():
    """Read current draw from ACS712 sensor."""
    adc = machine.ADC(machine.Pin(PIN_CURRENT))
    adc.atten(machine.ADC.ATTN_11DB)
    raw = adc.read()
    voltage = (raw / 4095.0) * 3.3
    current = (voltage - 1.65) / 0.185   # ACS712-5A: 185 mV/A
    return round(abs(current), 3)

# ─────────────────────────────────────────────────────────────
def publish_status(state):
    payload = ujson.dumps({"device": MQTT_CLIENT_ID, "status": state})
    client.publish(TOPIC_STATUS, payload, retain=True)

def check_and_publish_alerts(temp, humid, vibration, current):
    alerts = []
    if temp    > TEMP_MAX:       alerts.append({"type":"TEMP",      "value":temp,      "limit":TEMP_MAX})
    if humid   > HUMID_MAX:      alerts.append({"type":"HUMIDITY",  "value":humid,     "limit":HUMID_MAX})
    if vibration > VIBRATION_MAX:alerts.append({"type":"VIBRATION", "value":vibration, "limit":VIBRATION_MAX})
    if current > CURRENT_MAX:    alerts.append({"type":"CURRENT",   "value":current,   "limit":CURRENT_MAX})
    if alerts:
        payload = ujson.dumps({"device": MQTT_CLIENT_ID, "alerts": alerts, "ts": time.time()})
        client.publish(TOPIC_ALERT, payload)
        print("[ALERT]", payload)

# ─────────────────────────────────────────────────────────────
def main_loop():
    READ_INTERVAL = 5   # seconds between readings
    while True:
        try:
            # Poll for incoming commands
            client.check_msg()

            # Read sensors
            temp, humid = read_dht22()
            pressure    = read_bmp280()
            vibration   = read_vibration()
            current     = read_current()

            ts = time.time()

            # Publish each sensor individually
            client.publish(TOPIC_TEMPERATURE, ujson.dumps({"v": temp,      "unit":"C",   "ts": ts}))
            client.publish(TOPIC_HUMIDITY,    ujson.dumps({"v": humid,     "unit":"%",   "ts": ts}))
            client.publish(TOPIC_PRESSURE,    ujson.dumps({"v": pressure,  "unit":"hPa", "ts": ts}))
            client.publish(TOPIC_VIBRATION,   ujson.dumps({"v": vibration, "unit":"g",   "ts": ts}))
            client.publish(TOPIC_CURRENT,     ujson.dumps({"v": current,   "unit":"A",   "ts": ts}))

            # Check thresholds and alert
            check_and_publish_alerts(temp, humid, vibration, current)

            print(f"[DATA] T={temp}°C H={humid}% P={pressure}hPa Vib={vibration}g I={current}A")

        except OSError as e:
            print("[ERROR] Sensor/MQTT error:", e)
            connect_mqtt()

        time.sleep(READ_INTERVAL)

# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    connect_wifi()
    connect_mqtt()
    main_loop()
'''

# ─────────────────────────────────────────────────────────────
# FILE 2: CLOUD BACKEND  →  cloud_backend.py  (Python / Flask)
# Deploy on AWS EC2 / Google Cloud / Azure VM
# ─────────────────────────────────────────────────────────────
CLOUD_BACKEND_PY = '''
"""
Cloud Backend Service
  - Subscribes to all factory MQTT topics
  - Stores readings in SQLite (swap for PostgreSQL in production)
  - Exposes REST API for dashboard / Node-RED HTTP nodes
  - Sends email/SMS alerts via SMTP / Twilio
"""

import json, time, sqlite3, threading, smtplib
from datetime import datetime
from email.mime.text import MIMEText
from flask import Flask, jsonify, request
import paho.mqtt.client as mqtt

# ── Configuration ─────────────────────────────────────────────
MQTT_BROKER   = "mqtt.your-cloud-broker.com"
MQTT_PORT     = 1883
MQTT_USER     = "iot_user"
MQTT_PASSWORD = "iot_password"
DB_PATH       = "iot_data.db"

SMTP_HOST     = "smtp.gmail.com"
SMTP_PORT     = 587
SMTP_USER     = "alerts@yourcompany.com"
SMTP_PASS     = "your_app_password"
ALERT_EMAIL   = "engineer@yourcompany.com"

app = Flask(__name__)

# ── Database Setup ─────────────────────────────────────────────
def init_db():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            device    TEXT NOT NULL,
            sensor    TEXT NOT NULL,
            value     REAL NOT NULL,
            unit      TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS alerts (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            device    TEXT,
            type      TEXT,
            value     REAL,
            limit_val REAL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    con.commit()
    con.close()

def insert_reading(device, sensor, value, unit):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO readings (device,sensor,value,unit) VALUES (?,?,?,?)",
        (device, sensor, value, unit)
    )
    con.commit()
    con.close()

def insert_alert(device, atype, value, limit_val):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO alerts (device,type,value,limit_val) VALUES (?,?,?,?)",
        (device, atype, value, limit_val)
    )
    con.commit()
    con.close()

# ── Email Alert ────────────────────────────────────────────────
def send_email_alert(subject, body):
    try:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"]    = SMTP_USER
        msg["To"]      = ALERT_EMAIL
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        print("[EMAIL] Alert sent:", subject)
    except Exception as e:
        print("[EMAIL ERROR]", e)

# ── MQTT Callbacks ─────────────────────────────────────────────
TOPIC_MAP = {
    "temperature": "°C",
    "humidity":    "%",
    "pressure":    "hPa",
    "vibration":   "g",
    "current":     "A",
}

def on_connect(client, userdata, flags, rc):
    print(f"[MQTT] Connected (rc={rc})")
    client.subscribe("factory/#")   # subscribe to all factory topics

def on_message(client, userdata, msg):
    topic = msg.topic
    try:
        payload = json.loads(msg.payload.decode())
    except Exception:
        return

    parts  = topic.split("/")   # e.g. factory/zone1/temperature
    device = f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else topic
    sensor = parts[-1] if len(parts) >= 3 else "unknown"

    if sensor == "alert":
        for alert in payload.get("alerts", []):
            insert_alert(device, alert["type"], alert["value"], alert["limit"])
            send_email_alert(
                f"⚠️ IoT ALERT: {alert['type']} on {device}",
                f"Sensor {alert['type']} exceeded limit!\n"
                f"Value: {alert['value']}\nLimit: {alert['limit']}\n"
                f"Device: {device}\nTime: {datetime.now()}"
            )
    elif sensor in TOPIC_MAP:
        v = payload.get("v")
        u = payload.get("unit", TOPIC_MAP[sensor])
        if v is not None:
            insert_reading(device, sensor, v, u)

def start_mqtt():
    mq = mqtt.Client()
    mq.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    mq.on_connect = on_connect
    mq.on_message = on_message
    mq.connect(MQTT_BROKER, MQTT_PORT, 60)
    mq.loop_forever()

# ── REST API ───────────────────────────────────────────────────
@app.route("/api/latest", methods=["GET"])
def get_latest():
    """Return latest reading per sensor per device."""
    device = request.args.get("device", "factory/zone1")
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT sensor, value, unit, MAX(timestamp) as ts
        FROM readings WHERE device=?
        GROUP BY sensor
    """, (device,)).fetchall()
    con.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/history", methods=["GET"])
def get_history():
    """Return last N readings for a specific sensor."""
    device = request.args.get("device", "factory/zone1")
    sensor = request.args.get("sensor", "temperature")
    limit  = int(request.args.get("limit", 100))
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT value, unit, timestamp FROM readings
        WHERE device=? AND sensor=?
        ORDER BY id DESC LIMIT ?
    """, (device, sensor, limit)).fetchall()
    con.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/alerts", methods=["GET"])
def get_alerts():
    """Return recent alerts."""
    limit = int(request.args.get("limit", 50))
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    con.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/stats", methods=["GET"])
def get_stats():
    """Return min/max/avg per sensor over last 24h."""
    device = request.args.get("device", "factory/zone1")
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT sensor,
               ROUND(MIN(value),2) as min_val,
               ROUND(MAX(value),2) as max_val,
               ROUND(AVG(value),2) as avg_val,
               unit
        FROM readings
        WHERE device=?
          AND timestamp >= datetime('now','-24 hours')
        GROUP BY sensor
    """, (device,)).fetchall()
    con.close()
    return jsonify([dict(r) for r in rows])

# ── Entry Point ────────────────────────────────────────────────
if __name__ == "__main__":
    init_db()
    # Run MQTT in background thread
    t = threading.Thread(target=start_mqtt, daemon=True)
    t.start()
    # Run Flask API
    app.run(host="0.0.0.0", port=5000, debug=False)
'''

# ─────────────────────────────────────────────────────────────
# FILE 3: NODE-RED FLOW  →  nodered_flow.json
# Import this in Node-RED → Menu → Import → Clipboard
# ─────────────────────────────────────────────────────────────
NODERED_FLOW = '''
[
  {
    "id": "mqtt_in_temp",
    "type": "mqtt in",
    "name": "Temperature In",
    "topic": "factory/zone1/temperature",
    "broker": "mqtt_broker_01",
    "x": 100, "y": 100,
    "wires": [["parse_json_temp"]]
  },
  {
    "id": "parse_json_temp",
    "type": "json",
    "name": "Parse JSON",
    "x": 300, "y": 100,
    "wires": [["gauge_temp", "chart_temp", "func_threshold_temp"]]
  },
  {
    "id": "gauge_temp",
    "type": "ui_gauge",
    "name": "Temperature Gauge",
    "group": "dashboard_group1",
    "label": "Temperature",
    "units": "°C",
    "min": 0, "max": 100,
    "x": 520, "y": 60,
    "wires": []
  },
  {
    "id": "chart_temp",
    "type": "ui_chart",
    "name": "Temperature Chart",
    "group": "dashboard_group1",
    "label": "Temperature Over Time",
    "chartType": "line",
    "x": 520, "y": 120,
    "wires": []
  },
  {
    "id": "func_threshold_temp",
    "type": "function",
    "name": "Check Threshold",
    "func": "var val = msg.payload.v;\\nif (val > 75) {\\n  msg.payload = {alert: true, type: 'TEMPERATURE', value: val, limit: 75};\\n  return msg;\\n}\\nreturn null;",
    "x": 520, "y": 180,
    "wires": [["notify_alert"]]
  },
  {
    "id": "notify_alert",
    "type": "ui_notification",
    "name": "Alert Notification",
    "position": "top right",
    "bgcolor": "#e74c3c",
    "x": 720, "y": 180,
    "wires": []
  },
  {
    "id": "mqtt_in_humid",
    "type": "mqtt in",
    "name": "Humidity In",
    "topic": "factory/zone1/humidity",
    "broker": "mqtt_broker_01",
    "x": 100, "y": 220,
    "wires": [["parse_json_humid"]]
  },
  {
    "id": "parse_json_humid",
    "type": "json",
    "name": "Parse JSON",
    "x": 300, "y": 220,
    "wires": [["gauge_humid", "chart_humid"]]
  },
  {
    "id": "gauge_humid",
    "type": "ui_gauge",
    "name": "Humidity Gauge",
    "group": "dashboard_group1",
    "label": "Humidity",
    "units": "%",
    "min": 0, "max": 100,
    "x": 520, "y": 200,
    "wires": []
  },
  {
    "id": "chart_humid",
    "type": "ui_chart",
    "name": "Humidity Chart",
    "group": "dashboard_group1",
    "label": "Humidity Over Time",
    "chartType": "line",
    "x": 520, "y": 250,
    "wires": []
  },
  {
    "id": "mqtt_in_vibration",
    "type": "mqtt in",
    "name": "Vibration In",
    "topic": "factory/zone1/vibration",
    "broker": "mqtt_broker_01",
    "x": 100, "y": 340,
    "wires": [["parse_json_vib"]]
  },
  {
    "id": "parse_json_vib",
    "type": "json",
    "name": "Parse JSON",
    "x": 300, "y": 340,
    "wires": [["chart_vib", "func_threshold_vib"]]
  },
  {
    "id": "chart_vib",
    "type": "ui_chart",
    "name": "Vibration Chart",
    "group": "dashboard_group2",
    "label": "Vibration (g)",
    "chartType": "line",
    "x": 520, "y": 320,
    "wires": []
  },
  {
    "id": "func_threshold_vib",
    "type": "function",
    "name": "Vibration Threshold",
    "func": "var val = msg.payload.v;\\nif (val > 2.5) {\\n  msg.payload = {alert: 'VIBRATION CRITICAL', value: val};\\n  return msg;\\n}\\nreturn null;",
    "x": 520, "y": 370,
    "wires": [["notify_alert"]]
  },
  {
    "id": "http_get_history",
    "type": "http in",
    "name": "GET /dashboard/history",
    "url": "/dashboard/history",
    "method": "get",
    "x": 100, "y": 480,
    "wires": [["func_call_api"]]
  },
  {
    "id": "func_call_api",
    "type": "function",
    "name": "Build API Request",
    "func": "msg.url = 'http://cloud-backend:5000/api/history?sensor=' + (msg.req.query.sensor || 'temperature');\\nreturn msg;",
    "x": 340, "y": 480,
    "wires": [["http_request_api"]]
  },
  {
    "id": "http_request_api",
    "type": "http request",
    "name": "Cloud API",
    "method": "GET",
    "x": 540, "y": 480,
    "wires": [["http_response"]]
  },
  {
    "id": "http_response",
    "type": "http response",
    "name": "Response",
    "x": 720, "y": 480,
    "wires": []
  },
  {
    "id": "mqtt_broker_01",
    "type": "mqtt-broker",
    "name": "Cloud MQTT Broker",
    "broker": "mqtt.your-cloud-broker.com",
    "port": 1883,
    "credentials": {"user": "iot_user", "password": "iot_password"}
  },
  {
    "id": "dashboard_group1",
    "type": "ui_group",
    "name": "Zone 1 - Environment",
    "tab": "dashboard_tab1",
    "width": 6
  },
  {
    "id": "dashboard_group2",
    "type": "ui_group",
    "name": "Zone 1 - Mechanical",
    "tab": "dashboard_tab1",
    "width": 6
  },
  {
    "id": "dashboard_tab1",
    "type": "ui_tab",
    "name": "Factory Monitor",
    "icon": "fa-industry"
  }
]
'''

# ─────────────────────────────────────────────────────────────
# FILE 4: DASHBOARD  →  dashboard.html
# Can be served by Node-RED ui or your cloud server
# ─────────────────────────────────────────────────────────────
DASHBOARD_HTML = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Smart Factory Monitoring & Energy Optimization Platform</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/mqtt/5.0.5/mqtt.min.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', sans-serif; background: #0d1117; color: #e6edf3; }
  header { background: #161b22; padding: 16px 32px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #30363d; }
  header h1 { font-size: 1.4rem; color: #58a6ff; }
  .status { font-size: 0.85rem; color: #3fb950; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; padding: 24px; }
  .card { background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 20px; }
  .card h3 { font-size: 0.85rem; color: #8b949e; margin-bottom: 8px; text-transform: uppercase; letter-spacing: .5px; }
  .card .value { font-size: 2.4rem; font-weight: 700; color: #58a6ff; }
  .card .unit { font-size: 1rem; color: #8b949e; }
  .card .bar { height: 6px; background: #21262d; border-radius: 3px; margin-top: 10px; }
  .card .bar-fill { height: 100%; border-radius: 3px; transition: width .5s; }
  .alert-panel { margin: 0 24px 24px; background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 20px; }
  .alert-panel h2 { color: #f85149; margin-bottom: 12px; }
  .alert-item { background: #21262d; border-left: 4px solid #f85149; padding: 10px 14px; border-radius: 6px; margin-bottom: 8px; font-size: 0.9rem; }
  .charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; padding: 0 24px 24px; }
  .chart-card { background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 20px; }
  .chart-card h3 { font-size: 0.9rem; color: #8b949e; margin-bottom: 12px; }
  canvas { max-height: 200px; }
</style>
</head>
<body>
<header>
  <h1>🏭 Smart Factory Monitor — Factory Zone 1</h1>
  <span class="status" id="conn-status">● Connecting…</span>
</header>

<div class="grid">
  <div class="card">
    <h3>🌡 Temperature</h3>
    <span class="value" id="val-temp">--</span><span class="unit"> °C</span>
    <div class="bar"><div class="bar-fill" id="bar-temp" style="width:0%;background:#58a6ff;"></div></div>
  </div>
  <div class="card">
    <h3>💧 Humidity</h3>
    <span class="value" id="val-humid">--</span><span class="unit"> %</span>
    <div class="bar"><div class="bar-fill" id="bar-humid" style="width:0%;background:#3fb950;"></div></div>
  </div>
  <div class="card">
    <h3>🌀 Pressure</h3>
    <span class="value" id="val-pressure">--</span><span class="unit"> hPa</span>
    <div class="bar"><div class="bar-fill" id="bar-pressure" style="width:0%;background:#d2a8ff;"></div></div>
  </div>
  <div class="card">
    <h3>📳 Vibration</h3>
    <span class="value" id="val-vibration">--</span><span class="unit"> g</span>
    <div class="bar"><div class="bar-fill" id="bar-vibration" style="width:0%;background:#f0883e;"></div></div>
  </div>
  <div class="card">
    <h3>⚡ Current</h3>
    <span class="value" id="val-current">--</span><span class="unit"> A</span>
    <div class="bar"><div class="bar-fill" id="bar-current" style="width:0%;background:#ffa657;"></div></div>
  </div>
</div>

<div class="alert-panel">
  <h2>⚠ Active Alerts</h2>
  <div id="alerts-list"><p style="color:#8b949e">No active alerts.</p></div>
</div>

<div class="charts-grid">
  <div class="chart-card"><h3>Temperature History</h3><canvas id="chart-temp"></canvas></div>
  <div class="chart-card"><h3>Vibration History</h3><canvas id="chart-vib"></canvas></div>
</div>

<script>
const BROKER_URL = "wss://mqtt.your-cloud-broker.com:9001";
const TOPICS = {
  "factory/zone1/temperature": "temp",
  "factory/zone1/humidity":    "humid",
  "factory/zone1/pressure":    "pressure",
  "factory/zone1/vibration":   "vibration",
  "factory/zone1/current":     "current",
  "factory/zone1/alert":       "alert"
};
const MAX_POINTS = 30;
const tempData = [], vibData = [], labels = [];

function makeChart(id, label, color) {
  return new Chart(document.getElementById(id), {
    type: "line",
    data: { labels, datasets: [{ label, borderColor: color, data: [], tension: 0.4, fill: false, pointRadius: 2 }] },
    options: { animation: false, scales: { y: { ticks: { color:"#8b949e" }, grid: { color:"#21262d" } }, x: { ticks: { color:"#8b949e" }, grid: { color:"#21262d" } } }, plugins: { legend: { labels: { color:"#e6edf3" } } } }
  });
}
const chartTemp = makeChart("chart-temp", "°C", "#58a6ff");
const chartVib  = makeChart("chart-vib",  "g",  "#f0883e");

function pushChart(chart, dataArr, value) {
  const t = new Date().toLocaleTimeString();
  if (labels.length > MAX_POINTS) labels.shift();
  if (dataArr.length > MAX_POINTS) dataArr.shift();
  labels.push(t);
  dataArr.push(value);
  chart.update();
}

const client = mqtt.connect(BROKER_URL, { username: "iot_user", password: "iot_password" });
client.on("connect", () => {
  document.getElementById("conn-status").textContent = "● Connected";
  Object.keys(TOPICS).forEach(t => client.subscribe(t));
});
client.on("error", e => { document.getElementById("conn-status").textContent = "● Error: " + e; });

client.on("message", (topic, message) => {
  try {
    const data = JSON.parse(message.toString());
    const key  = TOPICS[topic];
    if (key === "alert") {
      const list = document.getElementById("alerts-list");
      list.innerHTML = "";
      (data.alerts || []).forEach(a => {
        list.innerHTML += `<div class="alert-item">⚠ <b>${a.type}</b>: ${a.value} (limit: ${a.limit}) on ${data.device}</div>`;
      });
    } else if (key) {
      const el  = document.getElementById("val-" + key);
      const bar = document.getElementById("bar-" + key);
      if (el)  el.textContent  = parseFloat(data.v).toFixed(1);
      if (bar) bar.style.width = Math.min(data.v, 100) + "%";
      if (key === "temp")      pushChart(chartTemp, tempData, data.v);
      if (key === "vibration") pushChart(chartVib,  vibData,  data.v);
    }
  } catch(e) { console.warn("Parse error:", e); }
});
</script>
</body>
</html>
'''

# ─────────────────────────────────────────────────────────────
# FILE 5: MOSQUITTO CONFIG  →  mosquitto.conf
# ─────────────────────────────────────────────────────────────
MOSQUITTO_CONF = '''
# ── Mosquitto MQTT Broker Configuration ──────────────────────
listener 1883
protocol mqtt

# WebSocket listener for browser clients
listener 9001
protocol websockets

# Authentication
allow_anonymous false
password_file /etc/mosquitto/passwd

# TLS (recommended for production)
# cafile   /etc/ssl/certs/ca-certificates.crt
# certfile /etc/ssl/certs/broker.crt
# keyfile  /etc/ssl/private/broker.key

# Persistence
persistence true
persistence_location /var/lib/mosquitto/

# Logging
log_dest file /var/log/mosquitto/mosquitto.log
log_type error
log_type warning
log_type notice
log_type information

# Retain messages
retain_available true

# QoS 1 queue depth
max_queued_messages 1000
'''

# ─────────────────────────────────────────────────────────────
# FILE 6: DOCKER COMPOSE  →  docker-compose.yml
# Spin up everything with: docker-compose up -d
# ─────────────────────────────────────────────────────────────
DOCKER_COMPOSE = '''
version: "3.8"

services:
  mosquitto:
    image: eclipse-mosquitto:2
    container_name: mqtt_broker
    ports:
      - "1883:1883"
      - "9001:9001"
    volumes:
      - ./mosquitto.conf:/mosquitto/config/mosquitto.conf
      - mosquitto_data:/var/lib/mosquitto
      - mosquitto_log:/var/log/mosquitto
    restart: unless-stopped

  cloud_backend:
    build: .
    container_name: iot_backend
    command: python cloud_backend.py
    ports:
      - "5000:5000"
    environment:
      - MQTT_BROKER=mosquitto
      - MQTT_PORT=1883
    depends_on:
      - mosquitto
    volumes:
      - ./iot_data.db:/app/iot_data.db
    restart: unless-stopped

  nodered:
    image: nodered/node-red:latest
    container_name: node_red
    ports:
      - "1880:1880"
    volumes:
      - nodered_data:/data
    environment:
      - TZ=Africa/Tunis
    depends_on:
      - mosquitto
    restart: unless-stopped

volumes:
  mosquitto_data:
  mosquitto_log:
  nodered_data:
'''

# ─────────────────────────────────────────────────────────────
# FILE 7: REQUIREMENTS  →  requirements.txt
# ─────────────────────────────────────────────────────────────
REQUIREMENTS = '''flask>=3.0
paho-mqtt>=2.0
'''

# ─────────────────────────────────────────────────────────────
# Write all sub-files
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    files = {
        "esp32_main.py":       ESP32_MAIN_PY,
        "cloud_backend.py":    CLOUD_BACKEND_PY,
        "nodered_flow.json":   NODERED_FLOW,
        "dashboard.html":      DASHBOARD_HTML,
        "mosquitto.conf":      MOSQUITTO_CONF,
        "docker-compose.yml":  DOCKER_COMPOSE,
        "requirements.txt":    REQUIREMENTS,
    }
    import os
    out_dir = "/mnt/user-data/outputs/iot_project"
    os.makedirs(out_dir, exist_ok=True)
    for name, content in files.items():
        path = os.path.join(out_dir, name)
        with open(path, "w") as f:
            f.write(content.strip())
        print(f"✅ Written: {path}")
    print("\\nAll project files written successfully!")
