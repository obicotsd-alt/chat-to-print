"""Runs one model script and writes its files. Started by server.py as a separate, limited process.

build.py WORKDIR [--script-only]   WORKDIR holds model.py and inputs/; results are written beside them.
The script must leave its part in `result`: a build123d shape or builder, or a trimesh mesh.
"""
import json, os, sys, traceback, unicodedata

import numpy as np

TOL, ANG = 0.05, 0.2
MOST = 400_000   # triangles a browser shows comfortably
NEAR = .6   # mm: pieces this close count as touching, so that hinges and chains printed in place pass
r = lambda v, n=4: round(float(v), n)
xyz = lambda v: [r(v.X), r(v.Y), r(v.Z)]
arr = lambda v: [r(x) for x in v]


finite = lambda v: bool(np.isfinite(np.array(v, dtype=float)).all())


def details(info, measure):
    """Adds the exact measurements. Odd surfaces can lack one; they stay visible, just without it."""
    try:
        extra = measure()
        if all(finite(v) for v in extra.values()):
            info.update(extra)
            return
    except Exception:
        pass
    info["type"] = "OTHER"


def face_details(f):
    from build123d import GeomType
    from nanocct.BRepAdaptor import BRepAdaptor_Surface
    if f.geom_type == GeomType.PLANE:
        return {"normal": xyz(f.normal_at())}
    if f.geom_type == GeomType.CYLINDER:
        c = BRepAdaptor_Surface(f.wrapped).Cylinder(); p, d = c.Axis().Location(), c.Axis().Direction()
        # A hole's surface normal points at its axis, a boss's points away from it.
        on = f.position_at(.5, .5); q, n = np.array(xyz(on)), np.array(xyz(f.normal_at(on)))
        o, a = np.array((p.X(), p.Y(), p.Z())), np.array((d.X(), d.Y(), d.Z()))
        return {"radius": r(c.Radius()), "axis": arr(a), "axis_point": arr(o), "hole": bool(n @ (q - o - a * (a @ (q - o))) < 0)}
    if f.geom_type == GeomType.SPHERE:
        c = BRepAdaptor_Surface(f.wrapped).Sphere(); p = c.Location()
        return {"radius": r(c.Radius()), "center": arr((p.X(), p.Y(), p.Z()))}
    return {}


def from_brep(shape):
    """Triangles tagged by face, and edges with their exact geometry, for measuring in the browser."""
    from build123d import GeomType
    pos, tri_face, faces, edges = [], [], [], []
    for i, f in enumerate(shape.faces()):
        verts, tris = f.tessellate(TOL, ANG)
        v = [xyz(p) for p in verts]
        for t in tris:
            pos.extend(v[k] for k in t)
            tri_face.append(i)
        if not v or not tris:
            faces.append({"type": "OTHER", "area": 0, "center": [0, 0, 0]})
            continue
        # From the triangles if the exact values can't be computed.
        t = np.array(v)[np.array(tris)]; area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2
        info = {"type": f.geom_type.name, "area": r(area, 3), "center": arr(t.mean((0, 1)))}
        for k, get in (("area", lambda: r(f.area, 3)), ("center", lambda: xyz(f.center()))):
            try:
                info[k] = get() if finite(get()) else info[k]
            except Exception:
                pass
        details(info, lambda: face_details(f))
        faces.append(info)
    for e in shape.edges():
        if not e.length >= 1e-6:   # also skips one whose length isn't a number
            continue
        n = 1 if e.geom_type == GeomType.LINE else int(np.clip(e.length / .7, 12, 96))
        info = {"type": e.geom_type.name, "length": r(e.length), "pts": [xyz(e.position_at(k / n)) for k in range(n + 1)]}
        if not finite(info["pts"]):
            continue
        if e.geom_type == GeomType.CIRCLE:
            details(info, lambda: {"radius": r(e.radius), "center": xyz(e.arc_center), "axis": xyz(e.normal()), "full": bool(e.is_closed)})
        edges.append(info)
    return pos, tri_face, faces, edges


def from_mesh(m):
    """An STL has no exact geometry, so sharp creases become edges. The page sorts the triangles into faces (measure.js)."""
    # Finely sculpted models have far more creases than can be listed. The sharpest are kept, so they come from all over.
    angles = m.face_adjacency_angles; order = np.argsort(-angles, kind="stable")[:20000]; sharp = m.face_adjacency_edges[order[angles[order] > np.radians(20)]]
    edges = [{"type": "LINE", "length": r(np.linalg.norm(m.vertices[a] - m.vertices[b])),
              "pts": [arr(m.vertices[a]), arr(m.vertices[b])]} for a, b in sharp]
    return m.triangles.reshape(-1, 3).round(4).tolist(), [0] * len(m.faces), [], edges


