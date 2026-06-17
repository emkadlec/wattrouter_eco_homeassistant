#!/usr/bin/env python3
"""
WattRouter ECO register snapshotter.

Reads all registers (0x0000..0x2000 step 0x10) and saves the raw responses
to SNAPSHOT_ROOT/<timestamp>/responses/<REG>.bin plus a metadata.json.

Use it to capture device state at a known moment (e.g. note the display values
in a reference.csv) and later diff/analyze snapshots with wr_analyze.py.

Config via environment variables or edit the defaults below:
  WR_PORT          serial port (default /dev/ttyUSB0)
  WR_BAUD          baud rate   (default 38400)
  WR_SNAPSHOT_ROOT output dir  (default ./snapshots)
"""
import os
import json
import time
import struct
import hashlib
import serial
from pathlib import Path
from datetime import datetime

PORT = os.environ.get("WR_PORT", "/dev/ttyUSB0")
BAUD = int(os.environ.get("WR_BAUD", "38400"))
SNAPSHOT_ROOT = Path(os.environ.get("WR_SNAPSHOT_ROOT", "./snapshots"))

RESP_LEN = 199
RESP_LEN_0920 = 119
REG_START = 0x0000
REG_END = 0x2000
REG_STEP = 0x10

LOGIN_FRAME = bytes.fromhex("f3 0c 00 73 6c 63 30 31 00 77 72 65 30 31 00 ae 5d")


def crc16(data):
    crc = 0x8000
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def make_frame(reg, length=0xC4):
    if reg == 0x0920:
        length = 0x74
    payload = bytes([0xF1, length, 0x00, reg & 0xFF, (reg >> 8) & 0xFF, 0x00, 0x10])
    c = crc16(payload)
    return payload + bytes([c & 0xFF, (c >> 8) & 0xFF])


def expected_len(reg):
    return RESP_LEN_0920 if reg == 0x0920 else RESP_LEN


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


def main():
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_dir = SNAPSHOT_ROOT / ts
    resp_dir = snap_dir / "responses"
    resp_dir.mkdir(parents=True, exist_ok=True)

    meta = {"timestamp": ts, "registers": []}
    ser = serial.Serial(PORT, BAUD, bytesize=8, parity="N", stopbits=1, timeout=0.3)

    ser.reset_input_buffer()
    ser.write(LOGIN_FRAME)
    time.sleep(0.3)
    login = read_exact(ser, 32, 1.5)
    print("LOGIN:", login.hex(" "), f"({len(login)} B)")

    ok = short = 0
    t0 = time.time()
    for reg in range(REG_START, REG_END, REG_STEP):
        want = expected_len(reg)
        ser.reset_input_buffer()
        ser.write(make_frame(reg))
        resp = read_exact(ser, want)
        (resp_dir / f"{reg:04X}.bin").write_bytes(resp)
        meta["registers"].append({
            "register": f"{reg:04X}",
            "length": len(resp),
            "expected": want,
            "nonzero": sum(1 for b in resp if b != 0),
            "sha1": hashlib.sha1(resp).hexdigest(),
        })
        ok += 1 if len(resp) == want else 0
        short += 0 if len(resp) == want else 1
    ser.close()

    (snap_dir / "metadata.json").write_text(json.dumps(meta, indent=2))
    print(f"done in {time.time()-t0:.1f}s  ok={ok}  mismatch={short}  -> {snap_dir}")
    if short:
        for m in meta["registers"]:
            if m["length"] != m["expected"]:
                print(f"  {m['register']} len={m['length']} expected={m['expected']}")


if __name__ == "__main__":
    main()
