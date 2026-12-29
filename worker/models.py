"""Opens model files and changes meshes. Model scripts use it: from models import load, cut, join, to_mesh, sculpt, distance

Everything comes back in millimetres, centered on X and Y and standing on Z = 0, as the viewer shows it.
"""
import os, zipfile
import xml.etree.ElementTree as ET

import numpy as np
import trimesh

MAX_FACES = 200_000   # what a browser can show comfortably; finer than a 0.4 mm nozzle for any normal part
UNITS = {"micron": .001, "millimeter": 1, "centimeter": 10, "inch": 25.4, "foot": 304.8, "meter": 1000}
f = lambda v: " x ".join(f"{x:.2f}" for x in v)
at = lambda v: "(" + ", ".join(f"{x + 0:.2f}" for x in np.round(v, 2)) + ")"


def load(path, item=None):
    """A STEP file gives an exact build123d shape; anything else gives a trimesh mesh.
    item picks one object, counting from 1, when a 3MF holds several."""
    kind = os.path.splitext(path)[1].lower()
    if kind in (".step", ".stp"):
        return _step(path)
    parts = _threemf(path) if kind == ".3mf" else [("model", _other(path, kind), 0)]
    if len(parts) > 1 and item is None:
        print(f"{len(parts)} separate objects, all loaded in their places. Load one with load(path, item=N):")
        for i, (name, m, _) in enumerate(parts[:20], 1):
            print(f"  {i}. {name[:60]}: {f(m.extents)} mm")
    if item is not None:
        if not 1 <= item <= len(parts):
            raise ValueError(f"There are {len(parts)} objects, so item must be 1 to {len(parts)}.")
        parts = [parts[item - 1]]
    mesh = trimesh.util.concatenate([m for _, m, _ in parts]) if len(parts) > 1 else parts[0][1]
    mesh = trimesh.Trimesh(mesh.vertices, mesh.faces)
    if len(parts) == 1 and parts[0][2]:   # straighten what was only turned to fit on the plate
        mesh.apply_transform(trimesh.transformations.rotation_matrix(-parts[0][2], [0, 0, 1]))
    mesh.merge_vertices()
    mesh.update_faces(mesh.nondegenerate_faces()); mesh.remove_unreferenced_vertices()
    if not len(mesh.faces):
        raise ValueError("The file holds no solid shape.")
    if len(mesh.faces) > MAX_FACES:
        n = len(mesh.faces); mesh = mesh.simplify_quadric_decimation(face_count=MAX_FACES)
        print(f"Simplified from {n} to {len(mesh.faces)} triangles.")
    if not mesh.is_watertight:
        mesh.fill_holes()
    if not mesh.is_winding_consistent:
        mesh.fix_normals(multibody=False)
    if mesh.volume < 0:   # only as a whole: an inside-out shell within a solid is a hollow
        mesh.invert()
    lo, hi = mesh.bounds; mesh.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    print(f"A mesh of {len(mesh.faces)} triangles" + ("." if mesh.is_watertight else ", with gaps in its surface, so cut and join may fail."))
    if max(mesh.extents) < 3 or max(mesh.extents) > 1500:
        print("The size looks wrong for a printed part, so the file may use inches or metres. Ask, then scale it with mesh.apply_scale(25.4) or (1000).")
    _flat_faces(mesh)
    return mesh


def _flat_faces(mesh):
    big = sorted(zip(mesh.facets_area, mesh.facets_normal, mesh.facets), key=lambda g: -g[0])[:8]
    if big:
        print("Largest flat faces:")
    for area, normal, tris in big:
        p = mesh.triangles[tris].reshape(-1, 3)
        print(f"  {area:.0f} mm2 facing {at(normal)}, from {at(p.min(0))} to {at(p.max(0))}")


