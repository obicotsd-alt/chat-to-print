"""Bambu Studio's command line: turns an STL into a sliced .gcode.3mf. Never contacts a printer."""
import glob, io, json, os, re, subprocess, tempfile, zipfile
import xml.etree.ElementTree as ET

STUDIO = os.environ.get("STUDIO_DIR", "/opt/bambu-studio")
SYS = f"{STUDIO}/resources/profiles/BBL"
PRINTER = os.environ.get("PRINTER_PROFILE") or "Bambu Lab P1S 0.4 nozzle"
PROCESS = os.environ.get("PROCESS_PROFILE") or "0.20mm Standard @BBL X1C"
FILAMENT = os.environ.get("FILAMENT_PROFILE") or "Generic PLA"
PLATES = ["Textured PEI Plate", "High Temp Plate", "Engineering Plate", "Cool Plate", "Supertack Plate"]
PLATE = os.environ.get("PLATE") or PLATES[0]


# Every profile by name. Some sit in subfolders, such as filament/P1P.
PATHS = {k: {os.path.basename(p)[:-5]: p for p in sorted(glob.glob(f"{SYS}/{k}/**/*.json", recursive=True), reverse=True)}
         for k in ("machine", "process", "filament")}


class SliceError(Exception):
    pass


def load(kind, name):
    path = PATHS[kind].get(name)
    if not path:
        raise SliceError(f"No {kind} profile called {name!r}")
    j = json.load(open(path)); out = load(kind, j["inherits"]) if j.get("inherits") else {}
    skip = {"name", "type", "from", "instantiation", "inherits", "setting_id"}
    for inc in j.get("include") or []:
        out.update({k: v for k, v in load(kind, inc).items() if k not in skip})
    out.update(j); out.pop("include", None)
    out.update({"inherits": "", "from": "system", "type": kind})
    return out


def options():
    found = {"process": [], "filament": []}
    for kind, names in found.items():
        for name, path in sorted(PATHS[kind].items()):
            try:
                j = load(kind, name) if json.load(open(path)).get("instantiation") == "true" else {}
            except SliceError:   # Bambu ships a few profiles whose parent is missing
                continue
            if PRINTER in j.get("compatible_printers", []):
                names.append(name)
    return {"printer": PRINTER, **found, "plates": PLATES, "default": {"process": PROCESS, "filament": FILAMENT, "plate": PLATE}}


def printer():
    """What the AI and the size check need to know, from the profiles chosen in .env."""
    first = lambda v: v[0] if isinstance(v, list) else v
    out = {"name": re.sub(r" [\d.]+ nozzle$", "", PRINTER), "space": [256, 256, 256], "nozzle": .4, "layer": .2, "material": "PLA"}
    try:
        m = load("machine", PRINTER); corners = [[float(v) for v in p.split("x")] for p in m["printable_area"]]
        out["space"] = [max(c) - min(c) for c in zip(*corners)] + [float(first(m["printable_height"]))]; out["nozzle"] = float(first(m["nozzle_diameter"]))
        out["layer"] = float(first(load("process", PROCESS)["layer_height"])); out["material"] = first(load("filament", FILAMENT)["filament_type"])
    except (SliceError, KeyError, ValueError, TypeError) as e:
        print(f"Couldn't read everything about {PRINTER!r}: {e!r}. Check the names in .env.", flush=True)
    return out


def slice_stl(stl, name, o):
    machine, process = load("machine", PRINTER), load("process", o.get("process") or PROCESS)
    filament = load("filament", o.get("filament") or FILAMENT)
    for p in (process, filament):
        if PRINTER not in p.get("compatible_printers", [PRINTER]):
            raise SliceError(f"{p['name']} is not made for {PRINTER}")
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
