import { Flat, Viewer } from "./viewer.js";
import { compare, describe, readModel } from "./measure.js";

const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
let ai = {}, design = null, feed = null, viewer = null, shown = 0, picks = [], files = [], live = null, loading = 0;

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
  await route(list);
  openPrinters(true);   // only if nobody has chosen any yet
}

// ---- The address says what is on the page: /#id is a design, and without one it's the home page
async function route(list) {
  const id = location.hash.slice(1); if (id && id === design?.id) return;
  if (!id) return home();
  list ??= await api("designs").catch(() => null); if (!list || location.hash.slice(1) !== id) return;
  if (list.some(d => d.id === id)) open(id); else home();
}
addEventListener("popstate", () => { if (!$("#app").hidden) route(); });
function page(name) { for (const d of document.querySelectorAll("dialog[open]")) d.close(); $("#app").dataset.page = name; $("#home").hidden = name !== "home"; $("main").hidden = name === "home"; }
async function home() {
  feed?.close(); feed = design = null; shown = 0; rewriting = null; chosen.clear(); $("#delete-note").hidden = true; if (location.hash) history.pushState(null, "", location.pathname);
  $("#name").textContent = document.title = "Chat to Print"; $("#cost").textContent = $("#cost").title = $("#backup-note").textContent = ""; page("home"); await refreshHome();
}
async function refreshHome() {
  try { const [, a, p] = await Promise.all([listDesigns(), api("ai"), api("printers").catch(() => null)]); if (design) return; ai = a; drawAi(); drawSettings(p); }
  catch (err) { if ($("#login").hidden) { $("#no-designs").hidden = false; $("#no-designs").textContent = `Your designs couldn't be loaded: ${err.message}`; } }
}
function drawSettings(p) {
  const all = p?.chosen.map(c => readable(c.name)) ?? []; $("#my-printers").textContent = !p ? "" : all.length ? all.join(", ") : "None chosen yet.";
  $("#my-ai").textContent = { plan: "Using your Claude plan.", api: "Using the Claude API, paid by use.", local: `Using ${ai.local?.model} on your network.` }[ai.use] ?? "None chosen yet."; $("#my-ai").append(" Switch at the top of the page."); $("#open-local").textContent = ai.local ? "Local AI settings" : "Set up a local AI";
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("#app").hidden && !$("#home").hidden) refreshHome(); });

// ---- A design and its live feed
function open(id) {
  feed?.close(); design = null; shown = 0; files = []; picks = []; if (location.hash !== `#${id}`) history.pushState(null, "", `#${id}`); page("design"); $("#name").textContent = ""; busy(false); drawChips(); $("#log").replaceChildren();
  feed = new EventSource(`/api/designs/${id}/events`);
  feed.onmessage = e => handle(JSON.parse(e.data));
  feed.onerror = () => { api("designs").catch(() => {}); };   // shows the sign-in page if that's why
}

