import { Flat, Viewer } from "./viewer.js";
import { compare, describe, readModel } from "./measure.js";

const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
let design = null, feed = null, viewer = null, shown = 0, picks = [], files = [], live = null, loading = 0;

async function api(path, options) {
  const r = await fetch(`/api/${path}`, options);
  if (r.status === 401) { showLogin(); throw new Error("Please sign in."); }
  if (r.ok && options?.text) return r.text();
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Something went wrong.");
  return body;
}
const post = (path, body, method = "POST") => api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// ---- Sign in
function showLogin() { feed?.close(); $("#app").hidden = true; $("#login").hidden = false; $("#password").focus(); }
$("#login").onsubmit = async e => {
  e.preventDefault(); $("#login-error").textContent = "";
  try { await post("login", { password: $("#password").value }); $("#password").value = ""; start(); } catch (err) { $("#login-error").textContent = err.message; }
};

async function start() {
  const list = await api("designs").catch(() => null); if (!list) return;
  $("#login").hidden = true; $("#app").hidden = false;
  startViewer();
  const id = location.hash.slice(1);
  open(list.some(d => d.id === id) ? id : list[0]?.id ?? (await post("designs", {})).id);
}

// ---- A design and its live feed
function open(id) {
  feed?.close(); design = null; shown = 0; files = []; history.replaceState(null, "", `#${id}`); drawChips(); $("#log").replaceChildren();
  feed = new EventSource(`/api/designs/${id}/events`);
  feed.onmessage = e => handle(JSON.parse(e.data));
  feed.onerror = () => { api("designs").catch(() => {}); };   // shows the sign-in page if that's why
}

