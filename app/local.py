"""Runs the chat through a model on another computer on the network: LM Studio, Ollama, or anything else
that offers the OpenAI chat API. Such models remember less, so older pictures and messages are dropped when needed."""
import asyncio, json, re, uuid
from urllib.parse import urlsplit

import httpx

import agent
import ai
import store

MAX_STEPS = 12  # a small model that hasn't got there by then is going in circles
ROOM = 16000   # tokens a model should be able to hold: the instructions alone take about 4000
blind = set()  # models that turned out not to accept pictures

# Small models know build123d poorly, so they also get examples to copy from. tests/test_examples.py builds every one.
EXAMPLES = """

# Examples that work
Start from the closest example and change its sizes and shapes. Use only build123d calls you see here or are sure exist.
- `a + b` joins, `a - b` cuts, `Pos(x, y, z) * shape` moves, `Rot(x, y, z) * shape` turns, in degrees.
- Pieces become one part only if they overlap. Push each piece 1 mm or more into the one it joins; touching isn't enough.
- Join all the outside shapes first. Cut the hollow and the holes last.
- If a build reports more than 1 separate body, a piece is floating: move it so that it overlaps. If the same problem comes back twice, write a new, simpler script with build_model.

A mug with a handle:
```python
from build123d import *

HEIGHT, OUTER, WALL, FLOOR = 100, 80, 3, 4
REACH, TALL, THICK, WIDE = 30, 70, 9, 14

R = OUTER / 2
UP = (Align.CENTER, Align.CENTER, Align.MIN)
body = Cylinder(R, HEIGHT, align=UP)
ring = Ellipse(REACH, TALL / 2) - Ellipse(REACH - THICK, TALL / 2 - THICK)
handle = Pos(R, 0, HEIGHT / 2) * Rot(90, 0, 0) * extrude(ring, WIDE / 2, both=True)
hollow = Pos(0, 0, FLOOR) * Cylinder(R - WALL, HEIGHT, align=UP)
result = body + handle - hollow
```

An open box with rounded corners:
```python
from build123d import *

L, W, H, WALL, CORNER = 80, 50, 30, 2, 5

box = extrude(RectangleRounded(L, W, CORNER), H)
hollow = Pos(0, 0, WALL) * extrude(RectangleRounded(L - 2 * WALL, W - 2 * WALL, CORNER - WALL), H)
result = box - hollow
```

An L-shaped bracket with screw holes:
```python
from build123d import *

L, W, H, T, HOLE = 40, 30, 40, 4, 4.5

CORNER = (Align.MIN, Align.CENTER, Align.MIN)
part = Box(L, W, T, align=CORNER) + Box(T, W, H, align=CORNER)
for y in (-8, 8):
    part -= Pos(L * 0.65, y, T / 2) * Cylinder(HOLE / 2, 3 * T)
    part -= Pos(T / 2, y, H * 0.65) * Rot(0, 90, 0) * Cylinder(HOLE / 2, 3 * T)
result = part
```"""


class LocalError(Exception):
    pass


def address(raw):
    """Turns what someone typed, such as 192.168.1.50:1234, into the API's address."""
    raw = str(raw).strip().rstrip("/"); raw = raw if "://" in raw else f"http://{raw}"
    try:
        u = urlsplit(raw); host, _ = u.hostname, u.port
    except ValueError:
        host = None
    if not host or u.scheme not in ("http", "https") or u.username or u.query or u.fragment:
        raise LocalError("That isn't an address. Use one like http://192.168.1.50:1234.")
    if host in ("localhost", "::1", "0.0.0.0") or host.startswith("127."):
        raise LocalError(f"{host} would mean the server this site runs on. Use the other computer's network address, like http://192.168.1.50:1234.")
    path = re.sub(r"/(chat/completions|models)$", "", u.path)
    return f"{u.scheme}://{u.netloc}{path or '/v1'}"


def connect(key):
    return httpx.AsyncClient(timeout=httpx.Timeout(1800, connect=8), trust_env=False, headers={"Authorization": f"Bearer {key}"} if key else {})


def unreachable(url):
    return LocalError(f"Couldn't connect to {urlsplit(url).netloc}. Check that the AI server is running there, that it accepts connections from the network, and that the computer's firewall allows them.")


