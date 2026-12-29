"""Which printers people have, and the profiles they brought. Shared by everyone on the site, like the choice of AI.
Until someone chooses, the printer in .env is used, with Bambu's stock profiles."""
import json

import store

FILE, OWN = store.ROOT / "printers.json", store.ROOT / "profiles.json"
KINDS = ("machine", "process", "filament")
read = lambda f, empty: json.loads(f.read_text()) if f.exists() else empty
saved = read(FILE, {})   # chosen: [{name, stock}], and use: the name of the one to design for
own = read(OWN, [])      # each {kind, name, printers, profile}


class Refused(Exception):
    pass


def mine():
    out = {k: {} for k in KINDS}
    for p in own:
        out[p["kind"]][p["name"]] = p["profile"]
    return out


def job(name=None):
    """What the worker needs to know about a printer: one that was chosen, or else the one in use."""
    chosen = saved.get("chosen") or []
    p = next((c for c in chosen if c["name"] == (name or saved.get("use"))), None)
    if name and chosen and not p:
        raise Refused("That printer isn't one of yours any more. Close this window and open it again.")
    return {"printer": p and p["name"], "stock": p["stock"] if p else True, "mine": mine()}


def public():
    return {"chosen": saved.get("chosen") or [], "use": saved.get("use"), "own": [{k: p[k] for k in ("kind", "name", "printers")} for p in own]}


def choose(chosen, use, known):
    """known: every printer profile there is, stock or their own."""
    if not isinstance(chosen, list) or not chosen or not all(isinstance(c, dict) and c.get("name") in known for c in chosen):
        raise Refused("Choose at least one printer.")
    chosen = list({c["name"]: {"name": c["name"], "stock": bool(c.get("stock"))} for c in chosen}.values())
    saved.update(chosen=chosen, use=use if use in [c["name"] for c in chosen] else chosen[0]["name"]); store.write(FILE, json.dumps(saved))


def use(name):
    if name not in [c["name"] for c in saved.get("chosen") or []]:
        raise Refused("That printer isn't one of yours any more. Close this window and open it again.")
    saved["use"] = name; store.write(FILE, json.dumps(saved))


def add(profiles):
    """Keeps new profiles. One with the same name and kind replaces the older one."""
    new = {(p["kind"], p["name"]) for p in profiles}; kept = [p for p in own if (p["kind"], p["name"]) not in new] + profiles
    if len(kept) > 300:
        raise Refused("That's more than 300 profiles. Remove some first.")
    own[:] = sorted(kept, key=lambda p: (KINDS.index(p["kind"]), p["name"].lower())); store.write(OWN, json.dumps(own))


def remove(kind, name):
    chosen = saved.get("chosen") or []
    if kind == "machine" and name in [c["name"] for c in chosen]:
        raise Refused("This printer is in use. Untick it and save first.")
    child = next((p["name"] for p in own if p["profile"].get("inherits") == name and p["kind"] == kind and p["name"] != name), None)
    if child:
        raise Refused(f"{child} builds on this profile. Remove that one first.")
    own[:] = [p for p in own if (p["kind"], p["name"]) != (kind, name)]; store.write(OWN, json.dumps(own))