function handle(m) {
  if (m.type === "state") {
    const same = design?.id === m.id; design = m; live = null; $("#name").textContent = m.name; cost(); drawAi(); drawVersions();
    $("#log").replaceChildren(); if (!m.chat.length) hello(); m.chat.forEach(add);
    busy(m.busy, m.live.status); if (m.live.text) stream(m.live.text);
    if (!m.versions.length) clearView(); else if (!same || !shown) show(m.versions.at(-1).n); else drawVersions();
    bottom(true);
  } else if (!design) return;
  else if (m.type === "item") { live?.remove(); live = null; $(".hello")?.remove(); design.chat.push(m.item); add(m.item); if (m.item.role === "user") { busy(true, "Thinking"); bottom(true); } else bottom(); }
  else if (m.type === "text") { stream(m.text); bottom(); }
  else if (m.type === "text_done") { live?.remove(); live = null; }
  else if (m.type === "status") busy(true, m.text);
  else if (m.type === "version") { design.versions.push(m.version); show(m.version.n); }
  else if (m.type === "cost") { design.cost = m.cost; cost(); }
  else if (m.type === "ai") { design.ai = m.ai; cost(); drawAi(); }
  else if (m.type === "plan") { design.plan = m.plan; cost(); }
  else if (m.type === "name") { design.name = m.name; $("#name").textContent = m.name; }
  else if (m.type === "done") { live?.remove(); live = null; busy(false); }
}
const clock = s => new Date(s * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
function cost() {
  const c = $("#cost"), used = Object.entries(design.plan?.used ?? {});
  if (design.ai.use === "local" || !design.ai.use) { c.textContent = c.title = ""; return; }
  if (design.ai.use === "api") { c.textContent = design.cost ? `About $${design.cost.toFixed(2)}` : ""; c.title = "Estimated cost of this design's chat with Claude"; return; }
  c.textContent = design.plan?.extra ? "Using paid extra usage" : used.length ? used.map(([k, [p]]) => `${k} limit ${p}% used`).join(", ") : "";
  c.title = used.map(([k, [, t]]) => t ? `${k} limit resets ${clock(t)}` : "").filter(Boolean).join("\n") || "Messages count toward your Claude plan's limits";
}

// ---- Which AI answers
function drawAi() {
  const a = design.ai, s = $("#ai"), item = (value, label, off) => { const o = new Option(label, value); o.disabled = !!off; return o; };
  s.replaceChildren(item("plan", a.plan ? "Claude plan" : "Claude plan (add a token in .env)", !a.plan), item("api", a.api ? "Claude API (paid by use)" : "Claude API (add a key in .env)", !a.api),
    item("local", a.local ? `Local: ${a.local.model}` : "Local AI (set up…)"), ...(a.local ? [item("settings", "Local AI settings…")] : []));
  if (!a.use) { const o = item("", "Choose an AI", true); o.hidden = true; s.prepend(o); }
  s.value = a.use ?? "";
}
$("#ai").onchange = async e => {
  const use = e.target.value; drawAi();   // shows the change once the server has made it
  if (use === "settings" || (use === "local" && !design.ai.local)) return localSettings();
  try { design.ai = await post("ai", { use }); cost(); drawAi(); } catch (err) { add({ role: "error", text: err.message }); bottom(true); }
};
let found = [];
function localSettings() {
  const f = $("#local-form"), l = design.ai.local; f.reset(); f.url.value = l?.url.replace(/\/v1$/, "") ?? ""; f.key.placeholder = l?.has_key ? "Saved" : ""; $("#found").hidden = true; $("#local-error").textContent = ""; $("#local").showModal();
  if (l) findModels();
}
async function findModels() {
  const f = $("#local-form"), b = $("#find"); b.disabled = true; b.textContent = "Looking…"; $("#local-error").textContent = ""; $("#found").hidden = true;
  try {
    const r = await post("ai/models", { url: f.url.value, key: f.key.value }); found = r.models; found.room = r.room;
    f.model.replaceChildren(...found.map(m => new Option(m.loaded ? `${m.id} (loaded)` : m.id, m.id))); if (found.some(m => m.id === design.ai.local?.model)) f.model.value = design.ai.local.model;
    $("#found").hidden = false; modelNote();
  } catch (err) { $("#local-error").textContent = err.message; }
  b.disabled = false; b.textContent = "Find models";
}
function modelNote() {
  const m = found.find(o => o.id === $("#local-form").model.value) ?? {}, notes = [];
  if (m.load_first) notes.push("This model isn't loaded. Load it in Unsloth first, or let Unsloth switch models by request in its API settings.");
  if (m.tools === false) notes.push("This model isn't made for tool use, which this app needs. Another one will work better.");
  if (m.room && m.room < found.room) notes.push(`It is loaded with room for ${m.room} tokens. Load it with at least ${found.room}, or it will lose track.`);
  if (m.pictures === false) notes.push("It can't see photos or check its own designs by eye.");
  $("#model-note").textContent = notes.join(" ");
}
$("#local-form").model.onchange = modelNote;
$("#local-form").url.oninput = $("#local-form").key.oninput = () => { $("#found").hidden = true; };
$("#local-form").onsubmit = e => { e.preventDefault(); findModels(); };
$("#use-local").onclick = async () => {
  const f = $("#local-form");
  try { design.ai = await post("ai/local", { url: f.url.value, key: f.key.value, model: f.model.value }); cost(); drawAi(); $("#local").close(); } catch (err) { $("#local-error").textContent = err.message; }
};

function busy(on, text) { $("#status").hidden = !on; $("#status-text").textContent = text || "Thinking"; $("#send").disabled = on; }

// ---- Chat
function hello() { $("#log").append(el("p", "hello", "Describe a part, with any sizes that matter. You can add a photo with a measurement in it, or a 3D model (3MF, STL, STEP and others) to change, copy or fit something to.")); }
function bottom(force) { const l = $("#log"); if (force || l.scrollHeight - l.scrollTop - l.clientHeight < 200) l.scrollTop = l.scrollHeight; }

// Just enough formatting for replies: paragraphs, lists, bold. Built from text nodes, so nothing in a reply runs as HTML.
function format(box, text) {
  const inline = (p, s) => s.split(/(\*\*[^*]+\*\*|`[^`]+`)/).forEach(t => p.append(t.startsWith("**") && t.length > 4 ? el("strong", "", t.slice(2, -2)) : t.startsWith("`") && t.length > 2 ? el("code", "", t.slice(1, -1)) : t));
  box.replaceChildren(); let list = null, para = null;
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*([-*•]|\d+[.)])\s+(.*)/);
    if (item) { const tag = /\d/.test(item[1]) ? "ol" : "ul"; if (list?.localName !== tag) box.append(list = el(tag)); const li = el("li"); inline(li, item[2]); list.append(li); para = null; }
    else if (!line.trim()) para = list = null;
    else { list = null; if (para) para.append(el("br")); else box.append(para = el("p")); inline(para, line.replace(/^#+\s*/, "")); }
  }
}
function add(item) {
  let e;
  if (item.role === "user") {
    e = el("div", "me"); for (const p of item.photos) { const i = el("img"); i.src = `/api/designs/${design.id}/photos/${p}`; i.alt = "Attached photo"; i.onload = () => bottom(); e.append(i); }
    for (const m of item.models) e.append(el("small", "", m)); if (item.selection.length) e.append(el("small", "", `With ${item.selection.length === 1 ? "1 selected spot" : "2 selected spots"}`)); e.append(item.text);
  } else if (item.role === "build") { e = el("button", "build", `Version ${item.n}: ${item.text}`); e.onclick = () => show(item.n); }
  else if (item.role === "error") e = el("p", "error", item.text + (item.resets ? ` It resets ${clock(item.resets)}.` : ""));
  else { e = el("div", "claude"); format(e, item.text); }
  $("#log").append(e);
}
function stream(t) { if (!live) { live = el("div", "claude"); live.raw = ""; $("#log").append(live); } live.raw += t; format(live, live.raw); }

function drawChips() {
  const c = $("#chips"); c.replaceChildren();
  const chip = (text, off) => { const s = el("span", "", text), b = el("button", "", "×"); b.type = "button"; b.setAttribute("aria-label", `Remove ${text}`); b.onclick = off; s.append(b); c.append(s); };
  files.forEach((f, i) => chip(f.name, () => { files.splice(i, 1); drawChips(); }));
  picks.forEach((p, i) => chip(describe(p).title, () => { picks.splice(i, 1); drawPicks(); }));
}
const addFiles = list => { files = [...files, ...list].slice(0, 8); drawChips(); };
$("#file").onchange = e => { addFiles(e.target.files); e.target.value = ""; };
addEventListener("paste", e => { if (e.clipboardData.files.length) addFiles(e.clipboardData.files); });
addEventListener("dragover", e => e.preventDefault());
addEventListener("drop", e => { e.preventDefault(); if (design) addFiles(e.dataTransfer.files); });

const box = $("#text"), grow = () => { box.style.height = "auto"; box.style.height = `${box.scrollHeight + 2}px`; };
box.oninput = grow;
box.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); $("#composer").requestSubmit(); } };
$("#composer").onsubmit = async e => {
  e.preventDefault(); const text = box.value.trim(); if (!design || $("#send").disabled || (!text && !files.length)) return;
  const form = new FormData(); form.append("text", text); files.forEach(f => form.append("files", f));
  form.append("context", JSON.stringify({ version: shown || null, selection: picks.map(p => describe(p).text) }));
  $("#send").disabled = true;
  try { await api(`designs/${design.id}/message`, { method: "POST", body: form }); box.value = ""; grow(); files = []; picks = []; drawPicks(); }
  catch (err) { busy(false); add({ role: "error", text: err.message }); bottom(true); }
};
$("#stop").onclick = () => post(`designs/${design.id}/stop`, {});

