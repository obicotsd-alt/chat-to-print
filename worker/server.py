"""Internal service that runs model scripts and the slicer. Only the app container can reach it.

Model scripts are written by an AI from a chat, so treat them as untrusted: this container has no
internet, no API key, no password and no saved data, and each script gets time and memory limits.
"""
import base64, json, os, resource, signal, subprocess, sys, tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Semaphore

import slicer

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT = int(os.environ.get("BUILD_TIMEOUT") or 150)
MEMORY = int(os.environ.get("BUILD_MEMORY_MB") or 4096) << 20
busy = Semaphore(int(os.environ.get("WORKER_JOBS") or 2))


def limits():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT * 4, TIMEOUT * 4))
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 << 20, 256 << 20))


def build(job):
    with tempfile.TemporaryDirectory() as t:
        open(f"{t}/model.py", "w").write(job["code"]); os.mkdir(f"{t}/inputs")
        for name, data in job.get("inputs", {}).items():
            open(f"{t}/inputs/{os.path.basename(name)}", "wb").write(base64.b64decode(data))
        env = {"PATH": os.environ["PATH"], "HOME": t, "OPENBLAS_NUM_THREADS": "2", "OMP_NUM_THREADS": "2", "PART_NAME": str(job.get("name") or "")[:80].replace("\0", "")}
        cmd = [sys.executable, f"{HERE}/build.py", t] + (["--script-only"] if job.get("script_only") else [])
        p = subprocess.Popen(cmd, env=env, cwd=t, preexec_fn=limits, start_new_session=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        try:
            log = p.communicate(timeout=TIMEOUT)[0]
        except subprocess.TimeoutExpired:
            log = None
        try:
            os.killpg(p.pid, signal.SIGKILL)   # and anything the script left running
        except ProcessLookupError:
            pass
        p.wait()
        if log is None:
            return {"ok": False, "log": f"The script took longer than {TIMEOUT} seconds and was stopped."}
        done = p.returncode == 0 and (job.get("script_only") or os.path.exists(f"{t}/preview.png"))
        if not done:
            return {"ok": False, "log": log[-4000:] or f"The script stopped with code {p.returncode}, often from running out of memory."}
        files = {n: base64.b64encode(open(f"{t}/{n}", "rb").read()).decode()
                 for n in ("model.stl", "model.step", "view.json", "preview.png", "thumb.png") if os.path.exists(f"{t}/{n}")}
        return {"ok": True, "log": log[-4000:], "files": files}


def do_slice(job):
    try:
        data, info = slicer.slice_stl(base64.b64decode(job["stl"]), job.get("name", "model"), job.get("options", {}), job.get("printer"), job.get("mine", {}))
        return {"ok": True, "file": base64.b64encode(data).decode(), "info": info}
    except (slicer.SliceError, ValueError) as e:
        return {"ok": False, "log": str(e)}


def options(job):
    return slicer.options(job.get("printer"), job.get("stock", True), job.get("mine", {}))


def profiles(job):
    try:
        return {"ok": True, **slicer.read_profiles(job["name"], base64.b64decode(job["data"]), job.get("mine", {}))}
    except slicer.SliceError as e:
        return {"ok": False, "log": f"{e}."}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body):
        body = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        out = {"/options": slicer.options, "/printers": lambda: {"printers": slicer.printers(), "default": slicer.PRINTER}}.get(self.path)
        self.reply(200, out()) if out else self.reply(404, {})

    def do_POST(self):
        job = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        work = {"/build": build, "/slice": do_slice, "/options": options, "/profiles": profiles}.get(self.path)
        if not work:
            return self.reply(404, {})
        if self.path in ("/build", "/slice"):
            with busy:
                result = work(job)
        else:
            result = work(job)
        self.reply(200, result)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
