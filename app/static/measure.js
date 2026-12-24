// Geometry for the measuring tool. No drawing here, so it can be tested on its own.
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const len = a => Math.hypot(...a);
const unit = a => add([0, 0, 0], a, 1 / (len(a) || 1));
export const dist = (a, b) => len(sub(a, b));
const mm = v => `${(Math.abs(v) < 0.005 ? 0 : v).toFixed(2)} mm`;
const deg = v => `${v.toFixed(1)}°`;
const at = p => p.map(v => (Math.abs(v) < 0.005 ? 0 : v).toFixed(2)).join(", ");

// Reads view.json. Python can write NaN, which browsers reject along with the whole file, so a
// face or edge with a missing number becomes one that can be seen but not fully measured.
export function readModel(text) {
  const data = JSON.parse(text.replace(/-?\bInfinity\b|\bNaN\b/g, "null")), bad = v => v === null || (Array.isArray(v) && v.some(bad));
  if (!data.triFace?.length || !data.positions?.length) throw new Error("The model file is empty.");
  data.edges = data.edges.filter(e => e.pts.length > 1 && !bad(e.pts));
  for (const x of [...data.faces, ...data.edges]) if (Object.values(x).some(bad)) x.type = "OTHER";
  for (const f of data.faces) { f.area ??= 0; if (bad(f.center)) f.center = [0, 0, 0]; }
  for (const e of data.edges) e.length ??= e.pts.reduce((s, p, i) => s + (i ? dist(p, e.pts[i - 1]) : 0), 0);
  return data;
}

// A pick is {kind: "point", p}, {kind: "edge", e} or {kind: "face", f}, with e and f from view.json.
export function describe(pick) {
  if (pick.kind === "point") return { title: "Point", rows: [["Position", at(pick.p)]], text: `point at (${at(pick.p)})` };
  if (pick.kind === "edge") {
    const e = pick.e;
    if (e.type === "CIRCLE") {
      return { title: e.full ? "Circle" : "Arc", rows: [["Diameter", mm(2 * e.radius)], ["Radius", mm(e.radius)], ["Length", mm(e.length)], ["Center", at(e.center)]],
        text: `${e.full ? "circular edge" : "arc edge"}, diameter ${mm(2 * e.radius)}, center (${at(e.center)})` };
    }
    const a = e.pts[0], b = e.pts[e.pts.length - 1];
    return { title: e.type === "LINE" ? "Edge" : "Curve", rows: [["Length", mm(e.length)]], text: `${e.type === "LINE" ? "straight" : "curved"} edge, length ${mm(e.length)}, from (${at(a)}) to (${at(b)})` };
  }
  const f = pick.f, area = ["Area", `${f.area.toFixed(2)} mm²`];
  if (f.type === "CYLINDER") {
    const what = f.hole ? "Hole or inside curve" : "Outside curve";
    return { title: what, rows: [["Diameter", mm(2 * f.radius)], ["Radius", mm(f.radius)], area],
      text: `${what.toLowerCase()} (cylinder), diameter ${mm(2 * f.radius)}, axis through (${at(f.axis_point)}) along (${at(f.axis)}), face center (${at(f.center)})` };
  }
  if (f.type === "SPHERE") return { title: "Sphere", rows: [["Diameter", mm(2 * f.radius)], area], text: `sphere, diameter ${mm(2 * f.radius)}, center (${at(f.center)})` };
  if (f.type === "PLANE") return { title: "Flat face", rows: [area], text: `flat face, area ${f.area.toFixed(1)} mm2, center (${at(f.center)}), facing (${at(f.normal)})` };
  return { title: "Curved face", rows: [area], text: `curved face (${f.type.toLowerCase()}), area ${f.area.toFixed(1)} mm2, center (${at(f.center)})` };
}

