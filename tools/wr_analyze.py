#!/usr/bin/env python3
"""
WattRouter ECO snapshot analyzer.

Works on snapshots produced by snapshot.py
(SNAPSHOT_ROOT/<timestamp>/responses/<REG>.bin).

Commands:
  diff <BASE> <CHANGED> <delta_kW> [tol_kW]
        Find s16 fields that changed between two snapshots by ~delta_kW.
        Tries W (x1000) and 10W (x100) scales. Use for phase powers / SSR load.

  find <SNAP> <value> [tol]
        List s16 fields ~= value in one snapshot (value in 10W units).

  track <REG> <OFFSET_hex> <LE|BE>
        Show an s16 field across all snapshots (with reference.csv columns).

  trackbyte <REG> <OFFSET_hex>
        Show a single byte across all snapshots (for state flags).

  only_in <SNAP> [min_abs] [zero_tol]
        Fields large in <SNAP> and ~0 in all others (for SSR load isolation).

  list
        List discovered snapshots.

Optional reference.csv at SNAPSHOT_ROOT/reference.csv with columns:
  snapshot,flow,energy_kwh,l1,l2,l3,psum,ssr,note

Config:
  WR_SNAPSHOT_ROOT   snapshot dir (default ./snapshots)
"""
import os
import sys
import re
import csv
import glob
import struct

SNAP_ROOT = os.environ.get("WR_SNAPSHOT_ROOT", "./snapshots")
REF = os.path.join(SNAP_ROOT, "reference.csv")


def discover():
    out = {}
    for p in sorted(glob.glob(os.path.join(SNAP_ROOT, "*"))):
        name = os.path.basename(p)
        rdir = os.path.join(p, "responses")
        if re.fullmatch(r"\d{8}_\d{6}", name) and os.path.isdir(rdir):
            out[name] = rdir
    return out


def load_ref():
    ref = {}
    if os.path.exists(REF):
        for row in csv.DictReader(open(REF)):
            k = (row.get("snapshot") or "").strip()
            if k:
                ref[k] = row
    return ref


def reg_of(d):
    return {os.path.basename(x)[:-4]: open(x, "rb").read()
            for x in glob.glob(os.path.join(d, "*.bin"))}


def s16_fields(regs):
    out = {}
    for reg, data in regs.items():
        for off in range(0, len(data) - 1):
            out[(reg, off, "LE")] = struct.unpack_from("<h", data, off)[0]
            out[(reg, off, "BE")] = struct.unpack_from(">h", data, off)[0]
    return out


def cmd_diff(snaps):
    base, chg = sys.argv[2], sys.argv[3]
    delta_kw = float(sys.argv[4])
    tol_kw = float(sys.argv[5]) if len(sys.argv) > 5 else 0.05
    rb = s16_fields(reg_of(snaps[base]))
    rc = s16_fields(reg_of(snaps[chg]))
    for scname, mul in (("W(x1000)", 1000), ("10W(x100)", 100)):
        target = delta_kw * mul
        tol = max(3, tol_kw * mul)
        hits = []
        for key, vb in rb.items():
            vc = rc.get(key)
            if vc is None:
                continue
            d = vc - vb
            if abs(d - target) <= tol:
                reg, off, e = key
                hits.append((abs(d - target), reg, off, e, vb, vc, d))
        hits.sort()
        print(f"\n=== delta {delta_kw} kW @ {scname}: target={target:+.0f} "
              f"tol={tol:.0f} ({len(hits)} fields) ===")
        for err, reg, off, e, vb, vc, d in hits[:40]:
            print(f"  {reg} off=0x{off:02X} {e} s16  {vb:+6d} -> {vc:+6d}  delta={d:+6d}")


def cmd_find(snaps):
    name = sys.argv[2]
    target = float(sys.argv[3])
    tol = float(sys.argv[4]) if len(sys.argv) > 4 else 3
    fields = s16_fields(reg_of(snaps[name]))
    hits = sorted(((abs(v - target), r, o, e, v)
                   for (r, o, e), v in fields.items() if abs(v - target) <= tol))
    print(f"fields ~ {target} (tol {tol}) in {name}: {len(hits)}")
    for err, reg, off, e, v in hits[:80]:
        print(f"  {reg} off=0x{off:02X} {e} s16 = {v}")


def cmd_only_in(snaps):
    target = sys.argv[2]
    min_abs = float(sys.argv[3]) if len(sys.argv) > 3 else 100
    zero_tol = float(sys.argv[4]) if len(sys.argv) > 4 else 5
    others = [n for n in snaps if n != target]
    ft = s16_fields(reg_of(snaps[target]))
    fo = {n: s16_fields(reg_of(snaps[n])) for n in others}
    hits = []
    for key, vt in ft.items():
        if abs(vt) < min_abs:
            continue
        if all(fo[n].get(key) is not None and abs(fo[n][key]) <= zero_tol for n in others):
            reg, off, e = key
            hits.append((reg, off, e, vt))
    hits.sort(key=lambda x: -abs(x[3]))
    print(f"fields large in {target} (|v|>={min_abs}) and ~0 in all others: {len(hits)}\n")
    for reg, off, e, v in hits[:60]:
        print(f"  {reg} off=0x{off:02X} {e} s16 = {v}  (/100={v/100:.2f})")


def cmd_track(snaps):
    reg, off, e = sys.argv[2], int(sys.argv[3], 16), sys.argv[4]
    sf = "<h" if e == "LE" else ">h"
    ref = load_ref()
    print(f"field {reg} off=0x{off:02X} {e} s16 across snapshots:\n")
    print(f"{'snapshot':18s} {'raw':>6s} {'/100':>7s}  L1/L2/L3/sum  ssr  note")
    for name in sorted(snaps):
        data = reg_of(snaps[name]).get(reg)
        if not data or off + 2 > len(data):
            continue
        v = struct.unpack_from(sf, data, off)[0]
        r = ref.get(name, {})
        ph = f"{r.get('l1','')}/{r.get('l2','')}/{r.get('l3','')}/{r.get('psum','')}"
        print(f"{name:18s} {v:6d} {v/100:7.2f}  {ph:20s} {r.get('ssr',''):>5s}  {r.get('note','')}")


def cmd_trackbyte(snaps):
    reg, off = sys.argv[2], int(sys.argv[3], 16)
    ref = load_ref()
    print(f"byte {reg} off=0x{off:02X} across snapshots:\n")
    print(f"{'snapshot':18s} {'byte':>4s}  ssr   note")
    for name in sorted(snaps):
        data = reg_of(snaps[name]).get(reg)
        if not data or off >= len(data):
            continue
        r = ref.get(name, {})
        print(f"{name:18s}  {data[off]:02X}   {r.get('ssr',''):>5s}  {r.get('note','')}")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    snaps = discover()
    fns = {"diff": cmd_diff, "find": cmd_find, "only_in": cmd_only_in,
           "track": cmd_track, "trackbyte": cmd_trackbyte}
    if cmd == "list":
        for n in sorted(snaps):
            print(n)
    elif cmd in fns:
        if len(snaps) < 1:
            print("no snapshots found in", SNAP_ROOT)
            sys.exit(1)
        fns[cmd](snaps)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