function handle(m) {
  if (m.type === "state") {
    const same = design?.id === m.id; design = m; ai = m.ai; live = null; $("#name").textContent = document.title = m.name; $("#sculpt").checked = m.sculpt; cost(); drawAi(); drawVersions();
    $("#log").replaceChildren(); if (!m.chat.length) hello(); m.chat.forEach(add);
    if (rewriting) { const e = rewriting; if (same && m.chat[e.at]?.text === e.was) rewrite(e.at, $("#log").children[e.at]); else rewriting = null; }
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
  else if (m.type === "ai") { ai = m.ai; cost(); drawAi(); }
  else if (m.type === "printer") { design.printer = m.printer; drawSize(); }
  else if (m.type === "plan") { design.plan = m.plan; cost(); }
  else if (m.type === "sculpt") { design.sculpt = m.on; $("#sculpt").checked = m.on; }
  else if (m.type === "name") { design.name = m.name; $("#name").textContent = document.title = m.name; }
  else if (m.type === "done") { live?.remove(); live = null; busy(false); }
}
const clock = s => new Date(s * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
function cost() {
  if (!design) return; const c = $("#cost"), used = Object.entries(design.plan?.used ?? {});
  if (ai.use === "local" || !ai.use) { c.textContent = c.title = ""; return; }
  if (ai.use === "api") { c.textContent = design.cost ? `About $${design.cost.toFixed(2)}` : ""; c.title = "Estimated cost of this design's chat with Claude"; return; }
  c.textContent = design.plan?.extra ? "Using paid extra usage" : used.length > 1 ? `Used: ${used.map(([k, [p]]) => `${k} ${p}%`).join(", ")}` : used.map(([k, [p]]) => `${k} limit ${p}% used`).join("");
  c.title = used.map(([k, [, t]]) => t ? `${k} limit resets ${clock(t)}` : "").filter(Boolean).join("\n") || "Messages count toward your Claude plan's limits";
}

// ---- Which AI answers
function drawAi() {
  const a = ai, s = $("#ai"), item = (value, label, off) => { const o = new Option(label, value); o.disabled = !!off; return o; };
  s.replaceChildren(item("plan", a.plan ? "Claude plan" : "Claude plan (add a token in .env)", !a.plan), item("api", a.api ? "Claude API (paid by use)" : "Claude API (add a key in .env)", !a.api),
    item("local", a.local ? `Local: ${a.local.model}` : "Local AI (set up…)"), ...(a.local ? [item("settings", "Local AI settings…")] : []));
  if (!a.use) { const o = item("", "Choose an AI", true); o.hidden = true; s.prepend(o); }
  s.value = a.use ?? "";
}
$("#ai").onchange = async e => {
  const use = e.target.value; drawAi();   // shows the change once the server has made it
  if (use === "settings" || (use === "local" && !ai.local)) return localSettings();
  try { ai = await post("ai", { use }); cost(); drawAi(); if (!design) refreshHome(); } catch (err) { if (!design) return alert(err.message); add({ role: "error", text: err.message }); bottom(true); }
};
let found = [];
function localSettings() {
  const f = $("#local-form"), l = ai.local; f.reset(); f.url.value = l?.url.replace(/\/v1$/, "") ?? ""; f.key.placeholder = l?.has_key ? "Saved" : ""; $("#found").hidden = true; $("#local-error").textContent = ""; $("#local").showModal();
  if (l) findModels();
}
async function findModels() {
  const f = $("#local-form"), b = $("#find"); b.disabled = true; b.textContent = "Looking…"; $("#local-error").textContent = ""; $("#found").hidden = true;
  try {
    const r = await post("ai/models", { url: f.url.value, key: f.key.value }); found = r.models; found.room = r.room;
    f.model.replaceChildren(...found.map(m => new Option(m.loaded ? `${m.id} (loaded)` : m.id, m.id))); if (found.some(m => m.id === ai.local?.model)) f.model.value = ai.local.model;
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
  try { ai = await post("ai/local", { url: f.url.value, key: f.key.value, model: f.model.value }); cost(); drawAi(); $("#local").close(); if (!design) refreshHome(); } catch (err) { $("#local-error").textContent = err.message; }
};

/** The icon beside the name: blue while thinking, green while drawing, a check mark when there's nothing left to do. */
function mood(on, text) {
  const last = design?.chat.at(-1), failed = last?.role === "error" && last.text !== "Stopped.", m = $("#mood");
  const [kind, label] = !on ? (failed ? ["problem", "Something went wrong"] : ["done", design?.versions.length ? "Done" : "Ready"]) : [/^(Draw|Build|Check|Open)/.test(text || "") ? "draw" : "think", text || "Thinking"];
  m.dataset.mood = kind; m.title = label; m.setAttribute("aria-label", label);
}
function busy(on, text) { mood(on, text); $("#status").hidden = !on; $("#status-text").textContent = text || "Thinking"; $("#send").disabled = $("#send").hidden = on; $("#stop").hidden = !on; $("#stop").disabled = false; }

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
    const at = design.chat.indexOf(item), wrap = el("div", "mine"), b = el("button", "edit", "Edit"); b.setAttribute("aria-label", `Edit your message: ${item.text.slice(0, 60)}`); b.onclick = () => rewrite(at, wrap); wrap.append(e, b); e = wrap;
  } else if (item.role === "build") { e = el("button", "build", `Version ${item.n}: ${item.text}`); e.onclick = () => show(item.n); }
  else if (item.role === "error") e = el("p", "error", item.text + (item.resets ? ` It resets ${clock(item.resets)}.` : ""));
  else { e = el("div", "claude"); format(e, item.text); }
  $("#log").append(e);
}
// Rewriting a message: what followed it in the chat goes and Claude answers again. Versions stay.
let rewriting = null;   // {at, text}, so that a reconnect doesn't lose what was typed
function rewrite(at, wrap) {
  const item = design.chat[at], f = el("form", "rewrite"), t = el("textarea"), note = el("small"), row = el("div", "pair"), off = el("button", "", "Cancel"), ok = el("button", "primary", "Send");
  $(".rewrite [type=button]")?.click(); rewriting = { at, was: item.text, text: rewriting?.text ?? item.text }; t.value = rewriting.text; t.setAttribute("aria-label", "Your message"); off.type = "button";
  const size = () => { t.style.height = "auto"; t.style.height = `${t.scrollHeight + 2}px`; }, later = design.chat.slice(at + 1);
  note.textContent = later.some(i => i.role === "user") ? "The messages after this one will be removed. Your versions stay." : later.some(i => i.role === "build") ? "Claude will answer again. Your versions stay." : "";
  t.oninput = () => { rewriting.text = t.value; size(); }; off.onclick = () => { rewriting = null; f.replaceWith(wrap); };
  t.onkeydown = e => { if (e.key === "Escape") { e.preventDefault(); off.click(); $("#log").contains(wrap) && wrap.querySelector(".edit").focus(); } else if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); f.requestSubmit(); } };
  f.onsubmit = async e => {
    e.preventDefault(); if (!t.value.trim() && !item.photos.length && !item.models.length) return;
    const form = new FormData(), draft = rewriting; form.append("text", t.value.trim()); form.append("edit", at); ok.disabled = true; await switching; rewriting = null;
    try { await api(`designs/${design.id}/message`, { method: "POST", body: form }); }
    catch (err) { if (f.isConnected) rewriting = draft; ok.disabled = false; note.textContent = err.message; note.className = "error"; }
  };
  row.append(off, ok); f.append(t, note, row); wrap.replaceWith(f); size(); t.focus(); t.setSelectionRange(t.value.length, t.value.length);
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

