"""Stands in for the Claude API in tests: it streams canned replies in the API's format, and checks what it is sent."""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PLATE = """from build123d import *
L, W, T, HOLE = {L}, 40, 10, 10
with BuildPart() as p:
    Box(L, W, T)
    fillet(p.edges().filter_by(Axis.Z), 6)
    with Locations((15, 0, 0), (-15, 0, 0)): Hole(HOLE / 2)
result = p
"""
LID = "from build123d import *\nresult = [Pos(0, 0, 15) * Box(40, 30, 30), Pos(0, 0, 41) * Box(40, 30, 2)]\n"
DOME = """from build123d import Box, Pos
from models import sculpt
import numpy as np
result = sculpt(Pos(0, 0, 2.5) * Box(30, 30, 5), lambda x, y, z: np.where(z > 4.9, 2 * np.clip(1 - (x**2 + y**2) / 64, 0, 1), 0))
"""
seen = []


def plan(messages):
    """The blocks to answer with, chosen from the last thing said."""
    messages = [m for m in messages if m["role"] != "system"]   # Claude Code adds some of its own
    last = messages[-1]["content"]; last = [{"type": "text", "text": last}] if isinstance(last, str) else last
    if last[0]["type"] == "tool_result":
        if "Sculpted is off" in str(last[0]["content"]):
            return [("text", "Turn on Sculpted for that.")]
        if last[0].get("is_error"):
            return [("tool", "edit_model", {"summary": "Mounting plate", "edits": [{"old": "Hole(HOLE / 0)", "new": "Hole(HOLE / 2)"}]})]
        if "PROBLEM: 1 separate piece starts in mid-air, 40.0 mm above the bed" in str(last[0]["content"]):
            return [("text", "The lid is still in the air.")]
        assert any(b["type"] == "image" for b in (*last[0]["content"], *last)), "no picture of the model"
        if "models" in str(last[0]["content"]) or "slot" in str(messages[-3]["content"][-1].get("text")):
            return [("text", "The slot is in.")]
        return [("text", "Here is a **60 mm plate** with two holes:\n- 10 mm holes\n- 30 mm apart")]
    said = last[-1]["text"]
    if "remember" in said:
        everything = json.dumps(messages)
        return [("text", "I remember." if "Mounting plate" in everything and "Make it longer" in everything else "I forgot.")]
    if "what was said" in said:   # everything the person has asked for in this chat, as Claude sees it
        return [("text", "You said: " + " / ".join(b["text"] for m in messages if m["role"] == "user" and isinstance(m["content"], list) for b in m["content"] if b["type"] == "text" and not b["text"].startswith(("[Note", "<"))))]
    if "longer" in said:
        return [("text", "Making it longer."), ("tool", "edit_model", {"summary": "Longer, 80 mm", "version": 1, "edits": [{"old": "= 60,", "new": "= 80,"}]})]
    if "hovering" in said:
        return [("tool", "build_model", {"object": "Box with lid", "summary": "Box, lid above it", "code": LID})]
    if "ornate" in said:
        assert "Sculpted is o" in last[-2]["text"], "the switch wasn't mentioned"
        return [("tool", "build_model", {"object": "Ornate tile", "summary": "Tile with a dome", "code": DOME})]
    if "slowly" in said:
        return [("tool", "build_model", {"summary": "Never ends", "code": "while True: pass"})]
    if "slot" in said:
        assert "inputs/bracket.3mf" in last[0]["text"] and "Size 40.00 x 20.00 x 10.00" in last[1]["text"] and last[2]["type"] == "image", "the model wasn't opened"
        return [("tool", "edit_model", {"summary": "With a slot", "edits": [{"old": "import load", "new": "import load, cut\nfrom build123d import Box, Pos"},
                                                                           {"old": 'result = load("inputs/bracket.3mf")', "new": 'result = cut(load("inputs/bracket.3mf"), Pos(20, 0, 5) * Box(10, 6, 20))'}]})]
    if "photo" in said:
        assert last[0]["type"] == "image", "the photo is missing"
        return [("text", "I can see the photo.")]
    return [("tool", "build_model", {"object": "Two-hole plate", "summary": "Broken", "code": PLATE.format(L=60).replace("HOLE / 2", "HOLE / 0")})]


# ---- The same address also plays LM Studio, with a small model that sees no pictures and has little room.
OFF_CENTER = "from build123d import *\nresult = Pos(100, 50, 30) * Box(30, 20, 10)\n"
MODELS = {"models": [{"type": "embedding", "key": "words-1"}, {"type": "llm", "key": "small-1", "capabilities": {"vision": False, "trained_for_tool_use": True}, "loaded_instances": [{"id": "small-1", "config": {"context_length": 4096}}]},
                     {"type": "llm", "key": "chatty-1", "capabilities": {"vision": False, "trained_for_tool_use": False}, "loaded_instances": []}]}
UNSLOTH = {"object": "list", "data": [
    {"id": "asleep-GGUF", "loaded": False, "max_context_length": 131072, "capabilities": {"vision": True, "tools": True}}, {"id": "voice-GGUF", "loaded": False, "task": "text-to-speech"},
    {"id": "awake-GGUF", "loaded": True, "context_length": 8192, "max_context_length": 262144, "capabilities": {"vision": True, "tools": True}}]}
local = []