def lighter(m):
    """A mesh the browser can show: the triangles that add least are left out, first by a hundredth of a millimetre."""
    from manifold3d import Manifold, Mesh
    n = len(m.faces)
    try:
        solid = Manifold(Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))
    except Exception:   # it has gaps
        solid = None
    for off in (.005, .01, .02, .04):
        if solid is None:
            break
        q = solid.simplify(off).to_mesh()
        if 0 < len(q.tri_verts) <= MOST:
            import trimesh
            out = trimesh.Trimesh(q.vert_properties[:, :3], q.tri_verts); out.merge_vertices()
            print(f"Simplified from {n} to {len(out.faces)} triangles. The surface moved by at most about {off} mm."); return out
    sys.exit(f"The model has {n} triangles, and {MOST} is the most. Use a larger step or less detail.")


def stepped(m):
    """The usual size of the steps in relief that was sampled too coarsely, or None."""
    sharp = m.face_adjacency_angles > np.radians(30)
    if sharp.sum() < 4000:
        return None
    a, b = m.vertices[m.face_adjacency_edges[sharp]].transpose(1, 0, 2); size = float(np.median(np.linalg.norm(a - b, axis=1)))
    return size if size > .3 else None


def floating(m):
    """How high above the bed each piece starts that touches neither the bed nor anything standing on it."""
    if m.body_count < 2:
        return []
    from manifold3d import Manifold, Mesh
    # A hollow inside a part is a surface of its own, facing inward. It isn't a piece.
    pieces = [p for p in m.split(only_watertight=False) if len(p.faces) > 3 and not (p.is_watertight and p.volume <= 0)]
    if len(pieces) > 300:
        return []
    solids = [Manifold(Mesh(np.asarray(p.vertices, np.float32), np.asarray(p.faces, np.uint32))) for p in pieces]

    def touch(i, j):
        (a0, a1), (b0, b1) = pieces[i].bounds, pieces[j].bounds
        if (a0 - NEAR > b1).any() or (b0 - NEAR > a1).any():
            return False
        # A piece with gaps in its surface can't be measured, so its box decides.
        return True if solids[i].is_empty() or solids[j].is_empty() else solids[i].min_gap(solids[j], NEAR * 2) <= NEAR
    held = [i for i, p in enumerate(pieces) if p.bounds[0][2] < NEAR]; loose = set(range(len(pieces))) - set(held)
    while held and loose:
        i = held.pop(); found = {j for j in loose if touch(i, j)}; loose -= found; held += found
    return sorted(r(pieces[i].bounds[0][2], 1) for i in loose)


def view(m, right, up, size):
    from PIL import Image
    right, up = np.array(right, float), np.array(up, float)
    right /= np.linalg.norm(right); up -= right * up.dot(right); up /= np.linalg.norm(up)
    toward = np.cross(right, up)
    p = m.vertices @ np.stack([right, up, toward], 1)
    p[:, :2] -= (p[:, :2].min(0) + p[:, :2].max(0)) / 2
    span = max(np.ptp(p[:, :2], axis=0).max() * 1.12, 1e-6)
    p[:, 0] = (p[:, 0] / span + .5) * size; p[:, 1] = (.5 - p[:, 1] / span) * size
    light = right * -.35 + up * .5 + toward; light /= np.linalg.norm(light)
    img = np.full((size, size, 3), 245, np.uint8); depth = np.full((size, size), -np.inf)
    front = m.face_normals @ toward > 1e-6
    shade = .35 + .65 * np.clip(m.face_normals @ light, 0, 1)
    tri, shade = p[m.faces[front]], shade[front]
    # Small triangles, which a finely sculpted model has by the hundred thousand, are drawn together: one pixel of each at a time.
    lo = np.maximum(tri[:, :, :2].min(1).astype(int), 0); wide = np.minimum(tri[:, :, :2].max(1).astype(int) + 2, size) - lo; small = (wide <= 8).all(1)
    for i, j in np.ndindex(8, 8):
        k = np.flatnonzero(small & (wide[:, 0] > i) & (wide[:, 1] > j))
        if not len(k):
            continue
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri[k].transpose(1, 2, 0); x, y = lo[k, 0] + i, lo[k, 1] + j
        det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy); flat = abs(det) < 1e-9; det[flat] = 1
        u = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / det; v = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / det
        w = 1 - u - v; z = u * az + v * bz + w * cz
        hit = np.flatnonzero(~flat & (u >= -.001) & (v >= -.001) & (w >= -.001) & (z > depth[y, x])); hit = hit[np.argsort(z[hit])]   # the nearest is written last
        depth[y[hit], x[hit]] = z[hit]; img[y[hit], x[hit]] = np.array([80, 150, 215]) * shade[k[hit], None]
    for t, s in zip(tri[~small], shade[~small]):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(det) < 1e-9:
            continue
        x0, y0 = max(int(min(ax, bx, cx)), 0), max(int(min(ay, by, cy)), 0)
        x1, y1 = min(int(max(ax, bx, cx)) + 2, size), min(int(max(ay, by, cy)) + 2, size)
        gx, gy = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
        u = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / det
        v = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / det
        w = 1 - u - v; z = u * az + v * bz + w * cz
        d = depth[y0:y1, x0:x1]; hit = (u >= -.001) & (v >= -.001) & (w >= -.001) & (z > d)
        d[hit] = z[hit]
        img[y0:y1, x0:x1][hit] = (np.array([80, 150, 215]) * s).astype(np.uint8)
    return Image.fromarray(img)