// ---- The divider between the chat and the model: side by side it sets the chat's width, one above the other the model's height.
{
  const line = $("#divider"), stacked = matchMedia("(max-width: 800px)"), root = document.documentElement.style, names = { wide: "--chat-wide", tall: "--view-tall" };
  const kept = () => { try { return JSON.parse(localStorage.getItem("layout")) || {}; } catch { return {}; } }, keep = l => { try { localStorage.setItem("layout", JSON.stringify(l)); } catch { /* private browsing */ } };
  const key = () => stacked.matches ? "tall" : "wide", now = () => stacked.matches ? 100 * $("#view").offsetHeight / $("main").offsetHeight : $("#chat").offsetWidth;
  const set = v => { const k = key(), [lo, hi] = k === "tall" ? [30, 78] : [280, $("main").offsetWidth - 300]; v = Math.min(hi, Math.max(lo, v)); root.setProperty(names[k], v + (k === "tall" ? "%" : "px")); keep({ ...kept(), [k]: v }); said(); };
  const said = () => { line.setAttribute("aria-orientation", stacked.matches ? "horizontal" : "vertical"); line.setAttribute("aria-valuenow", Math.round(stacked.matches ? now() : 100 * now() / ($("main").offsetWidth || 1))); };
  const { wide, tall } = kept(); if (wide > 0) root.setProperty(names.wide, `${+wide}px`); if (tall > 0) root.setProperty(names.tall, `${+tall}%`);
  let off = 0;
  line.onpointerdown = e => { if (e.button) return; e.preventDefault(); line.setPointerCapture(e.pointerId); line.classList.add("held"); const r = line.getBoundingClientRect(); off = stacked.matches ? e.clientY - r.top - r.height / 2 : e.clientX - r.left - r.width / 2; };
  line.onpointermove = e => { if (!line.classList.contains("held")) return; const r = $("main").getBoundingClientRect(); set(stacked.matches ? 100 * (e.clientY - off - r.top) / r.height : e.clientX - off - r.left); };
  line.onlostpointercapture = () => line.classList.remove("held");
  line.ondblclick = () => { root.removeProperty(names[key()]); const l = kept(); delete l[key()]; keep(l); said(); };
  line.onkeydown = e => { const d = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]; if (d) { e.preventDefault(); set(now() + d * (stacked.matches ? 3 : 24)); } };
  stacked.onchange = said; said();
}

