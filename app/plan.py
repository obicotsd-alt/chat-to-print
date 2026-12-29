"""Runs the chat through Claude Code, signed in with the owner's own Claude plan, instead of the API.

Each message starts Claude Code once. It gets none of its built-in tools, so it can't touch files or run
commands here; it only gets this app's design tools, over a link that works for that one message.
"""
import asyncio, json, os, secrets, signal, uuid

import agent
import ai
import store

TOKEN = ai.TOKEN
HOME = store.ROOT / "claude"
WORK = HOME / "empty"
IDLE = 1800   # seconds without a word before giving up; a build can take a few minutes
LIMITS = {"five_hour": "5-hour", "seven_day": "weekly", "seven_day_opus": "weekly Opus", "seven_day_sonnet": "weekly Sonnet"}
jobs = {}   # link secret -> Job, while a message is being handled


class PlanError(Exception):
    def __init__(self, text, resets=None):
        super().__init__(text); self.resets = resets


class Job:
    def __init__(self, d):
        self.d, self.key, self.lock, self.running, self.steps = d, secrets.token_urlsafe(32), asyncio.Lock(), set(), 0
        self.good_draft = d.draft

    async def call(self, name, args):
        async with self.lock:
            self.steps += 1
            if self.steps > agent.MAX_STEPS:
                return "That's enough steps for one message. Reply to the person now with where things stand.", True
            out = await agent.run_tool(self.d, name, args); self.good_draft = self.d.draft
            self.d.status("Thinking"); return out


async def link(key, m):
    """Claude Code asks for its tools and calls them here (the MCP protocol). None means no answer is due."""
    job = jobs.get(key)
    if not job:
        raise KeyError(key)
    if "id" not in m:
        return None
    ask, p = m.get("method"), m.get("params") or {}
    if ask == "initialize":
        result = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}}, "serverInfo": {"name": "design", "version": "1"}}
    elif ask == "tools/list":
        result = {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]} for t in agent.TOOLS]}
    elif ask == "ping":
        result = {}
    elif ask == "tools/call" and p.get("name") in {t["name"] for t in agent.TOOLS}:
        work = asyncio.create_task(job.call(p["name"], p.get("arguments"))); job.running.add(work)
        try:
            out, failed = await work
        except asyncio.CancelledError:
            out, failed = "Stopped by the person.", True
        except Exception as e:
            out, failed = f"The tool broke: {type(e).__name__}: {e}", True
        finally:
            job.running.discard(work)
        blocks = [agent.text(out)] if isinstance(out, str) else out
        result = {"isError": failed, "content": [b if b["type"] == "text" else {"type": "image", "data": b["source"]["data"], "mimeType": b["source"]["media_type"]} for b in blocks]}
    else:
        return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "Not available."}}
    return {"jsonrpc": "2.0", "id": m["id"], "result": result}


def chats(session):
    return list((HOME / "projects").glob(f"*/{session}*")) if session else []


def forget(d):
    """Deletes Claude Code's record of a design's chat, when the design is deleted."""
    import shutil
    p = d.dir / "plan.json"
    for f in chats(json.loads(p.read_text())["session"]) if p.exists() else []:
        shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)


def room(id):
    p = store.ROOT / "designs" / id / "plan.json"
    return sum(store.room(f) for f in chats(json.loads(p.read_text())["session"])) if p.exists() else 0


def mark(d):
    """Where this design's chat with Claude Code is now, so that an edited message can go back to it."""
    p = d.dir / "plan.json"; s = json.loads(p.read_text())["session"] if p.exists() else None
    f = next((f for f in chats(s) if f.suffix == ".jsonl"), None); return [s, f.stat().st_size] if f else None


def rewind(d, to):
    """Claude Code only ever adds to its record of a chat, so cutting it back to its old length is how it was then."""
    f = next((f for f in chats(to[0]) if f.suffix == ".jsonl"), None) if to and (mark(d) or [None])[0] == to[0] else None
    if f and f.stat().st_size >= to[1]:
        os.truncate(f, to[1])
    else:
        forget(d)


def setup(d):
    """What this design's chat with Claude Code started with, and whether that chat still exists."""
    p = d.dir / "plan.json"; s = json.loads(p.read_text()) if p.exists() else None
    if s and any(f.suffix == ".jsonl" for f in chats(s["session"])):
        return s, True
    s = {"session": str(uuid.uuid4()), "system": agent.SYSTEM, "model": agent.MODEL, "effort": agent.EFFORT}
    p.write_text(json.dumps(s)); return s, False


def limits(d, info):
    windows = info.get("unifiedWindows") or {}
    used = {LIMITS.get(k, k.replace("_", " ")): [round(100 * w["utilization"]), w.get("resetsAt")] for k, w in windows.items() if isinstance(w.get("utilization"), (int, float))}
    d.state["plan"] = {"used": used, "extra": bool(info.get("isUsingOverage"))}; d.send("plan", plan=d.state["plan"])


