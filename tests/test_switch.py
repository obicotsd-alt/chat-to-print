"""Switching between the plan, the API key and a model on the network, and models that aren't drawn around the middle."""
import json, re, urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, SHOTS = "http://localhost:8080", Path("shots"); SHOTS.mkdir(exist_ok=True)
get = lambda p="": json.load(urllib.request.urlopen("http://localhost:7000" + p))


def rewrite(page, old, new):
    mine = page.locator(".mine").filter(has_text=old).last; mine.hover(); mine.locator(".edit").click(); page.get_by_label("Your message", exact=True).fill(new); page.locator(".rewrite .primary").click()


def run(browser):
    ctx = browser.new_context(viewport={"width": 1360, "height": 850}); page = ctx.new_page(); errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
    say = lambda t: (page.fill("#text", t), page.click("#send"))
    idle = lambda: expect(page.locator("#status")).to_be_hidden(timeout=60000)
    said = lambda t: (expect(page.locator(".claude").last).to_have_text(t, timeout=30000), idle())
    page.goto(URL); page.fill("#password", "test-password"); page.click("#login button"); expect(page.locator("#app")).to_be_visible()
    page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible(); expect(page.locator("#ai")).to_have_value("plan")

    # The plan, then the key: the key is used, and it is told what was said before.
    say("A plate with two holes"); expect(page.locator("#versions button")).to_have_count(1, timeout=60000); idle()
    page.select_option("#ai", "api"); expect(page.locator("#cost")).to_have_text(""); say("Make it longer"); expect(page.locator("#versions button")).to_have_count(2, timeout=60000); idle()
    last = get()[-1]; assert last["auth"] == "Bearer not-a-real-key", "the key wasn't used"
    assert "A plate with two holes" in json.dumps(last["messages"][0]), "it wasn't told what came before"
    expect(page.locator("#cost")).to_contain_text("$0.0"); page.reload(); expect(page.locator("#ai")).to_have_value("api")

    # A model on the network: wrong addresses explain themselves, and choosing one shows what to watch out for.
    page.select_option("#ai", "local"); form = page.locator("#local-form"); expect(form).to_be_visible(); expect(page.locator("#ai")).to_have_value("api")
    find = lambda url, key="": (form.locator("[name=url]").fill(url), form.locator("[name=key]").fill(key), page.click("#find"))
    problem = page.locator("#local-error")
    find("localhost:1234"); expect(problem).to_contain_text("would mean the server this site runs on")
    find("fake:7001"); expect(problem).to_contain_text("Couldn't connect to fake:7001", timeout=20000)
    find("fake:7000"); expect(problem).to_contain_text("wants a key")
    find("fake:7000/unsloth/v1"); expect(form.locator("[name=model] option")).to_have_text(["awake-GGUF (loaded)", "asleep-GGUF"]); note = page.locator("#model-note")
    expect(note).to_contain_text("room for 8192 tokens"); expect(note).not_to_contain_text("photos"); page.screenshot(path=SHOTS / "unsloth.png"); form.locator("[name=model]").select_option("asleep-GGUF"); expect(note).to_contain_text("isn't loaded"); expect(note).not_to_contain_text("room for")
    find("fake:7000", "local-key"); expect(form.locator("[name=model] option")).to_have_text(["small-1 (loaded)", "chatty-1"]); expect(page.locator("#model-note")).to_contain_text("room for 4096 tokens")
    page.screenshot(path=SHOTS / "local-settings.png"); page.click("#use-local"); expect(form).to_be_hidden(); expect(page.locator("#ai")).to_have_value("local"); expect(page.locator("#ai option:checked")).to_have_text("Local: small-1")

    # It builds. The block was drawn far from the middle, and still sits in the middle of the plate, where it can be measured.
    n = len(get()); page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible(); say("A small block")
    expect(page.locator("#versions button")).to_have_count(1, timeout=60000); said("Your block is ready."); expect(page.locator("#name")).to_have_text("Block"); expect(page.locator("#size")).to_have_text("30.0 × 20.0 × 10.0 mm")
    assert page.evaluate("() => viewer.placed([100, 50, 0]).toArray().every(v => Math.abs(v) < 1e-3)"), "the model isn't in the middle of the plate"
    page.click("#measure"); page.click("[data-filter=face]"); page.click("[data-view='0,-0.001,1']"); page.wait_for_timeout(400)
    x, y = page.evaluate("() => viewer.screen([100, 50, 10])"); b = page.locator("#stage").bounding_box(); assert abs(x - b["width"] / 2) < 3 and abs(y - b["height"] / 2) < 12, (x, y, b)
    page.mouse.click(b["x"] + x, b["y"] + y); expect(page.locator("#readout")).to_contain_text("Flat face"); page.click("[data-view='1,-1.4,0.9']"); page.wait_for_timeout(300); page.screenshot(path=SHOTS / "local.png"); page.click("#measure")
    say("Do you remember?"); said("I remember.")
    rewrite(page, "Do you remember?", "Do you still remember?"); expect(page.locator(".mine").last).to_contain_text("still remember"); idle(); said("I remember."); asked = json.dumps(get("/local")[-1]["messages"]); assert "A small block" in asked and "still remember" in asked and "Do you remember?" not in asked, asked
    say("It is crowded"); said("There is room again.")
    say("Write a script"); expect(page.locator("#log .error").last).to_contain_text("supports tool use", timeout=20000); idle()
    assert len(get()) == n, "Claude was asked while the local AI was chosen"
    assert all(s["auth"] == "Bearer local-key" and s["model"] == "small-1" for s in get("/local"))

    # The key never comes back to the page, and doesn't go to another address. Then back to the plan.
    assert "local-key" not in page.evaluate("async id => { const r = (await fetch(`/api/designs/${id}/events`)).body.getReader(); return new TextDecoder().decode((await r.read()).value); }", page.url.split("#")[1])
    code = page.evaluate("async () => (await fetch('/api/ai/models', { method: 'POST', body: JSON.stringify({ url: 'http://fake:7000/other/v1' }) })).status"); assert code == 502, code
    phone = browser.new_context(**P.devices["Pixel 7"], storage_state=ctx.storage_state()).new_page(); phone.goto(page.url); expect(phone.locator("#ai")).to_have_value("local"); phone.wait_for_timeout(500)
    phone.screenshot(path=SHOTS / "phone-switch.png"); assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page is wider than the phone"
    page.select_option("#ai", "plan"); expect(phone.locator("#ai")).to_have_value("plan"); say("Do you remember this?"); said("I forgot.")
    assert get()[-1]["auth"] == "Bearer made-up-token" and "A small block" in json.dumps(get()[-1]["messages"])

    # What a Windows computer gets.
    win = browser.new_context(viewport={"width": 1360, "height": 850}, storage_state=ctx.storage_state()); win.add_init_script("Object.defineProperty(navigator, 'platform', { get: () => 'Win32' }); Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 10 });")
    w = win.new_page(); w.goto(page.url); expect(w.locator("#size")).to_contain_text("30.0"); w.click("#slice"); expect(w.locator("[name=filament]")).to_have_value("Generic PLA"); w.click("#go")
    expect(w.locator("#sliced a.primary")).to_have_attribute("href", re.compile(r"^bambustudio://open\?file=http%3A%2F%2F"), timeout=120000); expect(w.locator("#sliced")).to_contain_text("Windows installer"); w.screenshot(path=SHOTS / "windows.png")
    assert not errors, errors


with sync_playwright() as P:
    b = P.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    try:
        run(b); print("switching passed")
    except BaseException:
        for i, c in enumerate(b.contexts):
            for pg in c.pages:
                pg.screenshot(path=SHOTS / f"switch-failed-{i}.png")
        raise
