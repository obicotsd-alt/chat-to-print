"""Bambu Studio's command line: turns an STL into a sliced .gcode.3mf. Never contacts a printer."""
import glob, io, json, os, re, subprocess, tempfile, zipfile, zlib
import xml.etree.ElementTree as ET

STUDIO = os.environ.get("STUDIO_DIR", "/opt/bambu-studio")
SYS = f"{STUDIO}/resources/profiles/BBL"
PRINTER = os.environ.get("PRINTER_PROFILE") or "Bambu Lab P1S 0.4 nozzle"
PROCESS = os.environ.get("PROCESS_PROFILE") or "0.20mm Standard @BBL X1C"
FILAMENT = os.environ.get("FILAMENT_PROFILE") or "Generic PLA"
PLATES = ["Textured PEI Plate", "High Temp Plate", "Engineering Plate", "Cool Plate", "Supertack Plate"]
PLATE = os.environ.get("PLATE") or PLATES[0]


KINDS = ("machine", "process", "filament")
# Every profile by name. Some sit in subfolders, such as filament/P1P.
PATHS = {k: {os.path.basename(p)[:-5]: p for p in sorted(glob.glob(f"{SYS}/{k}/**/*.json", recursive=True), reverse=True)} for k in KINDS}


class SliceError(Exception):
    pass


def load(kind, name, mine={}, depth=0):
    """A complete profile. Each holds only what differs from the one it inherits, and so do people's own (`mine`)."""
    own = mine.get(kind, {}).get(name)
    if depth > 20:
        raise SliceError(f"{name} inherits itself")
    if own is None:
        path = PATHS[kind].get(name)
        if not path:
            raise SliceError(f"No {kind} profile called {name!r}")
        j = json.load(open(path))
    else:
        j = {k: v for k, v in own.items() if k != "post_process"}   # scripts to run on the result: they don't belong here
    above = j.get("inherits")
    # A profile may carry the name of the stock one it changes.
    out = load(kind, above, {} if above == name else mine, depth + 1) if above else {}
    skip = {"name", "type", "from", "instantiation", "inherits", "setting_id"}
    for inc in j.get("include") or []:
        out.update({k: v for k, v in load(kind, inc).items() if k not in skip})
    out.update(j); out.pop("include", None)
    out.update({"name": name, "inherits": "", "from": "system", "type": kind})
    return out


def listed():
    """The stock profiles people can choose, and the printers each is made for."""
    out = {k: {} for k in KINDS}
    for kind in KINDS:
        for name, path in sorted(PATHS[kind].items()):
            try:
                if json.load(open(path)).get("instantiation") == "true":
                    j = load(kind, name); out[kind][name] = j.get("printer_model") if kind == "machine" else j.get("compatible_printers", [])
            except SliceError:   # Bambu ships a few profiles whose parent is missing
                continue
    return out


STOCK = listed()
first = lambda v: v[0] if isinstance(v, list) else v
short = lambda name: re.sub(r" @.*", "", name)


def printers():
    """Bambu Lab's printers, each with a profile for every nozzle size."""
    out = {}
    for name, model in STOCK["machine"].items():
        out.setdefault(model, []).append({"name": name, "nozzle": name.removeprefix(model).split()[0]})
    return [{"model": m, "nozzles": n} for m, n in sorted(out.items())]


def stock_printer(name, mine):
    """The stock printer that someone's own printer profile starts from."""
    for _ in range(20):
        own = mine.get("machine", {}).get(name)
        if own is None or own.get("inherits") == name:
            break
        name = own.get("inherits")
    return name


def suits(kind, name, printer, mine):
    """Whether a process or filament is made for a printer. An empty list means all of them."""
    made_for = load(kind, name, mine).get("compatible_printers") if name in mine.get(kind, {}) else STOCK[kind].get(name, ["none"])
    return not made_for or bool({printer, stock_printer(printer, mine)} & set(made_for))


