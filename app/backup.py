"""One ZIP with every design, and back again. It holds no password, token or key."""
import json, re, secrets, shutil, zipfile, zlib

from store import ROOT, Design, unused

FILE = re.compile(r"designs/([a-f0-9]{12})/((?:[a-z0-9]+/)?[A-Za-z0-9_-][A-Za-z0-9._-]*)")   # nothing may land outside its design's folder
LEFT_OUT = ("slices", "plan.json")   # slices can be made again; Claude Code's own record of a chat isn't in here, so neither is the pointer to it


class BadBackup(Exception):
    pass


class Pipe:
    """Lets the ZIP be sent while it's being written, so that a big one needs no space on the server."""
    def __init__(self):
        self.parts = []

    def write(self, data):
        self.parts.append(bytes(data)); return len(data)

    def flush(self):
        pass

    def take(self):
        out, self.parts = b"".join(self.parts), []; return out


def pack():
    pipe = Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for d in sorted((ROOT / "designs").iterdir()):
            if (d / "state.json").exists() and unused(json.loads((d / "state.json").read_text())):
                continue
            # state.json goes first: every version it lists is complete on disk by then, even if work goes on meanwhile.
            for f in sorted((f for f in d.rglob("*") if f.is_file()), key=lambda f: (f.name != "state.json", f)):
                name = f.relative_to(ROOT).as_posix()
                if f.relative_to(d).parts[0] in LEFT_OUT or not FILE.fullmatch(name):
                    continue
                try:
                    source = f.open("rb")
                except FileNotFoundError:   # deleted just now
                    continue
                with source, z.open(zipfile.ZipInfo.from_file(f, name), "w", force_zip64=True) as out:
                    while data := source.read(1 << 20):
                        out.write(data); yield pipe.take()
    yield pipe.take()


def sound(s, id):
    """Whether a design's state has what the page needs. One bad file would otherwise break the whole list."""
    number = lambda v: isinstance(v, (int, float))
    return (isinstance(s, dict) and s.get("id") == id and isinstance(s.get("name"), str) and all(number(s.get(k)) for k in ("created", "updated", "cost", "tokens"))
            and isinstance(s.get("chat"), list) and all(isinstance(i, dict) and isinstance(i.get("role"), str) for i in s["chat"])
            and isinstance(s.get("versions"), list)
            and all(isinstance(v, dict) and v.get("n") == k and isinstance(v.get("summary"), str) and isinstance(v.get("stats"), dict) for k, v in enumerate(s["versions"], 1)))


def restore(path):
    """Brings back the designs that aren't here. Those that are stay exactly as they are."""
    work = ROOT / f"restoring-{secrets.token_hex(6)}"; added = kept = 0
    try:
        with zipfile.ZipFile(path) as z:
            found = {}
            for i in z.infolist():
                m = FILE.fullmatch(i.filename)
                if m:
                    found.setdefault(m[1], []).append((i, m[2]))
            found = {id: files for id, files in found.items() if any(rest == "state.json" for _, rest in files)}
            if not found:
                raise BadBackup("There are no designs in that file. Choose a ZIP made with \"Back up all\".")
            new = {id: files for id, files in found.items() if not (ROOT / "designs" / id).exists()}; kept = len(found) - len(new)
            if sum(i.file_size for files in new.values() for i, _ in files) > shutil.disk_usage(ROOT).free * .9:
                raise BadBackup("There isn't enough free space on the server for that backup.")
            for id, files in new.items():
                for sub in ("inputs", "photos", "slices"):
                    (work / id / sub).mkdir(parents=True)
                for i, rest in files:
                    to = work / id / rest; to.parent.mkdir(exist_ok=True)
                    with z.open(i) as source, to.open("wb") as out:
                        shutil.copyfileobj(source, out, 1 << 20)
                s = json.loads((work / id / "state.json").read_text())
                if not sound(s, id) or not all((work / id / f"v{v['n']}" / f).exists() for v in s["versions"] for f in ("model.py", "model.stl", "view.json")):
                    raise BadBackup("A design in that backup is damaged, so nothing was restored.")
            for id in new:   # only once everything checked out
                (work / id).rename(ROOT / "designs" / id); added += 1
        Design.name_older()
        return {"added": added, "kept": kept}
    except (zipfile.BadZipFile, ValueError, KeyError, EOFError, NotImplementedError, RuntimeError, zlib.error) as e:
        raise BadBackup("That file can't be read as a backup.") from e
    finally:
        shutil.rmtree(work, ignore_errors=True)