def _step(path):
    from build123d import GeomType, Pos, import_step
    s = import_step(path)
    if not s.solids():
        raise ValueError("The file holds no solid shape.")
    b = s.bounding_box(); s = Pos(-(b.min.X + b.max.X) / 2, -(b.min.Y + b.max.Y) / 2, -b.min.Z) * s
    print(f"Exact geometry with {len(s.solids())} solid(s) and {len(s.faces())} faces.")
    round_ones = [x for x in s.faces() if x.geom_type == GeomType.CYLINDER]
    if round_ones:
        print("Round faces (diameter, center):")
    for x in sorted(round_ones, key=lambda x: -x.area)[:15]:
        try:
            print(f"  {2 * x.radius:.2f} mm at {at(tuple(x.center()))}")
        except Exception:
            pass
    return s


def _other(path, kind):
    # process=False: load() does its own cleaning.
    scene = trimesh.load(path, file_type=kind[1:], process=False)
    if isinstance(scene, trimesh.Scene):
        scene = scene.to_geometry() if scene.geometry else None
    if not isinstance(scene, trimesh.Trimesh):
        raise ValueError("The file holds no solid shape.")
    if kind == ".glb":   # glTF is in metres with Y up, though some programs write millimetres
        scene.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
        if max(scene.extents) < 2:
            scene.apply_scale(1000)
    return scene


