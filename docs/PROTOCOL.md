# WattRouter ECO — Serial Protocol

Reverse-engineered from a WattRouter ECO (WATTconfig ECO 3.1.9.13). Unofficial, may differ by model/firmware. Use at your own risk.

## Physical layer

- Serial over USB (e.g. `/dev/ttyUSB0`)
- **38400 baud, 8 data bits, no parity, 1 stop bit (8N1)**

## Session

The session opens with a **login frame**. After that you poll registers with request frames.

**Login frame (hex):**
```
f3 0c 00 73 6c 63 30 31 00 77 72 65 30 31 00 ae 5d
```
On the test unit the login response is a single byte `0xb3`. That looks odd but is fine — register reads work regardless.

## Checksum

**CRC-CCITT**, init `0x8000`, polynomial `0x1021`, MSB-first:

```python
def crc16(data):
    crc = 0x8000
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc
```

> Note: the Modbus CRC (init `0xFFFF`, poly `0xA001`) does **not** work here. That's a dead end.

## Request frame

To read register `REG` (16-bit):

```
F1, len, 00, REG_lo, REG_hi, 00, 10  +  CRC (2 bytes, little-endian)
```

- `len = 0xC4` for normal data registers
- `len = 0x74` for the firmware register `0x0920`

```python
def make_frame(reg, length=0xC4):
    if reg == 0x0920:
        length = 0x74
    payload = bytes([0xF1, length, 0x00, reg & 0xFF, (reg >> 8) & 0xFF, 0x00, 0x10])
    c = crc16(payload)
    return payload + bytes([c & 0xFF, (c >> 8) & 0xFF])
```

## Response

- Length is **199 bytes** for normal registers, **119 bytes** for `0x0920`.
- **Read exactly that many bytes.** If you read more (e.g. `read(512)`), you wait the full serial timeout on every register — a full 0x0000–0x2000 scan went from seconds to ~17 minutes because of this.
- The first byte of the raw response is a header (`0xb1`). The register offsets in `REGISTER_MAP.md` are **raw offsets into the full 199-byte response** (header included), because that's how they were measured.
- The **last ~3 bytes** of each response change on every read (looks like a per-read CRC/checksum). Ignore them when comparing snapshots.

## Reading exactly N bytes

```python
import time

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
```

## Register address space

Registers are polled on a 16-byte grid from `0x0000` to `0x2000` (step `0x10`). Every address returns a 199-byte response; reads overlap, so one physical field appears at several (register, offset) pairs. The confirmed map picks one canonical location per field.
