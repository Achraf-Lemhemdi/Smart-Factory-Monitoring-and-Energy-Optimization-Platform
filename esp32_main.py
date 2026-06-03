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