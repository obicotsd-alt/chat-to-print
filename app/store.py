"""Designs on disk, one folder each: state.json (what the page shows), api.json (the chat as Claude sees it),
inputs/ (attached files), photos/, v1/, v2/ ... (each version's script, STL, STEP, view and picture) and slices/."""
import json, os, re, secrets, shutil, time
from pathlib import Path

ROOT = Path(os.environ.get("DATA_DIR", "/data"))
(ROOT / "designs").mkdir(parents=True, exist_ok=True)


def write(path, text):
    tmp = path.with_name(path.name + ".tmp"); tmp.write_text(text); tmp.replace(path)


def secret():
    p = ROOT / "secret"
    if not p.exists():
        p.write_text(secrets.token_hex(32)); p.chmod(0o600)
    return p.read_text().encode()


ASKING = re.compile(r"(?:(?:hi|hey|hello|ok|okay|so|please|claude)\b[\s,]*)*(?:(?:can|could|would) (?:you|we) |i(?:'d| would)? (?:need|want|like)(?: you)?(?: to)? |i'm looking for |let'?s |help me (?:to )?)?(?:please )?"
                    r"(?:(?:make|design|create|build|model|draw|print|generate|give|get|have)\b\s*(?:(?:me|us)\b\s*)?)?", re.I)
VAGUE = set("something anything thing things part object model way it this that these those what how why is are do does can use see add change fix cut".split())


def likely_name(message):
    """What someone seems to be asking for: "Make me a coffee mug, 80 mm wide" gives "Coffee mug". None if that isn't clear.
    It only stands in until the AI has named the object."""
    said = re.split(r"[.,;:!?\n(]", re.sub(ASKING, "", message.strip().replace("\u2019", "'"), count=1).strip())[0]
    thing = re.sub(r"^(?:a|an|the|my|some|one|new)\b\s*", "", said, flags=re.I); clear = thing != said
    thing = re.sub(r"^(?:[\d.]+\s*(?:x\s*[\d.]+\s*)*(?:mm|cm|inch|in|\")?\s+)+", "", thing)
    words = re.split(r"\s+(?:with|that|which|to|so|where|about|around|using|from|based|and|like|of about|[\d.]+\s*\S*)\b", thing, flags=re.I)[0].split()
    if "for" in words[2:]:   # "desk holder for batteries" is a desk holder, but "stand for my phone" needs the rest
        words = words[:words.index("for", 2)]
    if not words or words[0].lower() in VAGUE or len(words) > 5 or not (clear or len(words) <= 3):
        return None
    name = " ".join(words)[:60]; return name[0].upper() + name[1:]


def room(path):
    """How many bytes a file, or everything in a folder, takes up. Files can come and go meanwhile."""
    try:
        if not path.is_dir():
            return path.stat().st_size
        return sum(room(p) for p in path.iterdir())
    except FileNotFoundError:
        return 0


def unused(s):
    """Whether a design was opened with New design and then left as it was. Those aren't listed or backed up."""
    return not s["chat"] and not s["versions"] and s["name"] == "New design"


