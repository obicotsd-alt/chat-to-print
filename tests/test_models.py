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
