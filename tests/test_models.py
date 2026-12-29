"""Runs inside the worker container: every file format, and changing meshes."""
import contextlib, io, os, sys, tempfile, time, zipfile
sys.path.insert(0, "/srv")
import numpy as np, trimesh
from build123d import Box, Cylinder, Pos, export_step
import models

os.chdir(tempfile.mkdtemp())
near = lambda a, b, tol=.02: np.allclose(a, b, atol=tol)


def load(*a, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        m = models.load(*a, **k)
    return m, out.getvalue()


def mesh_xml(id, m, extra=""):
    return (f'<object id="{id}" type="model" {extra}><mesh><vertices>' + "".join(f'<vertex x="{a}" y="{b}" z="{c}"/>' for a, b, c in m.vertices)
            + "</vertices><triangles>" + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces) + "</triangles></mesh></object>")


NS = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'


def threemf(name, files):
    with zipfile.ZipFile(name, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)


box = trimesh.creation.box((40, 20, 10))
for kind in ("stl", "obj", "ply", "off"):
    box.export(f"b.{kind}"); m, _ = load(f"b.{kind}")
    assert near(m.extents, (40, 20, 10)) and near(m.bounds[0], (-20, -10, 0)) and m.is_volume, kind
g = box.copy(); g.apply_scale(.001); g.export("b.glb"); m, _ = load("b.glb"); assert near(sorted(m.extents), (10, 20, 40)), "glb in metres"
export_step(Pos(100, 5, 7) * (Box(40, 20, 10) - Cylinder(4, 20)), "b.step"); s, said = load("b.step")
assert near(tuple(s.bounding_box().min), (-20, -10, 0)) and "8.00 mm" in said, said
print("every format opens")

# The way Bambu Studio writes a project: each object in its own file, turned on the plate, with a cutout and a modifier.
hole = trimesh.creation.cylinder(radius=3, height=30); c, k = np.cos(.6), np.sin(.6)
root = f"""<model unit="millimeter" {NS}><resources><object id="9" type="model"><components>
<component p:path="/3D/Objects/a.model" objectid="1"/><component p:path="/3D/Objects/a.model" objectid="2" transform="1 0 0 0 1 0 0 0 1 5 0 0"/><component p:path="/3D/Objects/a.model" objectid="3"/></components></object>{mesh_xml(10, box)}</resources>
<build><item objectid="9" transform="{c} {k} 0 {-k} {c} 0 0 0 1 100 100 5"/><item objectid="10" transform="1 0 0 0 1 0 0 0 1 180 100 5"/></build></model>"""
part = f'<model unit="millimeter" {NS}><resources>{mesh_xml(1, box)}{mesh_xml(2, hole)}{mesh_xml(3, trimesh.creation.box((90, 90, 90)))}</resources><build/></model>'
conf = '<config><object id="9"><metadata key="name" value="bracket"/><part id="1" subtype="normal_part"/><part id="2" subtype="negative_part"/><part id="3" subtype="modifier_part"/></object></config>'
threemf("p.3mf", {"3D/3dmodel.model": root, "3D/Objects/a.model": part, "Metadata/model_settings.config": conf})
both, said = load("p.3mf"); assert "2 separate objects" in said and "bracket" in said and "Left out 1" in said, said
one, _ = load("p.3mf", item=1)
assert near(one.extents, (40, 20, 10)), one.extents   # straightened, and without the big modifier
assert abs(one.volume - (8000 - np.pi * 9 * 10)) < 15 and one.is_volume, one.volume
threemf("inch.3mf", {"3D/3dmodel.model": f'<model unit="inch" {NS}><resources>{mesh_xml(1, trimesh.creation.box((2, 1, 1)))}</resources><build><item objectid="1"/></build></model>'})
assert near(load("inch.3mf")[0].extents, (50.8, 25.4, 25.4))
for files, word in (({"Metadata/plate_1.gcode": "G1", "3D/3dmodel.model": f"<model {NS}><resources/><build/></model>"}, "printer instructions"), ({"a.txt": "x"}, "no 3D model")):
    threemf("bad.3mf", files)
    try:
        load("bad.3mf"); raise SystemExit("opened a bad file")
    except ValueError as e:
        assert word in str(e), e
print("3MF projects open")