def options(printer=None, stock=True, mine={}):
    """What can be chosen for a printer, and what the AI should know about it."""
    printer = printer or PRINTER; found = {}
    for kind in ("process", "filament"):
        own = [n for n in sorted(mine.get(kind, {})) if suits(kind, n, printer, mine)]
        found[kind] = own + [n for n in STOCK[kind] if stock and n not in own and suits(kind, n, printer, mine)]
    facts = {"name": printer, "space": [256, 256, 256], "nozzle": .4, "layer": .2, "material": "PLA"}; plates = PLATES; default = {"plate": PLATE}
    try:
        m = load("machine", printer, mine); model = PATHS["machine"].get(m.get("printer_model")); model = json.load(open(model)) if model else {}
        corners = [[float(v) for v in p.split("x")] for p in m["printable_area"]]; facts["space"] = [max(c) - min(c) for c in zip(*corners)] + [float(first(m["printable_height"]))]
        facts["nozzle"] = float(first(m["nozzle_diameter"])); facts["name"] = m.get("printer_model") or printer
        plates = [p for p in PLATES if p not in (model.get("not_support_bed_type") or "").split(";")] or PLATES
        if PLATE not in plates:
            default["plate"] = model.get("default_bed_type") if model.get("default_bed_type") in plates else plates[0]
        wanted = {"process": [PROCESS, first(m.get("default_print_profile"))], "filament": [FILAMENT, *(n for n in found["filament"] if short(n) == short(FILAMENT)), first(m.get("default_filament_profile"))]}
        for kind, names in found.items():
            default[kind] = next((n for n in wanted[kind] if n in names), names[0] if names else None)
        if default["process"]:
            facts["layer"] = float(first(load("process", default["process"], mine)["layer_height"]))
        if default["filament"]:
            facts["material"] = first(load("filament", default["filament"], mine)["filament_type"])
    except (SliceError, KeyError, ValueError, TypeError) as e:
        print(f"Couldn't read everything about {printer!r}: {e!r}", flush=True)
    return {"printer": printer, **found, "mine": {k: sorted(mine.get(k, {})) for k in found}, "plates": plates, "default": {"process": None, "filament": None} | default, "facts": facts}


def read_profiles(name, data, mine):
    """The profiles in a file exported from Bambu Studio: JSON, or a ZIP of them (.zip, .bbscfg, .bbsflmt)."""
    files, found, refused = {}, {}, []
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for i in z.infolist()[:500]:
                    if i.filename.lower().endswith(".json") and os.path.basename(i.filename) != "bundle_structure.json":
                        if i.file_size > 2 << 20:
                            raise SliceError(f"{i.filename} is too big for a profile")
                        files[i.filename] = z.read(i)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, zlib.error, EOFError):
            raise SliceError(f"{name} can't be opened. Export it from Bambu Studio again")
    else:
        files[name] = data
    for path, raw in files.items():
        label = os.path.basename(path)
        try:
            j = json.loads(raw.decode("utf-8-sig"))
        except ValueError:
            refused.append(f"{label} isn't a Bambu Studio profile."); continue
        text = lambda v: isinstance(v, str) or isinstance(v, list) and all(isinstance(x, str) for x in v)
        if not isinstance(j, dict) or not isinstance(j.get("name"), str) or not 0 < len(j["name"]) < 200 or not isinstance(j.get("inherits", ""), str) or not all(text(v) for v in j.values()):
            refused.append(f"{label} isn't a Bambu Studio profile."); continue
        # People's own files don't say what they are, but each kind carries its own name under a different key.
        kind = (j.get("type") if j.get("type") in KINDS else None) or next((k for k, key in (("process", "print_settings_id"), ("filament", "filament_settings_id"), ("machine", "printer_settings_id")) if key in j), None) \
            or next((k for k in KINDS if j.get("inherits") and (j["inherits"] in PATHS[k] or j["inherits"] in mine.get(k, {}))), None)
        if not kind:
            refused.append(f"{label} isn't a printer, filament or process profile."); continue
        found.setdefault(kind, {})[j["name"]] = j
    both = {k: mine.get(k, {}) | found.get(k, {}) for k in KINDS}; good = []
    for kind, names in found.items():
        for n, j in names.items():
            try:
                full = load(kind, n, both)
                if {"machine": "printable_area", "process": "layer_height", "filament": "filament_type"}[kind] not in full:
                    raise SliceError("it is incomplete")
            except SliceError as e:
                refused.append(f"{n} can't be used: {e}."); continue
            good.append({"kind": kind, "name": n, "printers": [stock_printer(n, both)] if kind == "machine" else full.get("compatible_printers", []), "profile": j})
    if not files:
        refused.append(f"{name} has no profiles in it.")
    return {"profiles": good, "refused": refused}


