"""Runs in the worker: which pieces count as floating, and what each printer's profile says."""
import sys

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

import numpy as np
rough = trimesh.creation.icosphere(subdivisions=6, radius=40); rough.vertices *= 1 + .02 * np.random.default_rng(1).random((len(rough.vertices), 1))
edges = build.from_mesh(rough)[3]; left = sum(e["pts"][0][0] < 0 for e in edges); top = sum(e["pts"][0][2] > 0 for e in edges)
assert len(edges) == 20000 and 8000 < left < 12000 and 8000 < top < 12000, ("the creases come from one side", len(edges), left, top)
assert len(build.from_mesh(B([10, 10, 10], 0, 0, 5))[3]) == 12

import slicer
assert len(slicer.printers()) >= 16 and all(len(p["nozzles"]) == 4 for p in slicer.printers()), slicer.printers()
for p in slicer.printers():
    for n in p["nozzles"]:
        o = slicer.options(n["name"]); assert o["default"]["process"] in o["process"] and o["default"]["filament"] in o["filament"] and o["default"]["plate"] in o["plates"] and o["facts"]["nozzle"] == float(n["nozzle"]), o["default"]
loop = {"process": {"A": {"name": "A", "inherits": "B"}, "B": {"name": "B", "inherits": "A"}}}
try:
    slicer.load("process", "A", loop); raise SystemExit("a loop went unnoticed")
except slicer.SliceError:
    pass
for name, want in {"Bambu Lab P1S 0.4 nozzle": ("Bambu Lab P1S", [256, 256, 250], .4, .2), "Bambu Lab A1 mini 0.4 nozzle": ("Bambu Lab A1 mini", [180, 180, 180], .4, .2),
                   "Bambu Lab A1 0.6 nozzle": ("Bambu Lab A1", [256, 256, 256], .6, .3), "No such printer": ("No such printer", [256, 256, 256], .4, .2)}.items():
    f = slicer.options(name)["facts"]; assert (f["name"], f["space"], f["nozzle"], f["layer"], f["material"]) == (*want, "PLA"), (f, want)
print("floating pieces and printers are right")