# Changing meshes, with build123d shapes as tools. A hollow model stays hollow.
m = models.cut(box, Cylinder(5, 50)); assert m.is_volume and abs(m.volume - (8000 - np.pi * 25 * 10)) < 15, m.volume
j = models.join(box, Pos(25, 0, 0) * Box(20, 6, 6)); assert j.is_volume and near(j.extents, (55, 20, 10)), j.extents
inner = trimesh.creation.box((30, 10, 4)); inner.invert(); trimesh.util.concatenate([box, inner]).export("hollow.stl"); h, _ = load("hollow.stl")
assert abs(h.volume - 6800) < 1, h.volume
h2 = models.cut(h, Pos(18, 0, 5) * Box(2, 2, 2)); assert abs(h2.volume - 6792) < 1, h2.volume
print("cut and join work")

t = time.time(); ball = trimesh.creation.icosphere(subdivisions=8, radius=40); n = len(ball.faces); ball.export("ball.stl"); m, said = load("ball.stl")
assert n > 1_000_000 and len(m.faces) <= models.MAX_FACES and near(m.extents, (80, 80, 80), .1) and m.is_watertight, said
print(f"{n} triangles simplified in {time.time() - t:.0f} s")

# Relief: smooth at every angle, closed, light where nothing happens, and only where it was asked for.
t = time.time(); a = np.linspace(0, 2 * np.pi, 200); ring = np.c_[8 * np.cos(a), 20 + 8 * np.sin(a)]
assert near(models.distance(np.array([0, 10.]), np.array([20, 20.]), ring), (8, 2)), "distance to a curve"
cup = Cylinder(20, 40) - Pos(0, 0, 3) * Cylinder(17, 40); cup = Pos(0, 0, 20) * cup
ridge = lambda x, y, z: np.where(np.hypot(x, y) > 19.5, 1.5 * np.clip(1 - (models.distance(20 * np.arctan2(y, x), z, ring) / 2) ** 2, 0, 1), 0)
s = models.sculpt(cup, ridge); r = np.hypot(s.vertices[:, 0], s.vertices[:, 1]); up = r > 20.02
assert s.is_watertight and near(r.max(), 21.5, .03) and len(s.faces) < 150_000 and abs(s.volume - cup.volume - 205) < 6, (len(s.faces), r.max(), s.volume - cup.volume)
u, z = 20 * np.arctan2(s.vertices[up, 1], s.vertices[up, 0]), s.vertices[up, 2]; assert models.distance(u, z, ring).max() < 2.05, "relief in the wrong place"
c = s.triangles_center; on = models.distance(20 * np.arctan2(c[:, 1], c[:, 0]), c[:, 2], ring) < 1.5; on &= np.hypot(c[:, 0], c[:, 1]) > 19.5
off = np.abs(np.hypot(c[on, 0], c[on, 1]) - 20 - ridge(*c[on].T)); assert off.max() < .08, ("the ridge is stepped", off.max())
gap = trimesh.creation.box((10, 10, 10)); gap.update_faces(np.arange(12) > 0)
try:
    models.sculpt(gap, lambda x, y, z: 0 * x); raise SystemExit("relief on a shape with gaps")
except ValueError as e:
    assert "gaps" in str(e), e
print(f"relief is smooth, {len(s.faces)} triangles in {time.time() - t:.0f} s")

sys.argv = ["build.py", ".", "--script-only"]; open("model.py", "w").write("pass\n"); import build
with contextlib.redirect_stdout(io.StringIO()):
    small = build.lighter(ball)
assert len(small.faces) <= build.MOST and small.is_watertight and near(small.extents, (80, 80, 80), .05)
def grid(n):   # a ring drawn on a plain grid of n x n squares, 40 mm wide
    g = np.linspace(-20, 20, n + 1); x, y = np.meshgrid(g, g); z = 1.5 * (abs(np.hypot(x, y) - 12) < 5); i = np.arange(n * (n + 1)).reshape(n, n + 1)[:, :-1].ravel()
    return trimesh.Trimesh(np.c_[x.ravel(), y.ravel(), z.ravel()], np.r_[np.c_[i, i + 1, i + n + 2], np.c_[i, i + n + 2, i + n + 1]])
rough = trimesh.util.concatenate([grid(60).apply_translation([50 * k, 0, 0]) for k in range(12)])
assert build.stepped(rough) and not build.stepped(s) and not build.stepped(trimesh.creation.box((10, 10, 10)))
print("detailed meshes are made lighter, and stepped relief is noticed")
