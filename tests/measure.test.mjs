import test from "node:test";
import assert from "node:assert/strict";
import { compare, describe, readModel } from "../app/static/measure.js";

const point = (...p) => ({ kind: "point", p });
const edge = (a, b) => ({ kind: "edge", e: { type: "LINE", length: Math.hypot(...a.map((v, i) => v - b[i])), pts: [a, b] } });
const circle = (center, radius, axis = [0, 0, 1]) => ({ kind: "edge", e: { type: "CIRCLE", center, radius, axis, full: true, length: 6.283 * radius, pts: [] } });
const flat = (center, normal) => ({ kind: "face", f: { type: "PLANE", area: 1, center, normal } });
const hole = (axis_point, radius, axis = [0, 0, 1], center = axis_point) => ({ kind: "face", f: { type: "CYLINDER", hole: true, area: 1, center, radius, axis, axis_point } });
const get = (a, b, name) => { const one = Object.fromEntries(compare(a, b).rows), two = Object.fromEntries(compare(b, a).rows); assert.equal(one[name], two[name], "same either way round"); return one[name]; };

test("points", () => { assert.equal(get(point(0, 0, 0), point(3, 4, 0), "Distance"), "5.00 mm"); assert.equal(get(point(0, 0, 0), point(3, 4, 0), "Y"), "4.00 mm"); });
test("point to edge stops at its end", () => { assert.equal(get(point(0, 5, 0), edge([-1, 0, 0], [9, 0, 0]), "Distance"), "5.00 mm"); assert.equal(get(point(13, 4, 0), edge([0, 0, 0], [10, 0, 0]), "Distance"), "5.00 mm"); });
test("point to face", () => assert.equal(get(point(7, 7, 12), flat([0, 0, 10], [0, 0, 1]), "Distance"), "2.00 mm"));
test("facing walls", () => assert.equal(get(flat([44.12, 40, 0], [1, 0, 0]), flat([102.12, 60, 5], [-1, 0, 0]), "Distance"), "58.00 mm"));
test("angle between faces", () => assert.equal(get(flat([0, 0, 0], [0, 0, 1]), flat([0, 0, 0], [0, Math.SQRT1_2, Math.SQRT1_2]), "Angle"), "45.0° (135.0°)"));
test("holes, even if their axis point is far away", () => { const a = hole([-15, 0, 98], 5, [0, 0, -1], [-10, 0, 5]), b = hole([15, 0, 0], 5, [0, 0, 1], [20, 0, 5]); assert.equal(get(a, b, "Center to center"), "30.00 mm"); assert.equal(get(a, b, "Between the rims"), "20.00 mm"); });
test("circles on different levels have no rim gap", () => { const r = Object.fromEntries(compare(circle([0, 0, 0], 2), circle([0, 30, 5], 2)).rows); assert.equal(r["Between the rims"], undefined); });
test("hole to wall", () => assert.equal(get(hole([15, 0, 0], 5), flat([30, 0, 0], [1, 0, 0]), "To center"), "15.00 mm"));
test("crossing edges", () => { assert.equal(get(edge([0, 0, 0], [10, 0, 0]), edge([0, 0, 4], [0, 10, 4]), "Between the lines"), "4.00 mm"); assert.equal(get(edge([0, 0, 0], [10, 0, 0]), edge([0, 0, 4], [0, 10, 4]), "Angle"), "90.0° (90.0°)"); });
test("freeform faces explain themselves", () => assert.ok(compare(point(0, 0, 0), { kind: "face", f: { type: "BSPLINE" } }).note));
test("hole size", () => assert.equal(describe(hole([0, 0, 0], 2.5)).rows[0][1], "5.00 mm"));
test("a file with missing numbers still opens", () => {
  const m = readModel('{"positions":[0,0,0,1,0,0,0,1,0],"triFace":[0],"faces":[{"type":"CYLINDER","area":NaN,"radius":-Infinity,"center":[NaN,0,0]}],"edges":[{"type":"CIRCLE","length":NaN,"radius":NaN,"pts":[[0,0,0],[3,4,0]]},{"type":"LINE","length":1,"pts":[[0,0,0],[NaN,0,0]]}]}');
  assert.equal(m.edges.length, 1); assert.equal(describe({ kind: "edge", e: m.edges[0] }).rows[0][1], "5.00 mm"); assert.equal(describe({ kind: "face", f: m.faces[0] }).title, "Curved face");
});
test("an empty file is an error", () => assert.throws(() => readModel("{}"), /empty/));
