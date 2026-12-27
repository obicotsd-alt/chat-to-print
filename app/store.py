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
            out.append({k: s[k] for k in ("id", "name", "updated")} | {"versions": len(s["versions"])})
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

    def status(self, text):
        self.live["status"] = text; self.send("status", text=text)

    def version(self, n):
        if not any(v["n"] == n for v in self.state["versions"]):
            raise KeyError(n)
        return self.dir / f"v{n}"

    def input_files(self):
        return {p.name: p for p in sorted((self.dir / "inputs").iterdir())}
