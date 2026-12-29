"""The ZIP for carrying on in a CAD program: every version as a solid, its script, and what changed when."""
import re, tempfile, time, zipfile

GUIDE = """{name}, version {n}
{line}

WHAT TO OPEN
{main}
In history/     Every version, in case you want to start from an earlier one.
In scripts/     How each version was made. The main sizes are at the top of each script. They are
                written for build123d (https://build123d.readthedocs.io). A script that says
                "from models import" also needs worker/models.py from Chat to Print beside it.

Everything is in millimetres.

A STEP file is a true solid with exact faces and round holes. It holds the finished shape, not the
steps that led to it, so there are no sketches or timeline: push, pull, cut and add to it directly.

BRINGING YOUR CHANGES BACK
Export your part as STEP, or as STL from Tinkercad. In Chat to Print, open this design, press
"Download & edit", then "Add your edited file". It becomes the next version.

WHAT CHANGED
{changes}
"""


def changes(d):
    """One paragraph for each version: what it is, what was asked for, and its size."""
    asked, last = {}, ""
    for i in d.state["chat"]:
        if i["role"] == "user":
            last = " ".join(i["text"].split())
        elif i["role"] == "build":
            asked[i["n"]] = last
    out, before = [], None
    for v in d.state["versions"]:
        s = v["stats"]; now = (s["size"], s["volume_cm3"])
        lines = [f"Version {v['n']}, {time.strftime('%Y-%m-%d %H:%M', time.gmtime(v['created']))} UTC: {v['summary']}"]
        if v.get("from"):
            lines.append(f"  Changed by hand, starting from version {v['from']}")
        elif asked.get(v["n"]) or v.get("asked"):
            lines.append(f"  Asked for: {(asked.get(v['n']) or v['asked'])[:300]}")
        lines.append("  Size: " + " x ".join(f"{x:.2f}" for x in s["size"]) + f" mm, volume {s['volume_cm3']} cm3" + (" (same as the version before)" if now == before else ""))
        if not v.get("step"):
            lines.append("  A mesh, so there is no STEP file")
        out.append("\n".join(lines)); before = now
    return "\n\n".join(out)


def pack(d, n, slug):
    """Writes the ZIP to a temporary file and returns it, ready to read."""
    d.version(n); out = tempfile.TemporaryFile(); top = f"{slug}-v{n}"
    scripts = [(d.dir / f"v{v['n']}" / "model.py").read_text() for v in d.state["versions"]]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        for v, script in zip(d.state["versions"], scripts):
            k = v["n"]; folder = d.dir / f"v{k}"; kind = "step" if v.get("step") else "stl"
            if k == n:
                step = v.get("step")
                for f in ("step", "stl") if step else ("stl",):
                    z.write(folder / f"model.{f}", f"{top}/{top}.{f}")
                main = (f"{top}.step   For Fusion, FreeCAD, Onshape and most other CAD programs.\n" if step else "") + f"{top}.stl    For Tinkercad" + ("." if step else ", or to insert into a CAD program as a mesh. This version has no exact solid.")
            z.write(folder / f"model.{kind}", f"{top}/history/{slug}-v{k}.{kind}")
            z.writestr(f"{top}/scripts/{slug}-v{k}.py", script)
        for name, path in d.input_files().items():
            if any(f"inputs/{name}" in s for s in scripts):
                z.write(path, f"{top}/scripts/inputs/{name}")
        name = d.state["name"]
        guide = GUIDE.format(name=name, n=n, line="=" * (len(name) + len(f", version {n}")), main=main, changes=changes(d))
        z.writestr(f"{top}/START HERE.txt", re.sub(r"\r?\n", "\r\n", guide).encode("utf-8-sig"))   # so that Notepad shows it properly
    out.seek(0)
    return out