// ---- The Sculpted switch. Its explanation opens on hover, and by a tap where there is no mouse.
let switching = Promise.resolve();
$("#sculpt").onchange = e => {
  const on = e.target.checked, id = design.id;
  switching = post(`designs/${id}/sculpt`, { on }).catch(err => { if (design?.id === id) { e.target.checked = !on; add({ role: "error", text: err.message }); bottom(true); } });
};
const why = $("#sculpt-help"), whyBox = $("#mode");
why.addEventListener("beforetoggle", e => { if (e.newState === "open") { const r = whyBox.getBoundingClientRect(); why.style.left = `${r.left + 8}px`; why.style.bottom = `${innerHeight - r.top + 4}px`; why.style.maxWidth = `${Math.min(320, innerWidth - r.left - 16)}px`; } });
whyBox.onpointerenter = e => { if (e.pointerType === "mouse" && !why.matches(":popover-open")) why.showPopover(); };
whyBox.onpointerleave = e => { if (e.pointerType === "mouse" && why.matches(":popover-open")) why.hidePopover(); };

const box = $("#text"), grow = () => { box.style.height = "auto"; box.style.height = `${box.scrollHeight + 2}px`; };
box.oninput = grow;
box.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); $("#composer").requestSubmit(); } };
$("#composer").onsubmit = async e => {
  e.preventDefault(); const text = box.value.trim(); if (!design || $("#send").disabled || (!text && !files.length)) return;
  const form = new FormData(); form.append("text", text); files.forEach(f => form.append("files", f));
  form.append("context", JSON.stringify({ version: shown || null, selection: picks.map(p => describe(p).text) }));
  $("#send").disabled = true; await switching;
  try { await api(`designs/${design.id}/message`, { method: "POST", body: form }); box.value = ""; grow(); files = []; picks = []; drawPicks(); }
  catch (err) { busy(false); add({ role: "error", text: err.message }); bottom(true); }
};
$("#stop").onclick = e => { e.target.disabled = true; post(`designs/${design.id}/stop`, {}).catch(() => { e.target.disabled = false; }); };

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
  drawSize();
}
function fits([x, y, z]) { const [a, b, up] = design.printer.space; return z <= up && ((x <= a && y <= b) || (x <= b && y <= a)); }
function drawSize() {
  const s = design.versions.find(v => v.n === shown)?.stats; if (!s) return;
  $("#size").textContent = `${s.size.map(v => v.toFixed(1)).join(" × ")} mm${fits(s.size) ? "" : ", too big for the printer"}${s.watertight ? "" : ", has gaps in its surface"}`;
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
const size = b => b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;
let saved = [], chosen = new Set();   // what the home page lists, and the ids of the ticked ones
async function listDesigns() {
  saved = (await api("designs")).filter(d => !d.empty); chosen = new Set(saved.map(d => d.id).filter(id => chosen.has(id)));
  $("#no-designs").hidden = !!saved.length; $("#no-designs").textContent = "Nothing here yet. Press New design, then describe a part in your own words.";
  $("#design-list").replaceChildren(...saved.map(d => {
    const li = el("li"), b = el("button", "open"), x = el("button", "", "Delete"), pick = el("label", "pick"), tick = el("input");
    b.append(el("span", "", d.name), el("small", "", `${d.versions} version${d.versions === 1 ? "" : "s"}, ${new Date(d.updated * 1000).toLocaleDateString()}`), el("small", "room", size(d.bytes)));
    if (d.versions) { const i = el("img"); i.src = `/api/designs/${d.id}/v/${d.versions}/thumb.png`; i.alt = ""; i.loading = "lazy"; b.prepend(i); } else b.prepend(el("i"));
    tick.type = "checkbox"; tick.value = d.id; tick.setAttribute("aria-label", `Select ${d.name}`); tick.onchange = () => { chosen[tick.checked ? "add" : "delete"](d.id); drawChosen(); }; pick.append(tick);
    b.onclick = () => { if (chosen.size) tick.click(); else open(d.id); };   // once some are ticked, a tap anywhere on a card ticks it
    x.onclick = () => remove([d]);
    li.append(b, pick, x); return li;
  }));
  drawChosen();
}
function drawChosen() {
  const them = saved.filter(d => chosen.has(d.id)); $("#chosen").hidden = !them.length; $("#home").classList.toggle("choosing", !!them.length);
  $("#chosen-text").textContent = `${them.length} selected, ${size(them.reduce((s, d) => s + d.bytes, 0))}`; $("#choose-all").disabled = them.length === saved.length;
  for (const t of document.querySelectorAll("#design-list .pick input")) { t.checked = chosen.has(t.value); t.closest("li").classList.toggle("on", t.checked); }
}
async function remove(them) {
  const names = them.slice(0, 8).map(d => `\u2022 ${d.name}`).join("\n") + (them.length > 8 ? `\nand ${them.length - 8} more` : ""), total = size(them.reduce((s, d) => s + d.bytes, 0)), note = $("#delete-note"), kept = [];
  if (!confirm(them.length === 1 ? `Delete "${them[0].name}" and all its versions (${total})? This can't be undone.` : `Delete these ${them.length} designs and all their versions (${total})? This can't be undone.\n\n${names}`)) return;
  note.hidden = true; $("#delete-chosen").disabled = true;
  for (const d of them) { try { await api(`designs/${d.id}`, { method: "DELETE" }); chosen.delete(d.id); } catch (err) { kept.push(`"${d.name}" wasn't deleted: ${err.message}`); } }
  $("#delete-chosen").disabled = false; note.textContent = kept.join(" "); note.hidden = !kept.length; await listDesigns().catch(() => {});
}
$("#choose-all").onclick = () => { chosen = new Set(saved.map(d => d.id)); drawChosen(); };
$("#choose-none").onclick = () => { chosen.clear(); drawChosen(); };
$("#delete-chosen").onclick = () => remove(saved.filter(d => chosen.has(d.id)));
$("#open-designs").onclick = home; $("#open-local").onclick = localSettings;
$("#new").onclick = async () => { const d = await post("designs", {}); open(d.id); $("#text").focus(); };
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

// ---- Printers and profiles
let setup = null, ticked = null;   // what the server knows, and what's ticked: profile name -> uses stock profiles
const KIND = { machine: "Printer", process: "Process", filament: "Filament" }, tick = (text, on, change) => { const l = el("label"), i = el("input"); i.type = "checkbox"; i.checked = on; i.onchange = () => change(i.checked); l.append(i, text); return l; };
const readable = name => name.replace(/^Bambu Lab /, "").replace(/ nozzle$/, " mm nozzle");
async function openPrinters(first) {
  try { setup = await api("printers"); } catch (err) { if (!first) alert(err.message); return; }
  if (first && setup.chosen.length) return;
  ticked = new Map(setup.chosen.map(c => [c.name, c.stock])); if (!ticked.size) ticked.set(setup.default, true);
  const mine = p => p.nozzles.some(n => ticked.has(n.name)); setup.printers.sort((a, b) => mine(b) - mine(a));   // theirs on top
  $("#later").textContent = first ? "Later" : "Close"; $("#printer-error").textContent = ""; $("#profiles-note").replaceChildren(); drawPrinters(); $("#use").value = setup.use ?? [...ticked.keys()][0]; $("#printers").showModal();
}
/** The kinds of profile someone still needs before they can slice for a printer without the stock ones. */
function lacking(name) {
  const base = setup.own.find(p => p.kind === "machine" && p.name === name)?.printers[0] ?? name;
  return ["process", "filament"].filter(k => !setup.own.some(p => p.kind === k && (!p.printers.length || p.printers.includes(base) || p.printers.includes(name))));
}
function drawPrinters() {
  const rows = [...setup.printers.map(p => ({ title: p.model.replace(/^Bambu Lab /, ""), nozzles: p.nozzles })), ...setup.own.filter(p => p.kind === "machine").map(p => ({ title: `${p.name} (yours)`, nozzles: [{ name: p.name }] }))];
  const at = document.activeElement?.closest?.("#printer-list label")?.textContent, use = $("#use").value;
  $("#printer-list").replaceChildren(...rows.map(({ title, nozzles }) => {
    const li = el("li"), on = nozzles.filter(n => ticked.has(n.name)), usual = nozzles.find(n => n.nozzle === "0.4") ?? nozzles[0];
    li.append(tick(title, on.length > 0, yes => { nozzles.forEach(n => ticked.delete(n.name)); if (yes) ticked.set(usual.name, true); drawPrinters(); }));
    if (!on.length) return li;
    const more = el("div", "more"), stock = ticked.get(on[0].name);
    if (nozzles.length > 1) { const row = el("div", "nozzles"); row.append("Nozzle", ...nozzles.map(n => tick(`${n.nozzle} mm`, ticked.has(n.name), yes => { if (yes) ticked.set(n.name, stock); else ticked.delete(n.name); drawPrinters(); }))); more.append(row); }
    more.append(tick("Use Bambu's stock profiles", stock, yes => { on.forEach(n => ticked.set(n.name, yes)); drawPrinters(); }));
    const need = stock ? [] : [...new Set(on.flatMap(n => lacking(n.name)))];
    if (!stock) more.append(el("p", need.length ? "error" : "", need.length ? `Only your own profiles will be used, and there's no ${need.join(" or ")} profile for this printer yet. Upload yours below or turn on the stock profiles, or you won't be able to slice.` : "Only your own profiles will be used."));
    li.append(more); return li;
  }));
  if (at) [...document.querySelectorAll("#printer-list label")].find(l => l.textContent === at)?.firstChild.focus();
  $("#use").replaceChildren(...[...ticked.keys()].map(n => new Option(readable(n), n))); if (ticked.has(use)) $("#use").value = use; $("#use-row").hidden = ticked.size < 2; $("#save-printers").disabled = !ticked.size;
  $("#profile-list").replaceChildren(...setup.own.map(p => {
    const li = el("li"), d = el("div", "", p.name), x = el("button", "", "Remove"); x.type = "button"; x.setAttribute("aria-label", `Remove ${p.name}`); d.append(el("small", "", KIND[p.kind]));
    x.onclick = async () => { try { Object.assign(setup, { own: (await post("profiles/remove", { kind: p.kind, name: p.name })).own }); if (p.kind === "machine") ticked.delete(p.name); drawPrinters(); } catch (err) { $("#profiles-note").replaceChildren(el("p", "error", err.message)); } };
    li.append(d, x); return li;
  }));
}
$("#profiles").onchange = async e => {
  const f = new FormData(), note = $("#profiles-note"); if (!e.target.files.length) return; for (const x of e.target.files) f.append("files", x); e.target.value = ""; e.target.disabled = true; $("#profiles-label").textContent = "Reading…"; note.replaceChildren();
  try {
    const r = await api("profiles", { method: "POST", body: f }); setup.own = r.own; drawPrinters();
    note.replaceChildren(el("p", "", r.added ? `Added ${r.added} profile${r.added === 1 ? "" : "s"}.` : "Nothing was added."), ...r.refused.map(t => el("p", "error", t)));
  } catch (err) { note.replaceChildren(el("p", "error", err.message)); }
  e.target.disabled = false; $("#profiles-label").textContent = "Upload profiles";
};
$("#printer-form").onsubmit = async e => {
  e.preventDefault(); $("#printer-error").textContent = "";
  try { await post("printers", { chosen: [...ticked].map(([name, stock]) => ({ name, stock })), use: $("#use").value }); $("#printers").close(); if (!design) refreshHome(); } catch (err) { $("#printer-error").textContent = err.message; }
};
$("#open-printers").onclick = () => openPrinters();
$("#edit-printers").onclick = () => { $("#slicer").close(); openPrinters(); };

// ---- Slice and print
let options = null, slicing = null;
async function loadOptions() {
  const go = $("#go"), advice = $("#advice"); go.disabled = true; advice.textContent = ""; advice.className = "";
  try {
    const p = await api("printers"); options = await api("options");
    $("#slice-printer").replaceChildren(...(p.chosen.length ? p.chosen.map(c => c.name) : [options.printer]).map(n => new Option(readable(n), n))); $("#slice-printer").value = options.printer;
    for (const [k, list] of [["filament", options.filament], ["process", options.process], ["plate", options.plates]]) {
      const s = $(`#slice-form [name=${k}]`), was = s.value, own = options.mine[k] ?? [], item = n => new Option(own.includes(n) ? n : n.replace(/ @.*/, ""), n), group = (label, names) => { const g = el("optgroup"); g.label = label; g.append(...names.map(item)); return g; };
      const yours = list.filter(n => own.includes(n)), stock = list.filter(n => !own.includes(n));
      s.replaceChildren(...(yours.length && stock.length ? [group("Your profiles", yours), group("Bambu's stock profiles", stock)] : list.map(item))); s.value = list.includes(was) ? was : options.default[k] ?? "";
    }
    const need = ["process", "filament"].filter(k => !options[k].length);
    if (need.length) { advice.className = "error"; advice.textContent = `There's no ${need.join(" or ")} profile for this printer yet. Open "Printers and profiles" below, then turn on Bambu's stock profiles or upload your own.`; return; }
    const s = design.versions.find(v => v.n === slicing.n).stats;
    advice.textContent = !fits(s.size) ? "This is too big for the printer." : s.floating?.length ? floats(s.floating.length) : s.steep_overhang_mm2 > 20 ? "This model has steep overhangs. Unless they are short bridges, add supports." : "";
    go.disabled = false;
  } catch (err) { advice.className = "error"; advice.textContent = err.message; }
}
$("#slice").onclick = () => {
  slicing = { id: design.id, n: shown }; $("#slice-title").textContent = `Print version ${shown}`; $("#sliced").replaceChildren(); $("#slicer").showModal(); loadOptions();
};
$("#slice-printer").onchange = async e => { try { await post("printers/use", { name: e.target.value }); } catch (err) { $("#advice").textContent = err.message; return; } loadOptions(); };
$("#slice-form").onchange = () => $("#sliced").replaceChildren();
$("#slice-form").onsubmit = async e => {
  e.preventDefault(); const f = new FormData(e.target), o = Object.fromEntries(f), out = $("#sliced"), go = $("#go"); o.supports = f.has("supports"); go.disabled = true; go.textContent = "Slicing…"; out.replaceChildren();
  try {
    const r = await post(`designs/${slicing.id}/slice`, { version: slicing.n, options: o, printer: $("#slice-printer").value }), url = location.origin + r.url, h = Math.floor(r.seconds / 3600), m = Math.round(r.seconds % 3600 / 60);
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