async def models(url, key):
    """The models on offer, with what Unsloth, LM Studio or Ollama says about each."""
    root = url.removesuffix("/v1"); known = {}

    async def ask(method, address, **k):
        try:
            r = await http.request(method, address, timeout=15, **k); out = r.json() if r.status_code == 200 else None; return out if isinstance(out, dict) else None
        except (httpx.HTTPError, ValueError):
            return None
    async with connect(key) as http:
        try:
            r = await http.get(f"{url}/models", timeout=15); rows = r.json()["data"] if r.status_code == 200 else None; names = None if rows is None else [str(m["id"]) for m in rows]
        except httpx.HTTPError:
            raise unreachable(url)
        except (ValueError, KeyError, TypeError):
            names = None
        if names is None:
            raise LocalError("That AI server wants a key, or a different one." if r.status_code in (401, 403) else "Something answered there, but it isn't an AI server with the OpenAI chat API.")
        unsloth = any("loaded" in m for m in rows)   # it says everything in the list itself
        for m in rows if unsloth else []:
            can = m.get("capabilities") or {}
            known[m["id"]] = {"kind": m.get("task") or "llm", "tools": can.get("tools"), "pictures": can.get("vision"), "room": m.get("context_length") if m.get("loaded") else None,
                              "loaded": bool(m.get("loaded")), "load_first": not m.get("loaded")}
        lm = None if unsloth else await ask("GET", f"{root}/api/v1/models")
        for m in (lm or {}).get("models") or []:
            can = m.get("capabilities") or {}; loaded = m.get("loaded_instances") or []
            info = {"kind": m.get("type"), "tools": can.get("trained_for_tool_use"), "pictures": can.get("vision")}
            known[m.get("key")] = info
            for i in loaded:
                known[i.get("id")] = info | {"room": (i.get("config") or {}).get("context_length"), "loaded": True}
                known[m.get("key")] = known[i.get("id")]
        if not unsloth and not lm and await ask("GET", f"{root}/api/version"):   # Ollama
            shows = await asyncio.gather(*(ask("POST", f"{root}/api/show", json={"model": n}) for n in names[:40]))
            running = {m.get("name"): m.get("context_length") for m in ((await ask("GET", f"{root}/api/ps")) or {}).get("models") or []}
            for n, s in zip(names, shows):
                can = (s or {}).get("capabilities")
                if can is not None:
                    known[n] = {"kind": "llm" if "completion" in can else "embedding", "tools": "tools" in can, "pictures": "vision" in can, "room": running.get(n), "loaded": n in running}
    out = [{"id": n, **{k: v for k, v in known.get(n, {}).items() if k != "kind"}} for n in names if known.get(n, {}).get("kind") in (None, "llm") and "embed" not in n.lower()]
    if not out:
        raise LocalError("That AI server has no chat models yet. Download one there first.")
    return sorted(out, key=lambda m: (not m.get("loaded"), m.get("tools") is False, m["id"].lower()))


# ---- The chat. The history is kept in the OpenAI format, one file per design.
def convert(blocks):
    return [{"type": "text", "text": b["text"]} if b["type"] == "text" else {"type": "image_url", "image_url": {"url": f"data:{b['source']['media_type']};base64,{b['source']['data']}"}} for b in blocks]


def request(history, pictures):
    """The messages to send: only the last two with pictures keep them, and neighbours from the person are joined."""
    keep = [i for i, m in enumerate(history) if isinstance(m["content"], list) and any(b["type"] == "image_url" for b in m["content"])][-2:] if pictures else []
    out = [{"role": "system", "content": agent.SYSTEM + EXAMPLES}]
    for i, m in enumerate(history):
        if isinstance(m["content"], list):
            gone = "(an earlier picture)" if pictures else "(There was a picture here, but you can't see pictures. If you need something from it, ask.)"
            blocks = [b if b["type"] == "text" or i in keep else {"type": "text", "text": gone} for b in m["content"]]
            if m["role"] == "user" and out[-1]["role"] == "user":
                blocks = out.pop()["blocks"] + blocks
            m = {"role": m["role"], "blocks": blocks}
        out.append(m)
    return [{"role": m["role"], "content": m["blocks"] if any(b["type"] != "text" for b in m["blocks"]) else "\n\n".join(b["text"] for b in m["blocks"])} if "blocks" in m else m for m in out]


def shorter(history):
    """Without the oldest exchange, or None if only the current one is left."""
    starts = [i for i, m in enumerate(history) if m.get("asked")]
    return history[starts[1]:] if len(starts) > 1 else None


