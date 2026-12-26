"""Runs inside the app container: builds every example that local models are given to copy from."""
import asyncio, json, base64, re, sys
sys.path.insert(0, "/srv")
import agent, local


async def main():
    codes = re.findall(r"```python\n(.*?)```", local.EXAMPLES, re.S); assert len(codes) == 3, len(codes)
    for r in await asyncio.gather(*(agent.worker("/build", {"code": c}) for c in codes)):
        assert r["ok"], r["log"]
        s = json.loads(base64.b64decode(r["files"]["view.json"]))["stats"]; print(s["size"])
        assert s["bodies"] == 1 and s["watertight"] and s["fits_bed"], s
    print("every example builds as one solid part")

asyncio.run(main())