// ---- Versions and the viewer
function useViewer(v) { viewer?.close(); viewer = window.viewer = v; $("#measure").setAttribute("aria-pressed", false); }
function startViewer() {
  if (viewer && !viewer.flat) return;
  try {
    const v = new Viewer($("#stage"), picked); useViewer(v);
    v.onLost = () => { if (viewer !== v) return; useViewer(new Flat($("#stage"))); if (design && shown) show(shown); };
  } catch (err) { console.warn("No 3D graphics:", err.message); if (!viewer) useViewer(new Flat($("#stage"))); }
}
function drawVersions() {
  $("#versions").replaceChildren(...design.versions.map(v => {
    const b = el("button"), i = el("img"), t = el("div"); i.src = `/api/designs/${design.id}/v/${v.n}/thumb.png`; i.alt = "";
    t.append(el("b", "", `Version ${v.n}`), el("span", "", v.summary)); b.title = v.summary; b.append(i, t); b.setAttribute("aria-pressed", v.n === shown); b.onclick = () => show(v.n); return b;
  }));
  $("#versions [aria-pressed=true]")?.scrollIntoView({ block: "nearest", inline: "nearest" }); $("#slice").disabled = !shown;
}
function clearView() { shown = 0; $("#empty").hidden = false; $("#tools").hidden = $("#panel").hidden = $("#info").hidden = $("#floating").hidden = true; picks = []; viewer.reset(); drawVersions(); }
async function show(n) {
  const keep = shown > 0, id = design.id, turn = ++loading; shown = n; drawVersions();
  let data; try { data = readModel(await api(`designs/${id}/v/${n}/view.json`, { text: true })); }
  catch (err) { console.error(err); if (turn === loading && design?.id === id) { add({ role: "error", text: `Version ${n} couldn't be shown: ${err.message}` }); bottom(true); } return; }
  if (turn !== loading || design?.id !== id) return;   // something newer was opened meanwhile
  if (viewer.flat) startViewer();   // 3D graphics may be back by now
  $("#empty").hidden = true; $("#info").hidden = false; $("#tools").hidden = !!viewer.flat; $("#panel").hidden = !viewer.measuring; picks = [];
  viewer.show(data, keep && !!viewer.solid, `/api/designs/${id}/v/${n}/preview.png`); drawPicks();
  const s = data.stats; $("#size").textContent = `${s.size.map(v => v.toFixed(1)).join(" × ")} mm${s.fits_bed ? "" : ", too big for the printer"}${s.watertight ? "" : ", has gaps in its surface"}`;
  const up = s.floating?.length || 0; $("#floating").hidden = !up; $("#floating").textContent = floats(up);
}
document.querySelectorAll("[data-view]").forEach(b => { b.onclick = () => viewer.fit(b.dataset.view.split(",").map(Number)); });