async def answer(d, http, to, messages):
    """One request. Shows text as it arrives and returns the text and the tool calls."""
    body = {"model": to["model"], "stream": True, "messages": [{k: v for k, v in m.items() if k != "asked"} for m in messages],
            "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in agent.TOOLS]}
    said, calls, shown = "", {}, 0; d.live["text"] = ""
    async with http.stream("POST", f"{to['url']}/chat/completions", json=body) as r:
        if r.status_code != 200:
            raise Refused(r.status_code, (await r.aread()).decode(errors="replace"))
        async for line in r.aiter_lines():
            if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                continue
            e = json.loads(line[5:])
            if e.get("error"):
                raise Refused(500, json.dumps(e["error"]))
            delta = ((e.get("choices") or [{}])[0]).get("delta") or {}
            for c in delta.get("tool_calls") or []:
                f = c.get("function") or {}; k = c.get("index", len(calls)); at = calls.setdefault(k, {"id": "", "name": "", "arguments": ""})
                at["id"] = c.get("id") or at["id"]; at["name"] = f.get("name") or at["name"]; at["arguments"] += f.get("arguments") or ""
                d.status("Drawing the model")
            if delta.get("content"):
                said += delta["content"]; clean = spoken(said)
                if len(clean) > shown:
                    d.status("Writing"); d.live["text"] += clean[shown:]; d.send("text", text=clean[shown:]); shown = len(clean)
    return re.sub(r"<think>.*?(</think>|$)", "", said, flags=re.S).strip(), [calls[k] for k in sorted(calls)]


def spoken(s):
    """The part to show so far: some models think out loud between <think> marks first."""
    s = re.sub(r"<think>.*?(</think>|$)", "", s, flags=re.S).lstrip()
    return re.sub(r"<[a-z]{0,5}$", "", s)


class Refused(Exception):
    def __init__(self, code, body):
        try:
            e = json.loads(body); e = e.get("error", e) if isinstance(e, dict) else e; body = e.get("message", body) if isinstance(e, dict) else e
        except ValueError:
            pass
        super().__init__(str(body)[:400]); self.code = code

    def full(self):
        return bool(re.search(r"context|too (long|many tokens)|n_ctx|token limit|exceed", str(self), re.I))


def history_file(d):
    return d.dir / "local.json"


async def talk(d, content):
    to = ai.saved["local"]; path = history_file(d); me = (to["url"], to["model"])
    history = json.loads(path.read_text()) if path.exists() else []
    history.append({"role": "user", "asked": True, "content": convert(content)}); store.write(path, json.dumps(history)); kept = d.draft; built = False
    try:
        async with connect(to.get("key")) as http:
            for _ in range(MAX_STEPS):
                d.status("Thinking")
                while True:
                    try:
                        said, calls = await answer(d, http, to, request(history, me not in blind)); break
                    except Refused as e:
                        if e.code in (401, 403):
                            raise LocalError("The AI server didn't accept the key. Open Local AI settings and enter it again.")
                        less = shorter(history) if e.full() else None
                        if less:
                            history = less; continue
                        if not e.full() and me not in blind and "image_url" in json.dumps(request(history, True)):
                            blind.add(me); continue   # it may be the pictures: try without
                        if e.full():
                            raise LocalError(f"This is too much for {to['model']} to hold at once. Load it with a longer context, at least {ROOM} tokens, or use a different model.")
                        blind.discard(me); raise LocalError(f"{to['model']} returned an error: {e}")
                d.live["text"] = ""
                if said:
                    d.say({"role": "assistant", "text": said})
                d.send("text_done")
                if not calls:
                    if not said:
                        raise LocalError(f"{to['model']} gave an empty answer. Try again, or pick a different model.")
                    history.append({"role": "assistant", "content": said}); store.write(path, json.dumps(history))
                    if "```" in said and not built:
                        return "This model wrote a script in the chat instead of building it. Pick a model that supports tool use in Local AI settings."
                    return None
                step = [{"role": "assistant", "content": said, "tool_calls": []}]; pictures = []
                for c in calls:
                    id = c["id"] or f"call_{uuid.uuid4().hex[:12]}"
                    try:
                        args = json.loads(c["arguments"] or "{}")
                    except ValueError:
                        args = None
                    out, failed = await agent.run_tool(d, c["name"], args) if c["name"] in {t["name"] for t in agent.TOOLS} else (f"There is no tool called {c['name']}.", True)
                    built = built or (not failed and c["name"] in ("build_model", "edit_model")); blocks = [agent.text(out)] if isinstance(out, str) else out
                    step[0]["tool_calls"].append({"id": id, "type": "function", "function": {"name": c["name"], "arguments": json.dumps(args if isinstance(args, dict) else {})}})
                    step.append({"role": "tool", "tool_call_id": id, "content": ("Error: " if failed else "") + "\n".join(b["text"] for b in blocks if b["type"] == "text")})
                    pictures += [b for b in blocks if b["type"] == "image"]
                if pictures:   # this API has no pictures in tool results
                    step.append({"role": "user", "content": convert([agent.text("[Note from the app]\nThe picture that goes with that result:"), *pictures])})
                history += step; kept = d.draft; store.write(path, json.dumps(history))
        return f"{to['model']} didn't finish this in {MAX_STEPS} steps, so I paused. Say \"continue\" to let it try more, describe the part in smaller steps, or switch to a stronger AI at the top right."
    except httpx.ConnectError:
        raise unreachable(to["url"])
    except httpx.TimeoutException:
        raise LocalError(f"{to['model']} took too long to answer.")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise LocalError(f"The connection to {to['model']} broke off ({type(e).__name__}). Please try again.")
    finally:
        d.draft = kept
