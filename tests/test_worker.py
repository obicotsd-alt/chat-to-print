"""Runs in the worker: which pieces count as floating, and what each printer's profile says."""
import os, subprocess, sys

sys.path.insert(0, "/srv"); sys.argv = ["build.py", "/tmp", "--script-only"]
open("/tmp/model.py", "w").write("pass\n")
import trimesh
import build
from trimesh.creation import box

at = lambda m, *p: m.apply_translation(p) and m or m
B = lambda size, *p: at(box(size), *p)
hollow = B([20, 20, 20], 0, 0, 10); inner = B([10, 10, 10], 0, 0, 10); inner.invert()
for what, parts, want in [
        ("one piece", [B([10, 10, 10], 0, 0, 5)], []),
        ("two on the bed", [B([10, 10, 10], 0, 0, 5), B([10, 10, 2], 30, 0, 1)], []),
        ("a lid in the air", [B([40, 30, 30], 0, 0, 15), B([40, 30, 2], 0, 0, 41)], [40]),
        ("beside it in the air", [B([10, 10, 30], 0, 0, 15), B([10, 10, 2], 30, 0, 21)], [20]),
        ("resting on another", [B([40, 30, 30], 0, 0, 15), B([40, 30, 2], 0, 0, 31.3)], []),
        ("a handle pushed into a wall", [B([40, 30, 30], 0, 0, 15), B([20, 5, 5], 25, 0, 15)], []),
        ("a tower of three", [B([9, 9, 9], 0, 0, 4.5), B([9, 9, 9], 0, 0, 13.7), B([9, 9, 9], 0, 0, 22.9)], []),
        ("a hollow inside", [hollow, inner], []),
        ("two in the air, touching each other", [B([9, 9, 9], 0, 0, 4.5), B([9, 9, 9], 0, 0, 24.5), B([9, 9, 9], 0, 0, 33.6)], [20, 29.1])]:
    got = build.floating(trimesh.util.concatenate(parts)); assert got == want, (what, got, want)
assert build.fits([250, 200, 100]) and not build.fits([257, 10, 10])
build.SPACE = [350, 320, 325]; assert build.fits([310, 340, 300]) and not build.fits([330, 340, 10])

for name, want in {"Bambu Lab P1S 0.4 nozzle": ("Bambu Lab P1S", 256, .4), "Bambu Lab A1 mini 0.4 nozzle": ("Bambu Lab A1 mini", 180, .4), "Bambu Lab A1 0.6 nozzle": ("Bambu Lab A1", 256, .6), "No such printer": ("No such printer", 256, .4)}.items():
    out = subprocess.run([sys.executable, "-c", "import slicer; p = slicer.printer(); print(repr(p))"], cwd="/srv", env=os.environ | {"PRINTER_PROFILE": name}, capture_output=True, text=True, check=True).stdout.splitlines()
    p = eval(out[-1]); print(p); assert (p["name"], p["space"][0], p["nozzle"]) == want and p["layer"] == .2 and p["material"] == "PLA", (p, want)
print("floating pieces and printers are right")