async def talk(d, content):
    s, known = setup(d); job = Job(d); jobs[job.key] = job; WORK.mkdir(parents=True, exist_ok=True)
    tools = {"mcpServers": {"design": {"type": "http", "url": f"http://127.0.0.1:8080/mcp/{job.key}"}}}
    command = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
               "--system-prompt", s["system"], "--model", s["model"], "--effort", s["effort"], "--resume" if known else "--session-id", s["session"],
               "--tools", "", "--strict-mcp-config", "--mcp-config", json.dumps(tools), "--allowedTools", "mcp__design", "--permission-mode", "dontAsk",
               "--setting-sources", "", "--settings", json.dumps({"cleanupPeriodDays": 36500}), "--disable-slash-commands"]
    # Only what it needs: not the site password, and not an API key, which it would use instead of the plan.
    env = {"PATH": os.environ["PATH"], "HOME": "/tmp", "CLAUDE_CONFIG_DIR": str(HOME), "CLAUDE_CODE_OAUTH_TOKEN": TOKEN, "DISABLE_AUTOUPDATER": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "MCP_TOOL_TIMEOUT": "1000000", "MCP_TIMEOUT": "30000"}
    env |= {k: os.environ[k] for k in ("ANTHROPIC_BASE_URL", "HTTPS_PROXY", "NO_PROXY") if os.environ.get(k)}
    p = None
    try:
        p = await asyncio.create_subprocess_exec(*command, env=env, cwd=WORK, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT, limit=256 << 20, start_new_session=True)
        p.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode())
        await p.stdin.drain(); p.stdin.close()
        result, other, trouble = None, "", None
        while line := await asyncio.wait_for(p.stdout.readline(), IDLE):
            try:
                e = json.loads(line); kind = e["type"]
            except (ValueError, KeyError, TypeError):
                other = (other + line.decode(errors="replace"))[-500:]; continue
            if kind == "stream_event":
                hear(d, e["event"])
            elif kind == "rate_limit_event":
                limits(d, e.get("rate_limit_info") or {})
            elif kind == "assistant" and e.get("error"):
                trouble = e
            elif kind == "result":
                result = e
        await p.wait()
        if trouble or not result or result.get("is_error"):
            raise explain(trouble or {}, result or {}, other)
    except asyncio.TimeoutError:
        raise PlanError("Claude Code stopped answering. Please try again.")
    except FileNotFoundError:
        raise PlanError("Claude Code isn't installed in this container. Rebuild it with docker compose up -d --build.")
    finally:
        jobs.pop(job.key, None)
        for t in list(job.running):
            t.cancel()
        if p and p.returncode is None:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await p.wait()
        d.draft = job.good_draft


def hear(d, e):
    """Passes Claude's words on to the page as they arrive."""
    if e["type"] == "message_start":
        d.live["text"] = ""
    elif e["type"] == "content_block_start":
        kind = e["content_block"]["type"]
        d.status({"thinking": "Thinking", "tool_use": "Drawing the model", "text": "Writing"}.get(kind, d.live["status"])); d.call_starts(e["content_block"].get("name", ""))
    elif e["type"] == "content_block_delta" and e["delta"]["type"] == "input_json_delta":
        d.call_goes_on(e["delta"]["partial_json"])
    elif e["type"] == "content_block_delta" and e["delta"]["type"] == "text_delta":
        d.live["text"] += e["delta"]["text"]; d.send("text", text=e["delta"]["text"])
    elif e["type"] == "message_stop":
        said = d.live["text"].strip()
        if said:
            d.say({"role": "assistant", "text": said})
        d.live["text"] = ""; d.send("text_done")


def explain(e, result, other):
    code = e.get("api_error_status") or result.get("api_error_status"); info = (e.get("api_error_params") or {}).get("rate_limit_info") or {}
    if e.get("api_error") == "usage_limit_reached" or info:
        name = LIMITS.get(info.get("rateLimitType"), "usage")
        return PlanError(f"You've reached your Claude plan's {name} limit. You can still view, measure, slice and print.", info.get("resetsAt"))
    if code in (401, 403) or e.get("error") == "authentication_failed":
        return PlanError("Claude didn't accept your plan's token. Run `claude setup-token` again and put the new token in .env on the server, then run docker compose up -d.")
    if code in (429, 529):
        return PlanError("Claude is busy right now. Wait a minute and try again.")
    why = result.get("result") or "; ".join(result.get("errors") or []) or other.strip() or "no reason given"
    return PlanError(f"Claude Code couldn't answer: {why[-400:]}")
