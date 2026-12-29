"""Web server: sign-in, designs, chat, files and slicing."""
import asyncio, base64, copy, hashlib, hmac, io, json, os, re, secrets, time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from starlette.background import BackgroundTask
from pillow_heif import register_heif_opener

import agent, ai, backup, cad, local, plan, printers
from store import ROOT, Design, likely_name, room, secret

register_heif_opener()
Design.name_older()
PASSWORD = os.environ.get("APP_PASSWORD", "")
if len(PASSWORD) < 8:
    raise SystemExit("Set APP_PASSWORD in .env to at least 8 characters.")
MODELS = (".stl", ".3mf", ".step", ".stp", ".obj", ".ply", ".off", ".glb")
SECRET = secret() + PASSWORD.encode()   # changing the password signs everyone out
STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 50 << 20
fails = {}
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=2000)
sign = lambda s: hmac.new(SECRET, s.encode(), hashlib.sha256).hexdigest()


def signed_in(request):
    exp, _, sig = request.cookies.get("session", "").partition(".")
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, sign("session" + exp))


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path != "/api/login" and not signed_in(request):
        return JSONResponse({"detail": "Please sign in."}, 401)
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith(("/api/", "/dl/")):
        r.headers["Cache-Control"] = "no-cache"
    return r


@app.exception_handler(KeyError)
async def missing(request, e):
    return JSONResponse({"detail": "Not found."}, 404)


@app.post("/api/login")
async def login(request: Request):
    who = request.client.host; recent = [t for t in fails.get(who, []) if t > time.time() - 300]
    if len(recent) >= 10:
        raise HTTPException(429, "Too many tries. Wait five minutes.")
    given = str((await request.json()).get("password", ""))
    if not hmac.compare_digest(given.encode(), PASSWORD.encode()):
        fails[who] = recent + [time.time()]
        raise HTTPException(403, "Wrong password.")
    fails.pop(who, None); exp = str(int(time.time()) + 30 * 86400)
    r = JSONResponse({"ok": True})
    r.set_cookie("session", f"{exp}.{sign('session' + exp)}", max_age=30 * 86400, httponly=True, samesite="strict")
    return r


@app.post("/mcp/{key}")
async def tools(key: str, request: Request):
    """Claude Code's link to the design tools. It runs in this container, so nobody else may use it."""
    if request.client.host != "127.0.0.1" or request.headers.get("origin"):
        raise HTTPException(404)
    out = await plan.link(key, await request.json())
    return JSONResponse(out) if out else Response(status_code=202)


def ai_changed():
    for d in Design.open_ones.values():
        d.send("ai", ai=ai.public())
    return ai.public()


@app.get("/api/ai")
def current_ai():
    return ai.public()


@app.post("/api/ai")
async def choose_ai(request: Request):
    use = (await request.json()).get("use")
    if use not in ("plan", "api", "local") or not ai.ready(use):
        raise HTTPException(409, "That one isn't set up yet.")
    ai.save(use=use); return ai_changed()


def local_choice(given):
    """The address and key someone entered. A saved key is only ever used with the address it was saved for."""
    try:
        url = local.address(given.get("url", ""))
    except local.LocalError as e:
        raise HTTPException(422, str(e))
    old = ai.saved.get("local") or {}
    return url, str(given.get("key") or "").strip() or (old.get("key", "") if old.get("url") == url else "")


@app.post("/api/ai/models")
async def local_models(request: Request):
    url, key = local_choice(await request.json())
    try:
        return {"url": url, "models": await local.models(url, key), "room": local.ROOM}
    except local.LocalError as e:
        raise HTTPException(502, str(e))


@app.post("/api/ai/local")
async def save_local(request: Request):
    given = await request.json(); url, key = local_choice(given); model = str(given.get("model") or "").strip()
    if not model:
        raise HTTPException(422, "Choose a model.")
    ai.save(local={"url": url, "key": key, "model": model}, use="local"); return ai_changed()


@app.get("/api/designs")
def designs():
    """Every design, with the room it takes: all of its files, and Claude Code's record of its chat, which goes with it."""
    return [d | {"bytes": room(ROOT / "designs" / d["id"]) + plan.room(d["id"])} for d in Design.list()]