// What a pick is for measuring to something else: a spot, a line (an edge or a round thing's axis) or a flat plane.
function shape(pick) {
  if (pick.kind === "point") return { is: "spot", p: pick.p };
  if (pick.kind === "edge") {
    const e = pick.e;
    if (e.type === "CIRCLE") return { is: "spot", p: e.center, r: e.radius, axis: e.axis, center: true };
    if (e.type === "LINE") return { is: "line", p: e.pts[0], q: e.pts[1], d: unit(sub(e.pts[1], e.pts[0])) };
    return null;
  }
  const f = pick.f;
  if (f.type === "PLANE") return { is: "plane", p: f.center, n: f.normal };
  if (f.type === "CYLINDER") {
    const d = unit(f.axis);   // the axis point nearest the face, since the stored one can be far away
    return { is: "line", p: add(f.axis_point, d, dot(sub(f.center, f.axis_point), d)), d, r: f.radius, center: true };
  }
  if (f.type === "SPHERE") return { is: "spot", p: f.center, r: f.radius, center: true };
  return null;
}
const foot = (p, l) => {
  let t = dot(sub(p, l.p), l.d);
  if (l.q) t = Math.min(Math.max(t, 0), dist(l.p, l.q));   // an edge ends; an axis doesn't
  return add(l.p, l.d, t);
};
const drop = (p, pl) => add(p, pl.n, -dot(sub(p, pl.p), pl.n));
const between = (a, b) => Math.acos(Math.min(1, Math.abs(dot(a, b)))) * 180 / Math.PI;

export function compare(one, two) {
  let a = shape(one), b = shape(two);
  if (!a || !b) return { rows: [], note: "Distance to a freeform curve isn't available. Pick a point, straight edge, circle, flat face or hole." };
  const order = { spot: 0, line: 1, plane: 2 };
  if (order[a.is] > order[b.is]) [a, b] = [b, a];
  const label = a.center && b.center ? "Center to center" : a.center || b.center ? "To center" : "Distance";
  const result = (from, to, name = label) => ({ rows: [[name, mm(dist(from, to))]], line: [from, to], label: mm(dist(from, to)) });
  // The gap between two round things side by side is the center distance less both radii.
  const gap = (r, d) => { if (a.r && b.r && d > a.r + b.r) r.rows.push(["Between the rims", mm(d - a.r - b.r)]); return r; };
  const angle = v => ({ rows: [["Angle", v < 0.05 ? deg(v) : `${deg(v)} (${deg(180 - v)})`]] });

  if (b.is === "spot") {
    const r = result(a.p, b.p), d = sub(b.p, a.p);
    if (a.axis && b.axis && between(a.axis, b.axis) < 0.5) {
      const flat = sub(d, add([0, 0, 0], unit(a.axis), dot(d, unit(a.axis))));
      if (dist(a.p, b.p) - len(flat) < 0.005) gap(r, len(flat));
    }
    r.rows.push(["X", mm(Math.abs(d[0]))], ["Y", mm(Math.abs(d[1]))], ["Z", mm(Math.abs(d[2]))]);
    return r;
  }
  if (a.is === "spot") return result(a.p, b.is === "line" ? foot(a.p, b) : drop(a.p, b));
  if (b.is === "line") {
    const v = between(a.d, b.d);
    if (v < 0.05) {
      const p = a.q ? add(a.p, a.d, dist(a.p, a.q) / 2) : a.p, to = add(b.p, b.d, dot(sub(p, b.p), b.d));
      return gap(result(p, to), dist(p, to));
    }
    const n = cross(a.d, b.d), w = sub(b.p, a.p), k = dot(n, n);
    const pa = add(a.p, a.d, dot(cross(w, b.d), n) / k), pb = add(b.p, b.d, dot(cross(w, a.d), n) / k);
    const r = angle(v); if (dist(pa, pb) > 0.005) r.rows.push(["Between the lines", mm(dist(pa, pb))]);
    return r;
  }
  if (a.is === "line") {
    const tilt = 90 - between(a.d, b.n);
    return tilt < 0.05 ? result(a.p, drop(a.p, b)) : angle(tilt);
  }
  const v = between(a.n, b.n);
  return v < 0.05 ? result(a.p, drop(a.p, b)) : angle(v);
}