def _threemf(path):
    """The objects on the plate as (name, mesh, how far it was turned around Z). Follows Bambu Studio's way of putting each object in its own file."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ValueError("This isn't a valid 3MF file.")
    names = {"/" + n.lstrip("/").lower(): n for n in z.namelist()}
    root = next((n for n in names if n == "/3d/3dmodel.model"), None) or next((n for n in names if n.endswith(".model")), None)
    if not root:
        raise ValueError("This 3MF holds no 3D model.")
    tag, files = (lambda e: e.tag.rsplit("}", 1)[-1]), {}
    attr = lambda e, k: next((v for n, v in e.attrib.items() if n.rsplit("}", 1)[-1] == k), None)

    def matrix(e):
        m = np.eye(4); t = attr(e, "transform")
        if t:
            m[:3, :] = np.array(t.split(), float).reshape(4, 3).T
        return m

    def read(name):
        """{object id: (name, vertices, triangles, components)}, the build items and the unit of one file inside the 3MF."""
        if name not in files:
            if name not in names:
                raise ValueError(f"A part of this 3MF is missing: {name}")
            objects, items, unit, v, t, comps = {}, [], 1, [], [], []
            for event, e in ET.iterparse(z.open(names[name]), ("start", "end")):
                k = tag(e)
                if event == "start":
                    if k == "model":
                        unit = UNITS.get(e.get("unit", "millimeter"), 1)
                    elif k == "object":
                        v, t, comps = [], [], []
                elif k == "vertex":
                    v.append((float(e.get("x")), float(e.get("y")), float(e.get("z")))); e.clear()
                elif k == "triangle":
                    t.append((int(e.get("v1")), int(e.get("v2")), int(e.get("v3")))); e.clear()
                elif k in ("vertices", "triangles"):
                    e.clear()   # drops the emptied children, which add up in big files
                elif k == "component":
                    comps.append(((attr(e, "path") or name).lower(), e.get("objectid"), matrix(e)))
                elif k == "object":
                    if e.get("type", "model") in ("model", "solidsupport", "surface"):
                        objects[e.get("id")] = (e.get("name"), np.array(v, float).reshape(-1, 3), np.array(t, int).reshape(-1, 3), comps)
                    e.clear()
                elif k == "item":
                    items.append(((attr(e, "path") or name).lower(), e.get("objectid"), matrix(e)))
            files[name] = objects, items, unit
        return files[name]

    # Bambu Studio marks parts that aren't printed as such: cutouts, modifiers and support painting.
    label, special = {}, {}
    if "/metadata/model_settings.config" in names:
        for o in ET.fromstring(z.read(names["/metadata/model_settings.config"])).iter("object"):
            for m in o.findall("metadata"):
                if m.get("key") == "name":
                    label[o.get("id")] = m.get("value")
            for p in o.findall("part"):
                special[o.get("id"), p.get("id")] = p.get("subtype", "normal_part")

    def collect(file, id, m, top, out, depth=0):
        objects, _, unit = read(file)
        if depth > 8 or id not in objects:
            return
        _, v, t, comps = objects[id]
        if len(t):
            mesh = trimesh.Trimesh(trimesh.transform_points(v * unit, m), t, process=False)
            if np.linalg.det(m[:3, :3]) < 0:
                mesh.invert()
            out.append((special.get((top, id), "normal_part"), mesh))
        for path, child, cm in comps:
            cm = cm.copy(); cm[:3, 3] *= unit
            collect(path, child, m @ cm, top, out, depth + 1)

    objects, items, unit = read(root); found, skipped = [], 0
    for path, id, m in items or [(root, i, np.eye(4)) for i in objects]:
        m = m.copy(); m[:3, 3] *= unit; out = []
        collect(path, id, m, id, out)
        solid = [x for kind, x in out if kind == "normal_part"]; holes = [x for kind, x in out if kind == "negative_part"]
        skipped += len(out) - len(solid) - len(holes)
        if not solid:
            continue
        mesh = trimesh.util.concatenate(solid) if len(solid) > 1 else solid[0]
        if holes:
            try:
                mesh = cut(mesh, *holes)
            except ValueError as e:
                print(f"A cutout in this file couldn't be applied: {e}")
        turn = float(np.arctan2(m[1, 0], m[0, 0])) if np.allclose(m[2, :2], 0) and np.allclose(m[:2, 2], 0) else 0
        own = read(path)[0].get(id)
        found.append((label.get(id) or (own and own[0]) or "object", mesh, turn))
    if skipped:
        print(f"Left out {skipped} modifier or support shape(s), which aren't printed as solids.")
    if not found:
        sliced = any(n.endswith(".gcode") for n in names)
        raise ValueError("This file only holds printer instructions, not a 3D model. Use the project it was sliced from." if sliced else "This 3MF holds no 3D model.")
    return found


def to_mesh(shape):
    """A trimesh mesh from a build123d shape or builder. Meshes come back as they are."""
    if isinstance(shape, trimesh.Trimesh):
        return shape
    shape = getattr(shape, "part", shape); solids = []
    for s in shape.solids():
        v, t = s.tessellate(.05, .2); m = trimesh.Trimesh([tuple(p) for p in v], t); m.merge_vertices(); m.fix_normals(); solids.append(m)
    return trimesh.util.concatenate(solids) if len(solids) > 1 else solids[0]


def _combine(how, shapes):
    meshes = []
    for i, s in enumerate(shapes):
        b = to_mesh(s).copy(); b.merge_vertices()
        if not b.is_watertight:
            b.fill_holes()
        if not b.is_volume:
            b.fix_normals(multibody=False)
        if not b.is_volume:
            raise ValueError(f"{'The mesh' if i == 0 else 'A shape'} has gaps in its surface, so it can't be cut or joined. Rebuild that part instead.")
        meshes.append(b)
    out = getattr(trimesh.boolean, how)(meshes, engine="manifold"); out.merge_vertices()
    if not len(out.faces):
        raise ValueError("Nothing is left of the shape.")
    return out


def cut(shape, *tools):
    """shape with every tool removed from it. Takes meshes and build123d shapes; gives a mesh."""
    return _combine("difference", (shape, *tools))


def join(shape, *others):
    """All shapes merged into one solid. Takes meshes and build123d shapes; gives a mesh."""
    return _combine("union", (shape, *others))


def sculpt(shape, depth, step=.25, off=.015):
    """shape with relief on its surface, as a mesh. depth(x, y, z) takes arrays of points on the surface and gives how far each moves outward, in mm.
    Triangles get smaller, down to step, only where the relief bends by more than off, so fine detail stays smooth and plain areas stay light."""
    from manifold3d import Manifold, Mesh
    if isinstance(shape, trimesh.Trimesh):
        m = shape.copy(); m.merge_vertices()
    else:   # finer than usual, or the facets of round walls would show through
        found = (getattr(shape, "part", shape)).solids(); parts = []
        for s in found:
            v, t = s.tessellate(.005, .05); b = trimesh.Trimesh([tuple(p) for p in v], t); b.merge_vertices(); b.fix_normals(); parts.append(b)
        m = trimesh.util.concatenate(parts)
    size = lambda p: np.broadcast_to(np.nan_to_num(np.asarray(depth(*p.T), float)), len(p))
    # First evenly, so that no detail is missed and there are no slivers, then finer where the relief needs it.
    try:
        solid = Manifold(Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))
    except Exception:
        raise ValueError("The shape has gaps in its surface, so it can't take relief. Rebuild it instead.") from None
    even = solid.refine_to_length(max(1., (m.area / 60000) ** .5)).to_mesh(); m = trimesh.Trimesh(even.vert_properties[:, :3], even.tri_verts); m.merge_vertices()
    v, t = np.array(m.vertices), np.array(m.faces)

    def bends(a, b):
        long = np.linalg.norm(a - b, axis=1) > step; out = np.zeros(len(a), bool); a, b = a[long], b[long]
        if len(a):
            da, db = size(a), size(b)
            out[long] = np.max([np.abs(size(a + (b - a) * k) - da - (db - da) * k) for k in (.25, .5, .75)], axis=0) > off
        return out

    normal = trimesh.Trimesh(v, t, process=False).vertex_normals
    v, t, normal = _split(v, t, normal, bends)
    out = trimesh.Trimesh(v + normal * size(v)[:, None], t, process=False); out.merge_vertices(); return out


def _split(v, t, normal, wanted):
    """Halves the wanted edges until none is left. Neighbors share every new point, so no gaps open."""
    old, waiting = 0, np.zeros(0, int)   # an edge between older points was looked at before, and is wanted only if it still waits
    for _ in range(60):
        e = np.sort(t[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
        e, of = np.unique(e, axis=0, return_inverse=True); of = of.reshape(-1, 3)
        long = np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1); key = e[:, 0] * 2 ** 32 + e[:, 1]
        want = np.isin(key, waiting); new = e[:, 1] >= old; want[new] = wanted(v[e[new, 0]], v[e[new, 1]]); old = len(v)
        if not want.any():
            return v, t, normal
        # Only longest edges are cut, and a triangle that is cut at all is cut at its longest too. That turns slivers into good triangles.
        longest = of[np.arange(len(t)), long[of].argmax(1)]; cut = np.zeros(len(e), bool); cut[longest[want[of].any(1)]] = True
        while not cut[most := longest[cut[of].any(1)]].all():
            cut[most] = True
        waiting = key[want & ~cut]
        new = np.full(len(e), -1); new[cut] = len(v) + np.arange(cut.sum()); a, b = e[cut].T
        v = np.vstack([v, (v[a] + v[b]) / 2])
        n = normal[a] + normal[b]; normal = np.vstack([normal, n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]])
        # Turn each triangle so that its longest edge comes first, then cut it into two, three or four.
        k = (long[of].argmax(1)[:, None] + np.arange(3)) % 3; c = np.take_along_axis(t, k, 1); h = new[np.take_along_axis(of, k, 1)]
        A, B, C = c.T; ab, bc, ca = h.T; whole = ab < 0; out = [c[whole]]
        for X, Y, mid in ((B, C, bc), (C, A, ca)):   # the half on either side of the line from ab to C
            one, two = ~whole & (mid < 0), ~whole & (mid >= 0)
            out += [np.c_[ab, X, Y][one], np.c_[ab, X, mid][two], np.c_[ab, mid, Y][two]]
        t = np.vstack(out)
        if len(t) > 3_000_000:
            raise ValueError("The relief needs too many triangles. Use a larger step, such as sculpt(shape, depth, step=0.4), or softer detail.")
    return v, t, normal


def distance(u, v, points, closed=False):
    """How far each (u, v) is from the curve through points, for ridges and grooves in a relief."""
    from scipy.spatial import cKDTree
    p = np.asarray(points, float); p = np.vstack([p, p[:1]]) if closed else p; d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.linspace(0, d[-1], min(200_000, max(2, int(d[-1] / .02)))); line = np.c_[np.interp(s, d, p[:, 0]), np.interp(s, d, p[:, 1])]
    return cKDTree(line).query(np.c_[np.ravel(u), np.ravel(v)], workers=2)[0].reshape(np.shape(u))