@app.post("/api/designs")
def new_design():
    return Design.create().state


@app.get("/api/backup")
def back_up():
    return StreamingResponse(backup.pack(), media_type="application/zip",
                             headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="chat-to-print-backup-{time.strftime("%Y-%m-%d")}.zip"'})


@app.post("/api/restore")
async def restore(request: Request):
    """Takes a backup as the request's body and keeps it with the designs meanwhile, because /tmp is in memory."""
    path = ROOT / f"restore-{secrets.token_hex(6)}.zip"
    try:
        with path.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        return await asyncio.to_thread(backup.restore, path)
    except backup.BadBackup as e:
        raise HTTPException(422, str(e))
    except OSError:
        raise HTTPException(507, "The server couldn't save that backup. It may be out of space.")
    finally:
        path.unlink(missing_ok=True)


@app.patch("/api/designs/{id}")
async def rename(id: str, request: Request):
    d = Design.get(id); d.state["name"] = str((await request.json())["name"]).strip()[:80] or d.state["name"]; d.state["named"] = "person"; d.save()
    d.send("name", name=d.state["name"]); return {"ok": True}


@app.post("/api/designs/{id}/sculpt")
async def sculpt(id: str, request: Request):
    """Counts from the next message on."""
    d = Design.get(id); d.state["sculpt"] = (await request.json()).get("on") is True; d.save(); d.send("sculpt", on=d.state["sculpt"]); return {"ok": True}


@app.delete("/api/designs/{id}")
def delete(id: str):
    d = Design.get(id)
    if d.task:
        raise HTTPException(409, "Stop the current work first.")
    plan.forget(d); d.delete(); return {"ok": True}


def page_state(d):
    return {**copy.deepcopy(d.state), "live": dict(d.live), "sculpt": d.sculpted(), "ai": ai.public(), "printer": agent.printer, "busy": bool(d.task)}


@app.get("/api/designs/{id}/events")
async def events(id: str, request: Request):
    """The page's live feed: everything so far, then each change. It reconnects by itself, so a phone can sleep."""
    d = Design.get(id); await agent.learn_printer()

    async def feed():
        q = asyncio.Queue(); d.listeners.add(q)
        try:
            yield f"data: {json.dumps({'type': 'state', **page_state(d)})}\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), 20))}\n\n"
                except asyncio.TimeoutError:
                    yield ": still here\n\n"
        finally:
            d.listeners.discard(q)
    return StreamingResponse(feed(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def save_photo(d, data):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB"); im.thumbnail((1568, 1568))
    name = f"{secrets.token_hex(6)}.jpg"; im.save(d.dir / "photos" / name, quality=88); return name


async def read_upload(f):
    data = await f.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"{f.filename} is over 50 MB.")
    return re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(f.filename or "file"))[-80:].lstrip("."), data


def save_input(d, name, data):
    stem, end = os.path.splitext(name); k = 2   # older versions still need a file with the same name
    while (d.dir / "inputs" / name).exists():
        name = f"{stem}-{k}{end}"; k += 1
    (d.dir / "inputs" / name).write_bytes(data); return name


async def halt(d):
    """Stops the work and waits until everything is tidied up."""
    task = d.task; task.cancel(); await asyncio.wait({task})
    if d.task is task:   # stopped before it began, so it couldn't tidy up itself
        d.task = d.asking = None; d.live.update(status="", text=""); d.save(); d.send("done")


@app.post("/api/designs/{id}/message")
async def message(id: str, text: str = Form(""), context: str = Form("{}"), edit: int | None = Form(None), files: list[UploadFile] = File([])):
    """A new message, or with edit, new words for the message at that place in the chat. Whatever followed it goes, except versions."""
    d = Design.get(id); text = text.strip()[:20000]; old = None
    if edit is not None:
        old = d.state["chat"][edit] if 0 <= edit < len(d.state["chat"]) else None
        if not old or old["role"] != "user":
            raise HTTPException(409, "That message has changed. Reload the page and try again.")
        if d.task and d.asking:
            await halt(d)
    if d.task:
        raise HTTPException(409, "Still working on the last message.")
    if not text and not files and not (old and (old["photos"] or old["models"])):
        raise HTTPException(400, "Write a message or attach a file.")
    content, photos, models, notes = [], [], [], []
    for f in files[:8]:
        name, data = await read_upload(f)
        if name.lower().endswith(MODELS):
            models.append(save_input(d, name, data))
        else:
            try:
                photos.append(await asyncio.to_thread(save_photo, d, data))
            except Exception:
                raise HTTPException(415, f"Can't open {f.filename}. Use a photo, or a model saved as 3MF, STL, STEP, OBJ, PLY, OFF or GLB.")
            content.append(agent.image(d.dir / "photos" / photos[-1], "image/jpeg"))
    if old:
        photos, models = old["photos"], old["models"]; content = [agent.image(d.dir / "photos" / p, "image/jpeg") for p in photos]
    c = json.loads(context); picked = old["selection"] if old else [str(s)[:300] for s in c.get("selection", [])][:2]
    on = old.get("on") if old else c.get("version")
    if isinstance(on, int):
        notes.append(f"On their screen: version {on} of {len(d.state['versions'])}.")
    notes += [f"Selected: {s}" for s in picked]
    if old:   # nothing can fail from here on, so the old wording may go
        if edit == 0 and d.state.get("named") == "object":
            del d.state["named"]
        notes += agent.rewind(d, edit)
    d.state["sculpt"] = d.sculpting = d.sculpted(); notes.append(agent.SCULPTED if d.sculpting else agent.EXACT)
    content.append(agent.text("[Note from the app]\n" + "\n".join(notes)))
    content.append(agent.text(text or "See the attached file."))
    if not d.state["chat"] and "named" not in d.state and likely_name(text):
        d.state["name"] = likely_name(text); d.send("name", name=d.state["name"])
    d.asking = agent.mark(d)
    # Set before anything else can run, so two messages can't start together.
    d.task = asyncio.create_task(agent.turn(d, content, models))
    if old:
        d.send("state", **page_state(d))
    d.say({"role": "user", "id": d.asking, "text": text, "photos": photos, "models": models, "selection": picked} | ({"on": on} if isinstance(on, int) else {}))
    return {"ok": True}


@app.post("/api/designs/{id}/edited")
async def edited(id: str, version: int = Form(), file: UploadFile = File()):
    """Takes back a part that was changed in a CAD program."""
    d = Design.get(id); d.version(version); name, data = await read_upload(file)
    if not name.lower().endswith(MODELS):
        raise HTTPException(415, f"Can't open {file.filename}. Export it from your CAD program as STEP, or as STL, 3MF or OBJ.")
    if d.task:
        raise HTTPException(409, "Still working on something. Try again when it's done.")
    d.task = asyncio.create_task(agent.bring_back(d, save_input(d, name, data), version))
    return {"ok": True}


@app.post("/api/designs/{id}/stop")
async def stop(id: str):
    d = Design.get(id)
    if d.task:
        await halt(d)
    return {"ok": True}


FILES = {"model.stl": "model/stl", "model.step": "application/step", "view.json": "application/json", "preview.png": "image/png", "thumb.png": "image/png"}


@app.get("/api/designs/{id}/v/{n}/{name}")
def version_file(id: str, n: int, name: str):
    d = Design.get(id); path = d.version(n) / name
    if name not in FILES or not path.exists():
        raise KeyError(name)
    # A download is named after the design, whose name can change, so the browser mustn't reuse an old one.
    kept = {"Cache-Control": "private, no-cache" if name.startswith("model") else "private, max-age=31536000, immutable"}
    return FileResponse(path, media_type=FILES[name], headers=kept, filename=f"{slug(d)}-v{n}{path.suffix}" if name.startswith("model") else None)


@app.get("/api/designs/{id}/cad/{n}")
def cad_files(id: str, n: int):
    d = Design.get(id); f = cad.pack(d, n, slug(d))
    return StreamingResponse(iter(lambda: f.read(1 << 20), b""), media_type="application/zip", background=BackgroundTask(f.close),
                             headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{slug(d)}-v{n}-cad.zip"'})


@app.get("/api/designs/{id}/photos/{name}")
def photo(id: str, name: str):
    path = Design.get(id).dir / "photos" / os.path.basename(name)
    if not path.exists():
        raise KeyError(name)
    return FileResponse(path, media_type="image/jpeg")


slug = lambda d: re.sub(r"[^a-z0-9]+", "-", d.state["name"].lower()).strip("-")[:40].strip("-") or "model"


async def ask_worker(path, job=None):
    r = await agent.worker(path, job)
    if r.get("ok") is False:
        raise HTTPException(422 if path == "/profiles" else 503, r["log"])
    return r


async def printer_changed():
    await agent.learn_printer()
    for d in Design.open_ones.values():
        d.send("printer", printer=agent.printer)
    return printers.public()


@app.exception_handler(printers.Refused)
async def refused(request, e):
    return JSONResponse({"detail": str(e)}, 422)


@app.get("/api/options")
async def options(printer: str | None = None):
    return await ask_worker("/options", printers.job(printer))


@app.get("/api/printers")
async def all_printers():
    return {**printers.public(), **await ask_worker("/printers")}


@app.post("/api/printers")
async def choose_printers(request: Request):
    given = await request.json(); known = {n["name"] for p in (await ask_worker("/printers"))["printers"] for n in p["nozzles"]} | set(printers.mine()["machine"])
    printers.choose(given.get("chosen"), given.get("use"), known); return await printer_changed()


@app.post("/api/printers/use")
async def use_printer(request: Request):
    printers.use((await request.json()).get("name")); return await printer_changed()


@app.post("/api/profiles")
async def add_profiles(files: list[UploadFile] = File()):
    added, refused, together = [], [], printers.mine()
    for f in files[:20]:
        data = await f.read((8 << 20) + 1)
        if len(data) > 8 << 20:
            raise HTTPException(413, f"{f.filename} is too big for a profile.")
        r = await ask_worker("/profiles", {"name": f.filename or "file", "data": base64.b64encode(data).decode(), "mine": together})
        added += r["profiles"]; refused += r["refused"]
        for p in r["profiles"]:
            together[p["kind"]][p["name"]] = p["profile"]
    if added:
        printers.add(added)
    return {**await printer_changed(), "added": len({(p["kind"], p["name"]) for p in added}), "refused": refused[:10]}


@app.post("/api/profiles/remove")
async def remove_profile(request: Request):
    given = await request.json(); printers.remove(given.get("kind"), given.get("name")); return await printer_changed()


@app.post("/api/designs/{id}/slice")
async def slice_version(id: str, request: Request):
    d = Design.get(id); job = await request.json(); n = int(job["version"]); stl = d.version(n) / "model.stl"
    r = await agent.worker("/slice", {"stl": agent.b64(stl), "name": f"{slug(d)}-v{n}", "options": job.get("options", {}), **printers.job(job.get("printer"))})
    if not r["ok"]:
        raise HTTPException(422, r["log"])
    sid = secrets.token_hex(6); (d.dir / "slices" / f"{sid}.gcode.3mf").write_bytes(base64.b64decode(r["file"]))
    # Bambu Studio fetches the file itself, without the browser's sign-in, so the link carries its own short-lived pass.
    exp = int(time.time()) + 6 * 3600; name = f"{slug(d)}-v{n}.gcode.3mf"
    return {**r["info"], "url": f"/dl/{id}/{sid}/{exp}/{sign(f'{id}/{sid}/{exp}')}/{name}"}


@app.get("/dl/{id}/{sid}/{exp}/{sig}/{name}")
def download(id: str, sid: str, exp: int, sig: str, name: str):
    if exp < time.time() or not hmac.compare_digest(sig, sign(f"{id}/{sid}/{exp}")):
        raise HTTPException(403, "This link has expired. Slice the model again.")
    return FileResponse(Design.get(id).dir / "slices" / f"{sid}.gcode.3mf", media_type="model/3mf", filename=name)


@app.get("/health")
def health():
    return {"ok": True}


app.mount("/", StaticFiles(directory=STATIC, html=True))