$("#measure").onclick = () => { viewer.measuring = !viewer.measuring; $("#measure").setAttribute("aria-pressed", viewer.measuring); $("#panel").hidden = !viewer.measuring; if (!viewer.measuring) { picks = []; } drawPicks(); };
document.querySelectorAll("[data-filter]").forEach(b => { b.onclick = () => { viewer.filter = b.dataset.filter; document.querySelectorAll("[data-filter]").forEach(o => o.setAttribute("aria-pressed", o === b)); }; });
function picked(p) { if (!p) picks = []; else picks = picks.length === 2 ? [p] : [...picks, p]; drawPicks(); }
function drawPicks() {
  const out = $("#readout"); out.replaceChildren(); drawChips();
  const table = (rows, main) => { const d = el("dl"); rows.forEach(([k, v], i) => d.append(el("dt", main && !i ? "main" : "", k), el("dd", main && !i ? "main" : "", v))); return d; };
  const c = picks.length === 2 ? compare(...picks) : null;
  if (c?.rows.length) out.append(table(c.rows, true)); if (c?.note) out.append(el("p", "", c.note));
  picks.forEach((p, i) => { const d = describe(p), h = el("h3"), dot = el("i"); dot.style.background = ["#ff7a1a", "#12a594"][i]; h.append(dot, d.title); out.append(h, table(d.rows)); });
  if (!picks.length) out.append(el("p", "", "Tap a face, edge or corner. Tap a second one for the distance or angle between them."));
  else if (picks.length === 1) out.append(el("p", "", "Tap another to measure between them, or just say in the chat what to change here."));
  viewer.mark(picks, c?.line, c?.label);
}
addEventListener("keydown", e => { if (e.key === "Escape" && picks.length && !document.querySelector("dialog[open]")) { picks = []; drawPicks(); } });

const floats = n => n ? `${n === 1 ? "A piece floats" : `${n} pieces float`} in mid-air, so this won't print properly. Ask in the chat to put ${n === 1 ? "it" : "them"} on the bed.` : "";

// ---- Designs
async function listDesigns() {
  const list = await api("designs");
  $("#design-list").replaceChildren(...list.map(d => {
    const li = el("li"), b = el("button", "open", d.name), x = el("button", "", "Delete"); b.append(el("small", "", `${d.versions} version${d.versions === 1 ? "" : "s"}, ${new Date(d.updated * 1000).toLocaleDateString()}`));
    b.onclick = () => { $("#designs").close(); open(d.id); };
    x.onclick = async () => {
      if (!confirm(`Delete "${d.name}" and all its versions? This can't be undone.`)) return;
      try { await api(`designs/${d.id}`, { method: "DELETE" }); } catch (err) { alert(err.message); return; }
      li.remove(); if (design?.id === d.id) { history.replaceState(null, "", "#"); start(); }
    };
    li.append(b, x); return li;
  }));
}
$("#open-designs").onclick = async () => { $("#backup-note").textContent = ""; await listDesigns(); $("#designs").showModal(); };
$("#new").onclick = async () => { const d = await post("designs", {}); $("#designs").close(); open(d.id); $("#text").focus(); };
$("#backup").onchange = async e => {
  const file = e.target.files[0], note = $("#backup-note"); if (!file) return; e.target.value = ""; e.target.disabled = true; note.className = ""; note.textContent = "Restoring…";
  try {
    const r = await api("restore", { method: "POST", body: file }), n = k => `${k} design${k === 1 ? "" : "s"}`;
    await listDesigns(); note.textContent = `${r.added ? `Restored ${n(r.added)}.` : "Nothing to restore."}${r.kept ? ` ${n(r.kept)} already here ${r.kept === 1 ? "was" : "were"} left alone.` : ""}`;
  } catch (err) { note.className = "error"; note.textContent = err.message; }
  e.target.disabled = false;
};
document.querySelectorAll("[data-close]").forEach(b => { b.onclick = () => b.closest("dialog").close(); });

