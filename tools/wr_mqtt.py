#!/usr/bin/env python3
"""
WattRouter ECO -> MQTT bridge for Home Assistant.

Targets a polling period of INTERVAL seconds (default 1.0; override with
WR_INTERVAL) and publishes the register readings via MQTT autodiscovery,
so the device + sensors appear automatically in HA.

Confirmed registers (all little-endian):
  L1            1A90:0x19  s16  kW = raw/100  -> published in W (raw*10)
  L2            1A40:0x91  s16  kW = raw/100
  L3            1A40:0xB9  s16  kW = raw/100
  SSR1 load     0E10:0xA5  s16  kW = raw/100
  SSR1 energy   0E10:0xBD  u16  kWh = raw/100  (daily, resets at midnight)
  SSR1 state    0E70:0xBA  byte 0/1

Dependencies:
  pip3 install pyserial paho-mqtt

Configure via environment variables or edit the CONFIG block below.
"""
import os
import sys
import time
import json
import struct
import serial
import paho.mqtt.client as mqtt

# ----------------------- CONFIG -----------------------
PORT      = os.environ.get("WR_PORT", "/dev/ttyUSB0")
BAUD      = int(os.environ.get("WR_BAUD", "38400"))
INTERVAL  = float(os.environ.get("WR_INTERVAL", "1.0"))

MQTT_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")   # <-- set to your broker
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER", "")            # empty = anonymous
MQTT_PASS = os.environ.get("MQTT_PASS", "")

DISC_PREFIX = os.environ.get("MQTT_DISCOVERY_PREFIX", "homeassistant")
BASE   = "wattrouter"
DEV_ID = "wattrouter_eco"
# ------------------------------------------------------

LOGIN_FRAME = bytes.fromhex("f3 0c 00 73 6c 63 30 31 00 77 72 65 30 31 00 ae 5d")


def crc16(data):
    crc = 0x8000
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def make_frame(reg, length=0xC4):
    payload = bytes([0xF1, length, 0x00, reg & 0xFF, (reg >> 8) & 0xFF, 0x00, 0x10])
    c = crc16(payload)
    return payload + bytes([c & 0xFF, (c >> 8) & 0xFF])


def read_exact(ser, n, deadline=2.0):
    buf = bytearray()
    end = time.time() + deadline
    while len(buf) < n and time.time() < end:
        ch = ser.read(n - len(buf))
        if ch:
            buf += ch
        else:
            time.sleep(0.01)
    return bytes(buf)


def s16le(d, off):
    return struct.unpack_from("<h", d, off)[0]


def u16le(d, off):
    return struct.unpack_from("<H", d, off)[0]


# discovery definitions
SENSORS = {
    "l1":          dict(name="Power L1", unit="W", dev="power", scale=10, signed=True),
    "l2":          dict(name="Power L2", unit="W", dev="power", scale=10, signed=True),
    "l3":          dict(name="Power L3", unit="W", dev="power", scale=10, signed=True),
    "ssr1_load":   dict(name="SSR1 Load Power", unit="W", dev="power", scale=10, signed=True),
    "ssr1_energy": dict(name="SSR1 Supplied Energy", unit="kWh", dev="energy",
                        scale=0.01, signed=False, state_class="total_increasing"),
}


