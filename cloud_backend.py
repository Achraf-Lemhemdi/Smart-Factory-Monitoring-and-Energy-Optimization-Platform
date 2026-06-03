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
                f"Sensor {alert['type']} exceeded limit!
"
                f"Value: {alert['value']}
Limit: {alert['limit']}
"
                f"Device: {device}
Time: {datetime.now()}"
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