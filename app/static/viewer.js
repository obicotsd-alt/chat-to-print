// The 3D view: shows one version, and lets people pick points, edges and faces on it.
import * as THREE from "./vendor/three.module.js";
import { OrbitControls } from "./vendor/OrbitControls.js";

const COLORS = [0xff7a1a, 0x12a594], HOVER = 0x9b30ff;
const vec = p => new THREE.Vector3(...p);

export class Viewer {
  constructor(box, onPick) {
    this.box = box; this.onPick = onPick; this.filter = "all"; this.on = false; this.marks = []; this.model = null;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    box.prepend(this.renderer.domElement);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.5, 6000); this.camera.up.set(0, 0, 1); this.camera.position.set(160, -220, 160);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.addEventListener("change", () => this.draw());
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x9aa3b5, 2.1));
    const sun = new THREE.DirectionalLight(0xffffff, 1.7); sun.position.set(-0.5, 0.7, 1); this.camera.add(sun); this.scene.add(this.camera);
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    const grid = new THREE.GridHelper(256, 16, dark ? 0x5a6478 : 0xaab2c0, dark ? 0x343b49 : 0xd9dee7); grid.rotation.x = Math.PI / 2; grid.position.z = -0.05; this.scene.add(grid);
    // Everything about the model sits in a holder that puts it in the middle of the plate. Its own coordinates stay as Claude knows them.
    this.holder = new THREE.Group(); this.scene.add(this.holder); this.marksGroup = new THREE.Group(); this.hoverGroup = new THREE.Group(); this.holder.add(this.marksGroup, this.hoverGroup);
    this.tag = document.createElement("div"); this.tag.className = "dimension"; this.tag.hidden = true; box.append(this.tag);
    this.sizes = [0, 1, 2].map(() => { const s = document.createElement("div"); s.className = "extent"; s.hidden = true; box.append(s); return s; }); this.frameColor = dark ? 0xe8ecf4 : 0x3d4759;
    this.watch = new ResizeObserver(() => this.resize()); this.watch.observe(box); this.resize(); this.listen();
    // The browser can take 3D graphics away, for example after a graphics driver crash. It often gives them back.
    this.renderer.domElement.addEventListener("webglcontextlost", () => { this.lost = setTimeout(() => this.onLost?.(), 3000); });
    this.renderer.domElement.addEventListener("webglcontextrestored", () => { clearTimeout(this.lost); this.draw(); });
  }

  // Measuring also shows the box that the model fills, with its outside sizes.
  get measuring() { return this.on; }
  set measuring(on) { this.on = on; if (this.frame) this.frame.visible = on; this.draw(); }

  resize() {
    const w = this.box.clientWidth, h = this.box.clientHeight; if (!w || !h) return;
    this.renderer.setSize(w, h); this.camera.aspect = w / h; this.camera.updateProjectionMatrix(); this.draw();
  }

  draw() {
    if (this.queued) return; this.queued = true;
    requestAnimationFrame(() => { this.queued = false; this.renderer.render(this.scene, this.camera); this.placeTag(); this.placeSizes(); });
  }

  show(data, keepCamera) {
    if (this.solid) { this.holder.remove(this.solid, this.lines); this.solid.geometry.dispose(); this.lines.geometry.dispose(); this.unframe(); }
    this.model = data; this.clear(); this.hover(null);
    const pos = new Float32Array(data.positions), geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("normal", new THREE.BufferAttribute(this.normals(pos, data), 3));
    this.solid = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0x6f9fd8, roughness: 0.62, metalness: 0.05, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
    const seg = []; for (const e of data.edges) for (let i = 1; i < e.pts.length; i++) seg.push(...e.pts[i - 1], ...e.pts[i]);
    const lg = new THREE.BufferGeometry(); lg.setAttribute("position", new THREE.Float32BufferAttribute(seg, 3));
    this.lines = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: 0x1d2a40 }));
    // On a finely sculpted mesh only some of the creases are listed. Lines on those alone look like dirt, so the shading does the work.
    this.sculpted = data.stats?.kind === "mesh" && data.edges.length >= 20000; this.lines.visible = !this.sculpted;
    this.holder.add(this.solid, this.lines);
    // Corners to snap to: the ends of every edge, and the centers of circles.
    const seen = new Map(), put = (p, center) => seen.set(p.map(v => v.toFixed(3)).join(), { p, center });
    for (const e of data.edges) { if (!e.full) { put(e.pts[0]); put(e.pts[e.pts.length - 1]); } }
    for (const e of data.edges) if (e.type === "CIRCLE") { const k = e.center.map(v => v.toFixed(3)).join(); if (!seen.has(k)) put(e.center, true); }
    this.corners = [...seen.values()].slice(0, 20000);
    geo.computeBoundingBox(); const b = geo.boundingBox; this.holder.position.set(-(b.min.x + b.max.x) / 2, -(b.min.y + b.max.y) / 2, -b.min.z); this.holder.updateMatrixWorld(true);
    this.frame = new THREE.Box3Helper(b, this.frameColor); this.frame.visible = this.on; this.holder.add(this.frame);
    if (!keepCamera) this.fit(); this.draw();
  }

  reset() { if (this.solid) { this.holder.remove(this.solid, this.lines); this.solid = null; this.unframe(); } this.clear(); this.hover(null); }
  close() { this.watch.disconnect(); this.controls.dispose(); this.renderer.dispose(); this.renderer.domElement.remove(); this.tag.remove(); this.sizes.forEach(s => s.remove()); }
  unframe() { this.holder.remove(this.frame); this.frame.dispose(); this.frame = null; }

  // Smooth shading inside each face, sharp between faces.
  normals(pos, data) {
    const group = data.shade || data.triFace, out = new Float32Array(pos.length), sums = new Map(), keys = new Array(pos.length / 3);
    for (let t = 0; t < data.triFace.length; t++) {
      const i = t * 9, a = pos.subarray(i, i + 3), b = pos.subarray(i + 3, i + 6), c = pos.subarray(i + 6, i + 9);
      const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
      const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
      for (let k = 0; k < 3; k++) {
        const j = i + k * 3, key = `${group[t]}|${pos[j]}|${pos[j + 1]}|${pos[j + 2]}`; keys[t * 3 + k] = key;
        const s = sums.get(key); if (s) { s[0] += n[0]; s[1] += n[1]; s[2] += n[2]; } else sums.set(key, [...n]);
      }
    }
    keys.forEach((k, i) => { const s = sums.get(k), l = Math.hypot(...s) || 1; out.set([s[0] / l, s[1] / l, s[2] / l], i * 3); });
    return out;
  }

  fit(dir) {
    if (!this.solid) return;
    const box = this.solid.geometry.boundingBox, c = box.getCenter(new THREE.Vector3()).add(this.holder.position), r = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1);
    const d = dir ? vec(dir) : this.camera.position.clone().sub(this.controls.target).normalize();
    const angle = Math.min(this.camera.fov, 2 * Math.atan(Math.tan(this.camera.fov * Math.PI / 360) * this.camera.aspect) * 180 / Math.PI);
    this.controls.target.copy(c); this.camera.position.copy(c).addScaledVector(d.normalize(), r / Math.sin(angle * Math.PI / 360) * 1.08);
    this.controls.update(); this.draw();
  }

  listen() {
    const el = this.renderer.domElement; let down = null;
    el.addEventListener("pointerdown", e => { down = e.isPrimary ? [e.clientX, e.clientY] : null; at = null; this.hover(null); });
    // Before a click, light up what it would pick. Fingers can't hover. On a big model a look takes longer, so wait longer between them.
    let at = null, waiting = false, rest = 0;
    const look = () => { waiting = false; if (!at) return; const t = performance.now(); this.hover(this.measuring ? this.pick(...at) : null); rest = Math.min(300, (performance.now() - t) * 2); };
    el.addEventListener("pointermove", e => {
      if (e.pointerType === "touch" || e.buttons || !this.measuring) { at = null; return; }
      at = [e.clientX, e.clientY]; if (!waiting) { waiting = true; setTimeout(() => requestAnimationFrame(look), rest); }
    });
    el.addEventListener("pointerleave", () => { at = null; this.hover(null); });
    el.addEventListener("pointerup", e => {
      if (!down || !this.measuring || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return;
      down = null; const pick = this.pick(e.clientX, e.clientY, e.pointerType === "touch"); this.onPick(pick);
    });
  }

  placed(p) { return vec(p).add(this.holder.position); }   // where a point of the model is on the plate

  screen(p) {
    const v = this.placed(p).project(this.camera), w = this.box.clientWidth, h = this.box.clientHeight;
    return v.z > 1 ? null : [(v.x + 1) * w / 2, (1 - v.y) * h / 2];
  }

  cast(x, y) {
    const ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2(x / this.box.clientWidth * 2 - 1, 1 - y / this.box.clientHeight * 2), this.camera);
    return ray.intersectObject(this.solid, false)[0];
  }

  // True unless the model is in front of p.
  visible(p) {
    const s = this.screen(p); if (!s) return false;
    const hit = this.cast(...s), far = this.placed(p).distanceTo(this.camera.position);
    return !hit || hit.distance > far - Math.max(0.15, far * 0.002);
  }

  pick(clientX, clientY, touch) {
    if (!this.solid) return null;
    const r = this.box.getBoundingClientRect(), x = clientX - r.left, y = clientY - r.top, grow = touch ? 2 : 1, want = this.filter;
    if ((want === "all" && !this.sculpted) || want === "point") {   // nothing to snap to where the creases aren't shown
      const near = this.corners.map(c => ({ c, s: this.screen(c.p) })).filter(o => o.s).map(o => ({ ...o, d: Math.hypot(o.s[0] - x, o.s[1] - y) }))
        .filter(o => o.d < (want === "point" ? 24 : 9) * grow).sort((a, b) => a.d - b.d).slice(0, 12);
      // A circle's center floats in a hole, so nothing hides it; a corner has to be in view.
      for (const o of near) if (o.c.center ? want === "point" : this.visible(o.c.p)) return { kind: "point", p: o.c.p };
      if (want === "point") { const h = this.cast(x, y); return h ? { kind: "point", p: h.point.sub(this.holder.position).toArray() } : null; }
    }
    if ((want === "all" && !this.sculpted) || want === "edge") {
      const near = [];
      this.model.edges.forEach((e, i) => {
        let best = 1e9, spot = null, last = this.screen(e.pts[0]);
        for (let k = 1; k < e.pts.length; k++) {
          const s = this.screen(e.pts[k]);
          if (s && last) {
            const dx = s[0] - last[0], dy = s[1] - last[1], t = Math.min(1, Math.max(0, ((x - last[0]) * dx + (y - last[1]) * dy) / (dx * dx + dy * dy || 1)));
            const d = Math.hypot(last[0] + dx * t - x, last[1] + dy * t - y);
            if (d < best) { best = d; spot = e.pts[k - 1].map((v, j) => v + (e.pts[k][j] - v) * t); }
          }
          last = s;
        }
        if (best < (want === "edge" ? 20 : 7) * grow) near.push({ i, best, spot });
      });
      near.sort((a, b) => a.best - b.best);
      for (const o of near.slice(0, 12)) if (this.visible(o.spot)) return { kind: "edge", e: this.model.edges[o.i], i: o.i };
      if (want === "edge") return null;
    }
    const hit = this.cast(x, y); if (!hit) return null;
    const i = this.model.triFace[hit.faceIndex]; return { kind: "face", f: this.model.faces[i], i };
  }

  clear() { this.marks = []; this.marksGroup.clear(); this.tag.hidden = true; this.draw(); }

  size() { return this.camera.position.distanceTo(this.controls.target) * 0.0045; }
  paint(c) { return new THREE.MeshBasicMaterial({ color: c, depthTest: false, transparent: true }); }
  tube(pts, c, w) {
    const path = new THREE.CurvePath(); for (let i = 1; i < pts.length; i++) path.add(new THREE.LineCurve3(vec(pts[i - 1]), vec(pts[i])));
    return new THREE.Mesh(new THREE.TubeGeometry(path, Math.max(1, (pts.length - 1) * 2), w, 8), this.paint(c));
  }
  ball(p, c, w) { const b = new THREE.Mesh(new THREE.SphereGeometry(w, 16, 12), this.paint(c)); b.position.set(...p); return b; }

  // A picked point, edge or face, drawn over the model.
  drawn(k, c, opacity) {
    if (k.kind === "point") return this.ball(k.p, c, this.size() * 2);
    if (k.kind === "edge") return this.tube(k.e.pts, c, this.size());
    const src = this.model.positions, of = this.model.triFace, pts = new Float32Array(of.reduce((s, f) => s + (f === k.i ? 9 : 0), 0)); let at = 0;
    for (let t = 0; t < of.length; t++) if (of[t] === k.i) for (let j = 0; j < 9; j++) pts[at++] = src[t * 9 + j];
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pts, 3));
    return new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: c, transparent: true, opacity, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 }));
  }

  hover(pick) {
    const key = pick && (pick.kind === "point" ? pick.p.join() : pick.kind + pick.i); if (key === (this.hovered ?? null)) return;
    this.hovered = key; for (const m of this.hoverGroup.children) { m.geometry.dispose(); m.material.dispose(); }
    this.hoverGroup.clear(); if (pick) this.hoverGroup.add(this.drawn(pick, HOVER, 0.45));
    this.renderer.domElement.style.cursor = pick ? "pointer" : ""; this.draw();
  }

  mark(picks, line, label) {
    this.clear(); const size = this.size(); for (const s of this.sizes) s.classList.toggle("quiet", picks.length > 0);
    picks.forEach((k, i) => this.marksGroup.add(this.drawn(k, COLORS[i], 0.6)));
    if (line && vec(line[0]).distanceTo(vec(line[1])) > 0.01) {
      this.marksGroup.add(this.tube(line, 0xd6246e, size * 0.6), this.ball(line[0], 0xd6246e, size * 1.3), this.ball(line[1], 0xd6246e, size * 1.3));
      this.tagAt = line[0].map((v, i) => (v + line[1][i]) / 2); this.tag.textContent = label; this.tag.hidden = false;
    }
    this.draw();
  }

  // The sizes sit on the edges that meet at the corner nearest the eye. An edge seen end on has no room for one.
  placeSizes() {
    const shown = this.on && this.solid, b = shown && this.solid.geometry.boundingBox, axes = ["x", "y", "z"]; if (!shown) { for (const s of this.sizes) s.hidden = true; return; }
    const eye = this.camera.position.clone().sub(this.holder.position), near = {}, far = {};
    for (const a of axes) { const high = eye[a] > (b.min[a] + b.max[a]) / 2; near[a] = high ? b.max[a] : b.min[a]; far[a] = high ? b.min[a] : b.max[a]; }
    // Clear of the buttons, the panel and each other: along the nearest edge if there's room, else on one that runs beside it.
    const home = this.box.getBoundingClientRect(), taken = [...this.box.parentElement.querySelectorAll("#tools, #panel")].map(e => e.getBoundingClientRect()).filter(r => r.width).map(r => [r.left - home.left, r.top - home.top, r.right - home.left, r.bottom - home.top]);
    const free = ([x, y]) => x > 40 && y > 12 && x < home.width - 40 && y < home.height - 12 && !taken.some(r => x + 38 > r[0] && x - 38 < r[2] && y + 12 > r[1] && y - 12 < r[3]);
    this.sizes.forEach((s, i) => {
      const j = i ? 0 : 1; let first = null, spot = null;
      for (const [u, v] of [[near, near], [near, far], [far, near], [far, far]]) {
        const at = f => axes.map((a, n) => n === i ? near[a] + (far[a] - near[a]) * f : (n === j ? u : v)[a]), p = this.screen(at(0)), q = this.screen(at(1));
        if (!p || !q || Math.hypot(p[0] - q[0], p[1] - q[1]) < 36) continue;
        const spots = [0.5, 0.65, 0.35, 0.8, 0.2, 0.92, 0.08].map(f => this.screen(at(f))).filter(Boolean); first ??= spots[0]; spot = spots.find(free); if (spot) break;
      }
      spot ??= first; s.hidden = !spot; if (!spot) return; taken.push([spot[0] - 38, spot[1] - 12, spot[0] + 38, spot[1] + 12]);
      s.textContent = `${(b.max[axes[i]] - b.min[axes[i]]).toFixed(1)} mm`; s.style.transform = `translate(-50%, -50%) translate(${spot[0]}px, ${spot[1]}px)`;
    });
  }

  placeTag() {
    if (this.tag.hidden) return; const s = this.screen(this.tagAt);
    if (s) this.tag.style.transform = `translate(-50%, -50%) translate(${s[0]}px, ${s[1]}px)`;
  }
}

// Stands in when the browser has no 3D graphics: a picture of the model, and what to do about it.
export class Flat {
  constructor(box) {
    this.flat = true; this.measuring = false; this.solid = null;
    this.el = document.createElement("div"); this.el.id = "flat"; this.el.hidden = true; this.img = document.createElement("img"); this.img.alt = "The model from four sides";
    const p = document.createElement("p"); p.textContent = "This browser has turned off 3D graphics, so this is a picture. To rotate and measure, close the browser completely and open it again. You can still chat, slice and print.";
    this.el.append(p, this.img); box.append(this.el);
  }
  show(data, keep, picture) { this.img.src = picture; this.el.hidden = false; }
  reset() { this.el.hidden = true; }
  close() { this.el.remove(); }
  fit() {} mark() {} clear() {}
}