def slice_stl(stl, name, o, printer=None, mine={}):
    printer = printer or PRINTER
    machine, process = load("machine", printer, mine), load("process", o.get("process") or PROCESS, mine)
    filament = load("filament", o.get("filament") or FILAMENT, mine)
    for p in (process, filament):
        if not suits(p["type"], p["name"], printer, mine):
            raise SliceError(f"{p['name']} is not made for {printer}")
        p["compatible_printers"] = [printer]   # Bambu Studio compares names, and someone's own printer has a different one
    process["curr_bed_type"] = o.get("plate") if o.get("plate") in PLATES else PLATE
    if o.get("supports"):
        process.update({"enable_support": "1", "support_type": "tree(auto)"})
    if o.get("walls"):
        process["wall_loops"] = str(min(max(int(o["walls"]), 1), 20))
    if o.get("infill") not in (None, ""):
        process["sparse_infill_density"] = f"{min(max(int(o['infill']), 0), 100)}%"
    copies = min(max(int(o.get("copies") or 1), 1), 50)
    with tempfile.TemporaryDirectory() as t:
        for n, j in (("machine", machine), ("process", process), ("filament", filament)):
            json.dump(j, open(f"{t}/{n}.json", "w"))
        os.mkdir(f"{t}/data")
        part = f"{t}/{re.sub(r'[^A-Za-z0-9_-]+', '_', name)[:60] or 'model'}.stl"
        open(part, "wb").write(stl)
        try:
            run = subprocess.run([f"{STUDIO}/AppRun", "--datadir", f"{t}/data", "--debug", "1",
                                  "--load-settings", f"{t}/machine.json;{t}/process.json",
                                  "--load-filaments", f"{t}/filament.json", "--arrange", "1", "--ensure-on-bed",
                                  "--slice", "0", "--export-3mf", "out.gcode.3mf", "--outputdir", t, *[part] * copies],
                                 cwd=t, env={"PATH": os.environ["PATH"], "HOME": t}, capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            raise SliceError("Slicing took longer than 15 minutes")
        out = f"{t}/out.gcode.3mf"
        if run.returncode or not os.path.exists(out):
            why = json.load(open(f"{t}/result.json")).get("error_string") if os.path.exists(f"{t}/result.json") else ""
            raise SliceError(why or (run.stdout + run.stderr)[-600:] or f"Bambu Studio stopped with code {run.returncode}")
        data = open(out, "rb").read()
    plates, warnings = [], set()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for p in ET.fromstring(z.read("Metadata/slice_info.config")).iter("plate"):
            m = {x.get("key"): x.get("value") for x in p.iter("metadata")}
            plates.append((int(float(m.get("prediction") or 0)), float(m.get("weight") or 0)))
            warnings |= {w.get("msg") for w in p.iter("warning") if w.get("msg")}
    return data, {"plates": len(plates), "seconds": sum(p[0] for p in plates), "grams": round(sum(p[1] for p in plates), 2),
                  "warnings": sorted(warnings), "process": process["name"], "filament": filament["name"],
                  "plate": process["curr_bed_type"], "supports": bool(o.get("supports")), "copies": copies}