def picture(m, n=460):
    from PIL import Image, ImageDraw
    sheet = Image.new("RGB", (2 * n, 2 * n), "white"); d = ImageDraw.Draw(sheet)
    for i, (name, a, b) in enumerate([("Angled", (1, 1, 0), (-1, 1, 1.6)), ("Front: X right, Z up", (1, 0, 0), (0, 0, 1)),
                                      ("Top: X right, Y up", (1, 0, 0), (0, 1, 0)), ("From below", (1, 1, 0), (1, -1, 1.2))]):
        x, y = i % 2 * n, i // 2 * n
        img = view(m, a, b, n); sheet.paste(img, (x, y)); d.text((x + 10, y + 8), name, fill="black", font_size=18)
        if i == 0:
            img.resize((200, 200)).save("thumb.png")
    sheet.save("preview.png")


def main(work, script_only):
    os.chdir(work)
    scope = {"__name__": "__main__", "__file__": "model.py"}
    try:
        exec(compile(open("model.py").read(), "model.py", "exec"), scope)
    except BaseException:
        lines = traceback.format_exc().splitlines()
        sys.exit("Script failed:\n" + "\n".join([l for l in lines if "build.py" not in l][-14:]))
    if script_only:
        return
    import trimesh
    part = scope.get("result")
    if part is None:
        sys.exit("The script must assign the finished part to a variable called `result`.")
    if isinstance(part, trimesh.Trimesh):
        part.merge_vertices(); kind = "mesh"; steps = stepped(part) if "load(" not in open("model.py").read() else None
        if steps:
            print(f"The fine detail is made of steps of about {steps:.1f} mm, so it looks jagged up close, which the picture is too small to show. "
                  "Make it with `from models import sculpt, distance`: sculpt(shape, depth) puts relief on a plain shape and picks fine enough triangles. "
                  "depth(x, y, z) takes arrays of surface points and gives mm outward, 0 where nothing belongs. distance(u, v, points) is the distance to a curve.")
        mesh = lighter(part) if len(part.faces) > MOST else part
        mesh.apply_translation([0, 0, -mesh.bounds[0][2]]); mesh.export("model.stl")
        pos, tri_face, faces, edges = from_mesh(mesh)
    else:
        from build123d import Compound, Pos, export_step, export_stl
        part = getattr(part, "part", part)
        if isinstance(part, (list, tuple)):
            part = Compound(children=list(part))
        if not part or not part.solids():
            sys.exit("`result` holds no solid.")
        part = Pos(0, 0, -part.bounding_box().min.Z) * part
        # The name a CAD program shows. STEP files are only sure to keep plain letters.
        part.label = unicodedata.normalize("NFKD", os.environ.get("PART_NAME", "")).encode("ascii", "ignore").decode().strip() or "Part"
        export_stl(part, "model.stl", tolerance=TOL, angular_tolerance=ANG); export_step(part, "model.step")
        pos, tri_face, faces, edges = from_brep(part)
        mesh = trimesh.load("model.stl", force="mesh"); kind = "solid"
    if len(mesh.faces) > MOST:
        sys.exit("The model has too many triangles. Simplify it.")
    n = mesh.face_normals; z = mesh.triangles[:, :, 2].max(1)
    down = n[:, 2] < -np.cos(np.radians(45)) - 1e-3; base = down & (z < .05)
    stats = {"kind": kind, "size": arr(mesh.extents), "volume_cm3": r(mesh.volume / 1000, 2), "watertight": bool(mesh.is_watertight),
             "bodies": int(mesh.body_count), "floating": floating(mesh),
             "bed_contact_mm2": r(mesh.area_faces[base].sum(), 1), "steep_overhang_mm2": r(mesh.area_faces[down & ~base].sum(), 1)}
    json.dump({"stats": stats, "positions": [c for p in pos for c in p], "triFace": tri_face, "faces": faces, "edges": edges},
              open("view.json", "w"), separators=(",", ":"), allow_nan=False)
    picture(mesh)


main(sys.argv[1], "--script-only" in sys.argv)