def publish_discovery(cli):
    device = {"identifiers": [DEV_ID], "name": "WattRouter ECO",
              "manufacturer": "SOLAR controls", "model": "WattRouter ECO"}
    for key, s in SENSORS.items():
        cfg = {
            "name": s["name"],
            "unique_id": f"{DEV_ID}_{key}",
            "state_topic": f"{BASE}/{key}",
            "unit_of_measurement": s["unit"],
            "device_class": s["dev"],
            "state_class": s.get("state_class", "measurement"),
            "availability_topic": f"{BASE}/status",
            "device": device,
        }
        cli.publish(f"{DISC_PREFIX}/sensor/{DEV_ID}/{key}/config",
                    json.dumps(cfg), retain=True)
    bcfg = {
        "name": "SSR1 State",
        "unique_id": f"{DEV_ID}_ssr1_state",
        "state_topic": f"{BASE}/ssr1_state",
        "payload_on": "1", "payload_off": "0",
        "device_class": "power",
        "availability_topic": f"{BASE}/status",
        "device": device,
    }
    cli.publish(f"{DISC_PREFIX}/binary_sensor/{DEV_ID}/ssr1_state/config",
                json.dumps(bcfg), retain=True)
    # Do not advertise a valid reading until the first successful poll.
    cli.publish(f"{BASE}/status", "offline", retain=True)


def read_all(ser):
    out = {}
    # block 1A40: L2@0x91, L3@0xB9
    ser.reset_input_buffer(); ser.write(make_frame(0x1A40))
    d = read_exact(ser, 199)
    if len(d) < 0xBB:
        return None
    out["l2"] = s16le(d, 0x91)
    out["l3"] = s16le(d, 0xB9)
    # block 1A90: L1@0x19
    ser.reset_input_buffer(); ser.write(make_frame(0x1A90))
    d = read_exact(ser, 199)
    if len(d) < 0x1B:
        return None
    out["l1"] = s16le(d, 0x19)
    # block 0E10: load@0xA5, energy@0xBD
    ser.reset_input_buffer(); ser.write(make_frame(0x0E10))
    d = read_exact(ser, 199)
    if len(d) < 0xBF:
        return None
    out["ssr1_load"] = s16le(d, 0xA5)
    out["ssr1_energy"] = u16le(d, 0xBD)
    # block 0E70: state@0xBA
    ser.reset_input_buffer(); ser.write(make_frame(0x0E70))
    d = read_exact(ser, 199)
    if len(d) < 0xBB:
        return None
    out["ssr1_state"] = d[0xBA]
    return out


def open_serial():
    ser = serial.Serial(PORT, BAUD, bytesize=8, parity="N", stopbits=1, timeout=0.3)
    ser.reset_input_buffer()
    ser.write(LOGIN_FRAME)
    read_exact(ser, 32, 1.5)
    return ser


def main():
    cli = mqtt.Client()
    if MQTT_USER:
        cli.username_pw_set(MQTT_USER, MQTT_PASS)
    cli.will_set(f"{BASE}/status", "offline", retain=True)
    cli.connect(MQTT_HOST, MQTT_PORT, 60)
    cli.loop_start()
    publish_discovery(cli)
    print("MQTT discovery published, starting reads...")

    ser = open_serial()
    fails = 0
    while True:
        t0 = time.time()
        try:
            raw = read_all(ser)
            if raw is None:
                raise IOError("short response")
            fails = 0
            for key, s in SENSORS.items():
                v = raw[key]
                val = v * s["scale"] if s["signed"] else round(v * s["scale"], 2)
                cli.publish(f"{BASE}/{key}", val)
            cli.publish(f"{BASE}/ssr1_state", int(raw["ssr1_state"]))
            cli.publish(f"{BASE}/status", "online", retain=True)
        except Exception as e:
            # MQTT can remain connected during a serial outage. Publish offline
            # so HA can distinguish an outage from an unchanged power reading.
            cli.publish(f"{BASE}/status", "offline", retain=True)
            fails += 1
            print(f"read error: {e} (fails={fails})", file=sys.stderr)
            if fails >= 3:
                try:
                    ser.close()
                except Exception:
                    pass
                time.sleep(2)
                try:
                    ser = open_serial()
                    fails = 0
                    print("serial reconnected", file=sys.stderr)
                except Exception as e2:
                    print(f"reconnect failed: {e2}", file=sys.stderr)
        time.sleep(max(0.1, INTERVAL - (time.time() - t0)))


if __name__ == "__main__":
    main()