def local_answer(m):
    """An error text, or (text, tool call)."""
    if "image_url" in json.dumps(m):
        return "this model does not support images"
    last = m[-1]["content"]; everything = json.dumps(m)
    if m[-1]["role"] == "user" and "picture that goes with that result" in last:
        assert m[-2]["role"] == "tool" and "Size 30.00 x 20.00 x 10.00" in m[-2]["content"]
        return "<think>All good.</think>Your block is ready.", None
    if "crowded" in last:
        return "The number of tokens exceeds the context length" if "A small block" in last or sum(x["role"] == "user" for x in m) > 1 else ("There is room again.", None)
    if "remember" in last:
        return ("I remember." if "A small block" in everything else "I forgot."), None
    if "script" in last:
        return "```python\nresult = None\n```", None
    return "", ("build_model", {"summary": "Block", "code": OFF_CENTER})


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/v1/models", "/api/v1/models"):
            out, code = ({"data": [{"id": x["key"]} for x in MODELS["models"]]} if self.path == "/v1/models" else MODELS), 200 if self.headers.get("Authorization") == "Bearer local-key" else 401
        elif self.path == "/unsloth/v1/models":
            out, code = UNSLOTH, 200
        else:
            out, code = local if self.path == "/local" else seen, 200
        self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(out).encode())

    def do_local(self, body):
        local.append({"auth": self.headers.get("Authorization"), "messages": body["messages"], "model": body["model"]}); a = local_answer(body["messages"])
        self.send_response(400 if isinstance(a, str) else 200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        if isinstance(a, str):
            self.wfile.write(json.dumps({"error": a}).encode()); return
        deltas = [{"content": a[0][i:i + 5]} for i in range(0, len(a[0]), 5)]
        if a[1]:
            raw = json.dumps(a[1][1]); deltas.append({"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": a[1][0], "arguments": ""}}]})
            deltas += [{"tool_calls": [{"index": 0, "function": {"arguments": raw[i:i + 30]}}]} for i in range(0, len(raw), 30)]
        for x in deltas:
            self.wfile.write(f"data: {json.dumps({'choices': [{'index': 0, 'delta': x}]})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); m = body["messages"]
        if self.path == "/v1/chat/completions":
            return self.do_local(body)
        # The history must only ever grow, or real Claude rejects its own earlier thinking.
        setup = {k: body.get(k) for k in ("system", "tools", "model", "output_config")}
        kept = [s for s in seen if m[:len(s["messages"])] == s["messages"] and s["setup"] == setup]
        seen.append({"messages": m, "setup": setup, "grew": len(m) == 1 or bool(kept), "model": body["model"], "beta": self.headers.get("anthropic-beta"),
                     "fallbacks": body.get("fallbacks"), "key": self.headers.get("x-api-key"), "auth": self.headers.get("authorization"), "names": [t["name"] for t in body.get("tools", [])]})
        now = str(int(time.time()) + 7200)
        limit = {"status": "allowed", "reset": now, "representative-claim": "five_hour", "5h-status": "allowed", "5h-reset": now, "5h-utilization": "0.42"}
        if "use up the limit" in json.dumps(m[-3:]):
            out = json.dumps({"type": "error", "error": {"type": "rate_limit_error", "message": "Too much."}}).encode(); self.send_response(429)
            for k, v in (limit | {"status": "rejected", "5h-status": "rejected", "5h-utilization": "1.0"}).items():
                self.send_header("anthropic-ratelimit-unified-" + k, v)
            self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        self.send_response(200); self.send_header("Content-Type", "text/event-stream")
        for k, v in limit.items() if "oauth" in (self.headers.get("anthropic-beta") or "") else ():
            self.send_header("anthropic-ratelimit-unified-" + k, v)
        self.end_headers()
        names = {t["name"].split("__")[-1]: t["name"] for t in body.get("tools", [])}

        def send(type, **d):
            self.wfile.write(f"event: {type}\ndata: {json.dumps({'type': type, **d})}\n\n".encode()); self.wfile.flush()
        send("message_start", message={"id": f"msg_{len(seen)}", "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None, "stop_sequence": None,
                                       "usage": {"input_tokens": 2000, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 1000}})
        blocks = [("thinking",)] + plan(m)
        for i, b in enumerate(blocks):
            if b[0] == "thinking":
                send("content_block_start", index=i, content_block={"type": "thinking", "thinking": "", "signature": ""})
                send("content_block_delta", index=i, delta={"type": "signature_delta", "signature": f"sig{len(seen)}"})
            elif b[0] == "text":
                send("content_block_start", index=i, content_block={"type": "text", "text": ""})
                for k in range(0, len(b[1]), 12):
                    send("content_block_delta", index=i, delta={"type": "text_delta", "text": b[1][k:k + 12]})
            else:
                send("content_block_start", index=i, content_block={"type": "tool_use", "id": f"toolu_{len(seen)}", "name": names[b[1]], "input": {}})
                raw = json.dumps(b[2])
                for k in range(0, len(raw), 60):
                    send("content_block_delta", index=i, delta={"type": "input_json_delta", "partial_json": raw[k:k + 60]})
            send("content_block_stop", index=i)
        send("message_delta", delta={"stop_reason": "tool_use" if blocks[-1][0] == "tool" else "end_turn", "stop_sequence": None}, usage={"output_tokens": 300})
        send("message_stop")

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("0.0.0.0", 7000), Handler).serve_forever()
