"""The same app using the real Claude Code program with a (made-up) plan token, instead of an API key."""
import json, subprocess, urllib.error, urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, SHOTS = "http://localhost:8080", Path("shots"); SHOTS.mkdir(exist_ok=True)
seen = lambda: json.load(urllib.request.urlopen("http://localhost:7000"))
sh = lambda c: subprocess.run(["docker", "compose", "--project-directory", ".", "exec", "-T", "app", "sh", "-c", c], capture_output=True, text=True, check=True).stdout


def rewrite(page, old, new):
    mine = page.locator(".mine").filter(has_text=old).last; mine.hover(); mine.locator(".edit").click(); page.get_by_label("Your message", exact=True).fill(new); page.locator(".rewrite .primary").click()


def run(browser):
    page = browser.new_context(viewport={"width": 1360, "height": 850}).new_page(); errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
    say = lambda t: (page.fill("#text", t), page.click("#send"))
    idle = lambda: expect(page.locator("#status")).to_be_hidden(timeout=60000)
    page.goto(URL); page.fill("#password", "test-password"); page.click("#login button"); expect(page.locator("#app")).to_be_visible()

    # A design from the API days carries on, and Claude is told what was said before.
    page.click("#open-designs"); page.click("#design-list li:has-text('Two-hole plate'):has-text('2 versions') .open"); expect(page.locator("#versions button")).to_have_count(2)
    say("Do you remember this?"); expect(page.locator(".claude").last).to_have_text("I remember.", timeout=30000); idle()

    # A new design: the failed script is fixed, then changed in a second message, which continues the same chat.
    n = len(seen()); page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible(); say("A plate with two holes")
    expect(page.locator("#versions button")).to_have_count(1, timeout=60000); expect(page.locator(".claude strong")).to_have_text("60 mm plate", timeout=30000); idle()
    expect(page.locator("#cost")).to_have_text("5-hour limit 42% used"); page.screenshot(path=SHOTS / "plan.png")
    say("Make it longer"); expect(page.locator("#versions button")).to_have_count(2, timeout=60000); expect(page.locator("#size")).to_have_text("80.0 × 40.0 × 10.0 mm"); idle()
    say("Do you remember this?"); expect(page.locator(".claude").last).to_have_text("I remember.", timeout=30000); idle()

    # Stopping kills the work, and no version turns up afterwards. The chat still works.
    say("Do this slowly"); expect(page.locator("#status-text")).to_have_text("Building the model", timeout=20000); page.click("#stop"); expect(page.locator("#log .error").last).to_have_text("Stopped."); idle()
    assert "stream-json" not in sh("cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' ' '"), "Claude Code is still running"
    say("Do you remember this?"); expect(page.locator(".claude").last).to_have_text("I remember.", timeout=30000); idle(); expect(page.locator("#versions button")).to_have_count(2)

    # An edited message takes Claude Code's own record back too, and the chat goes on from there. So does one from before that was possible.
    rewrite(page, "Make it longer", "Tell me what was said"); expect(page.locator(".claude").last).to_have_text("You said: A plate with two holes / Tell me what was said", timeout=30000); idle(); expect(page.locator("#versions button")).to_have_count(2)
    say("Again, what was said"); expect(page.locator(".claude").last).to_have_text("You said: A plate with two holes / Tell me what was said / Again, what was said", timeout=30000); idle()
    id = page.url.split("#")[1]; sh(f"rm /data/designs/{id}/marks.json"); rewrite(page, "Again", "Now what was said"); expect(page.locator(".claude").last).to_have_text("You said: Now what was said", timeout=30000); idle()
    assert "Person: A plate with two holes" in json.dumps(seen()[-1]["messages"]), "it wasn't told what came before"
    say("Do this slowly"); expect(page.locator("#status-text")).to_have_text("Building the model", timeout=20000); rewrite(page, "slowly", "Make it longer"); expect(page.locator("#versions button")).to_have_count(3, timeout=60000); idle()

    # The plan, not a key, and only this app's tools.
    for s in seen()[n:]:
        assert s["auth"] == "Bearer made-up-token" and not s["key"], "it didn't use the plan"
        assert {x.split("__")[-1] for x in s["names"]} <= {"build_model", "edit_model", "run_script", "view_version", "DeferredToolPlaceholder"}, s["names"]
    say("Please use up the limit"); expect(page.locator("#log .error").last).to_contain_text("You've reached your Claude plan's 5-hour limit.", timeout=30000)
    expect(page.locator("#log .error").last).to_contain_text("It resets"); idle(); page.screenshot(path=SHOTS / "plan-limit.png")

    # The link Claude Code uses is closed to everyone else.
    try:
        urllib.request.urlopen(urllib.request.Request(URL + "/mcp/x", b'{"id":1,"method":"tools/list"}', {"Content-Type": "application/json"})); raise SystemExit("the tool link is open")
    except urllib.error.HTTPError as e:
        assert e.code == 404
    before = int(sh("ls /data/claude/projects/*/*.jsonl | wc -l")); page.on("dialog", lambda d: d.accept())
    page.click("#open-designs"); page.click("#design-list li >> nth=0 >> text=Delete"); page.wait_for_timeout(1500)
    assert int(sh("ls /data/claude/projects/*/*.jsonl | wc -l")) == before - 1, "the chat record stayed behind"
    assert not errors, errors


with sync_playwright() as P:
    b = P.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    try:
        run(b); print("plan mode passed")
    except BaseException:
        for i, c in enumerate(b.contexts):
            for pg in c.pages:
                pg.screenshot(path=SHOTS / f"plan-failed-{i}.png")
        raise
