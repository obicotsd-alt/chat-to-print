"""Which AI answers the chat: Claude through the owner's plan, Claude through an API key, or a model on the local network.
It is chosen on the page and applies to everyone, from the next message on."""
import json, os

import store

FILE = store.ROOT / "ai.json"
TOKEN = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip()
KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
saved = json.loads(FILE.read_text()) if FILE.exists() else {}   # use, and local: url, key, model
first = (os.environ.get("CLAUDE_USE") or "").strip().lower()
if first not in ("", "plan", "api"):
    raise SystemExit("CLAUDE_USE in .env must be plan or api.")


def ready(use):
    return bool({"plan": TOKEN, "api": KEY, "local": saved.get("local")}.get(use))


def use():
    """The AI in use, or None if nothing is set up yet."""
    return next((u for u in (saved.get("use"), first, "plan", "api", "local") if u and ready(u)), None)


def save(**changes):
    saved.update(changes); store.write(FILE, json.dumps(saved)); FILE.chmod(0o600)


def public():
    """What the page may know. The local key stays here."""
    l = saved.get("local")
    return {"use": use(), "plan": ready("plan"), "api": ready("api"), "local": l and {"url": l["url"], "model": l["model"], "has_key": bool(l.get("key"))}}