class Design:
    open_ones = {}

    @classmethod
    def get(cls, id):
        if id not in cls.open_ones:
            if not re.fullmatch(r"[a-f0-9]{12}", id) or not (ROOT / "designs" / id / "state.json").exists():
                raise KeyError(id)
            cls.open_ones[id] = cls(id)
        return cls.open_ones[id]

    @classmethod
    def create(cls):
        """A new design, or one that was opened before and never used."""
        for s in cls.list():
            if s["empty"]:
                d = cls.get(s["id"])
                if not d.task and not d.state["chat"]:
                    d.state.pop("sculpt", None); d.save(); return d
        id = secrets.token_hex(6); d = ROOT / "designs" / id
        for sub in ("inputs", "photos", "slices"):
            (d / sub).mkdir(parents=True)
        write(d / "state.json", json.dumps({"id": id, "name": "New design", "created": time.time(), "updated": time.time(),
                                            "chat": [], "versions": [], "cost": 0, "tokens": 0}))
        return cls.get(id)

    @staticmethod
    def list():
        out = []
        for p in (ROOT / "designs").glob("*/state.json"):
            s = json.loads(p.read_text())
            out.append({k: s[k] for k in ("id", "name", "updated")} | {"versions": len(s["versions"]), "empty": unused(s)})
        return sorted(out, key=lambda s: -s["updated"])

    @classmethod
    def name_older(cls):
        """Designs used to be called whatever the first message said. Calls those after what was first built instead."""
        for p in (ROOT / "designs").glob("*/state.json"):
            s = json.loads(p.read_text()); asked = next((i["text"] for i in s["chat"] if i["role"] == "user"), "")
            if "named" not in s and s["versions"] and s["name"] in ("New design", (asked.splitlines() or [""])[0][:60]):
                first = re.sub(r"^Your file: (.*)\.\w+$", r"\1", s["versions"][0]["summary"]).replace("_", " ").strip()
                write(p, json.dumps(s | {"name": first or s["name"], "named": "object"}))

    def __init__(self, id):
        self.dir = ROOT / "designs" / id
        self.state = json.loads((self.dir / "state.json").read_text())
        api = self.dir / "api.json"
        self.api = json.loads(api.read_text()) if api.exists() else []
        draft = self.dir / "draft.py"
        self.draft = draft.read_text() if draft.exists() else ""   # the last script Claude built or edited
        self.task, self.listeners, self.live = None, set(), {"status": "", "text": ""}
        self.asking = None   # the id of the message being answered
        self.sculpting = True   # as the switch was when the message being answered was sent
        self.writing = None   # the start of a build_model call that is still arriving

    def save(self):
        self.state["updated"] = time.time()
        write(self.dir / "state.json", json.dumps(self.state))
        write(self.dir / "api.json", json.dumps(self.api))

    def keep_draft(self):
        write(self.dir / "draft.py", self.draft)

    def delete(self):
        shutil.rmtree(self.dir); self.open_ones.pop(self.state["id"], None)

    def send(self, type, **data):
        for q in self.listeners:
            q.put_nowait({"type": type, **data})

    def say(self, item):
        self.state["chat"].append(item); self.save(); self.send("item", item=item)

    def call_it(self, name):
        """Names the design, and so its files, after the object. A name the person chose stays."""
        name = " ".join(name.split())[:60] if isinstance(name, str) else ""
        if name and self.state.get("named") != "person":
            self.state.update(name=name, named="object"); self.save(); self.send("name", name=name)

    def sculpted(self):
        """Whether the Sculpted switch is on. Designs from before there was one follow their latest version, so its detail isn't lost."""
        if "sculpt" in self.state:
            return self.state["sculpt"] is True
        last = self.state["versions"][-1] if self.state["versions"] else None
        return bool(last) and last["stats"].get("kind") == "mesh" and "load(" not in (self.dir / f"v{last['n']}" / "model.py").read_text()

    def call_starts(self, tool):
        self.writing = "" if tool.endswith("build_model") else None

    def call_goes_on(self, piece):
        """Reads the object's name off a script that is still being written, so it shows well before the model does."""
        if self.writing is None:
            return
        self.writing += piece; m = re.search(r'(?<!\\)"object"\s*:\s*("(?:[^"\\]|\\.)+")', self.writing)
        if m or len(self.writing) > 4000:
            self.writing = None
        try:
            self.call_it(json.loads(m[1]) if m else None)
        except ValueError:
            pass

    def status(self, text):
        self.live["status"] = text; self.send("status", text=text)

    def version(self, n):
        if not any(v["n"] == n for v in self.state["versions"]):
            raise KeyError(n)
        return self.dir / f"v{n}"

    def input_files(self):
        return {p.name: p for p in sorted((self.dir / "inputs").iterdir())}