// ---- Take a version to a CAD program, and bring it back
let editing = null;
function openCad() {
  const v = design.versions.find(v => v.n === shown), at = `/api/designs/${design.id}`; if (!v) return; editing = { id: design.id, n: v.n };
  $("#cad-title").textContent = `Download version ${v.n}`; $("#cad-step").hidden = !v.step; $("#cad-mesh").hidden = v.step; $("#edited-error").textContent = "";
  $("#get-step").href = `${at}/v/${v.n}/model.step`; $("#get-stl").href = `${at}/v/${v.n}/model.stl`; $("#get-all").href = `${at}/cad/${v.n}`; $("#cad").showModal();
}
$("#download").onclick = openCad;
$("#edit-first").onclick = () => { $("#slicer").close(); openCad(); };
$("#edited").onchange = async e => {
  const file = e.target.files[0], f = new FormData(); if (!file) return; f.append("version", editing.n); f.append("file", file); e.target.value = "";
  e.target.disabled = true; $("#edited-label").textContent = "Sending…"; $("#edited-error").textContent = "";
  try { await api(`designs/${editing.id}/edited`, { method: "POST", body: f }); $("#cad").close(); } catch (err) { $("#edited-error").textContent = err.message; }
  e.target.disabled = false; $("#edited-label").textContent = "Add your edited file";
};

// ---- Slice and print
let options = null, slicing = null;
$("#slice").onclick = async () => {
  slicing = { id: design.id, n: shown }; $("#slice-title").textContent = `Print version ${shown}`; $("#sliced").replaceChildren(); $("#advice").textContent = ""; $("#slicer").showModal();
  const s = design.versions.find(v => v.n === shown).stats;
  try {
    if (!options) {
      options = await api("options");
      for (const [k, list] of [["filament", options.filament], ["process", options.process], ["plate", options.plates]]) $(`#slice-form [name=${k}]`).replaceChildren(...list.map(n => { const o = new Option(n.replace(/ @.*/, ""), n); o.selected = n === options.default[k]; return o; }));
    }
    $("#advice").textContent = s.floating?.length ? floats(s.floating.length) : s.steep_overhang_mm2 > 20 ? "This model has steep overhangs. Unless they are short bridges, add supports." : "";
  } catch (err) { $("#advice").textContent = err.message; }
};
$("#slice-form").onchange = () => $("#sliced").replaceChildren();
$("#slice-form").onsubmit = async e => {
  e.preventDefault(); const f = new FormData(e.target), o = Object.fromEntries(f), out = $("#sliced"), go = $("#go"); o.supports = f.has("supports"); go.disabled = true; go.textContent = "Slicing…"; out.replaceChildren();
  try {
    const r = await post(`designs/${slicing.id}/slice`, { version: slicing.n, options: o }), url = location.origin + r.url, h = Math.floor(r.seconds / 3600), m = Math.round(r.seconds % 3600 / 60);
    out.append(el("strong", "", `${h ? `${h} h ` : ""}${m} min, ${r.grams} g`)); if (r.plates > 1) out.append(el("p", "", `Needs ${r.plates} plates, printed one after another.`)); r.warnings.forEach(w => out.append(el("p", "error", w)));
    const link = (text, href, main) => { const a = el("a", main ? "button primary" : "button", text); a.href = href; return a; };
    const save = main => { const a = link("Download the sliced file", r.url, main); a.download = ""; return a; };
    // Bambu Studio listens for these links. On a Mac it uses a different name for them.
    const phone = /Android|iPhone|iPad/.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.platform));
    const studio = /Mac/.test(navigator.platform) ? `bambustudioopen://${encodeURIComponent(url)}` : `bambustudio://open?file=${encodeURIComponent(url)}`;
    if (phone) out.append(save(true), el("small", "", "Bambu Studio runs on a computer. Open this page there to print, or send the file to it."));
    else out.append(link("Print: open in Bambu Studio", studio, true), save(), el("small", "", "Your browser may ask to open Bambu Studio: allow it. Bambu Studio then says the file isn't from a trusted site, because it comes from your own server. Choose Yes, then press Print plate."),
      el("small", "", /Win/.test(navigator.platform) ? "If nothing opens, Bambu Studio's Windows installer hasn't been run on this computer (the zip version doesn't set up these links). Run it once, or download the file and open it in Bambu Studio." : "If nothing opens, download the file and open it in Bambu Studio."),
      el("small", "", "If it stays on Importing Model, finish Bambu Studio's first-time setup, including its network plug-in, and try again."));
  } catch (err) { out.append(el("p", "error", err.message)); }
  go.disabled = false; go.textContent = "Slice";
};

start();
