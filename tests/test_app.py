"""Uses the running containers the way a person would, in a real browser at computer and phone size."""
import io, json, re, sys, time, urllib.error, urllib.request, zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, PASSWORD = "http://localhost:8080", "test-password"
SHOTS = Path("shots"); SHOTS.mkdir(exist_ok=True)


def status(path, **k):
    try:
        return urllib.request.urlopen(urllib.request.Request(URL + path, **k)).status
    except urllib.error.HTTPError as e:
        return e.code


def click_at(page, p):
    """Clicks the spot on the page where the model point p is drawn."""
    x, y = page.evaluate("p => window.viewer.screen(p)", p); b = page.locator("#stage").bounding_box()
    page.mouse.click(b["x"] + x, b["y"] + y)


def hover_at(page, p):
    """Moves the mouse there without clicking, and says what lit up."""
    x, y = page.evaluate("p => window.viewer.screen(p)", p); b = page.locator("#stage").bounding_box(); page.mouse.move(b["x"] + x - 3, b["y"] + y); page.mouse.move(b["x"] + x, b["y"] + y); page.wait_for_timeout(500)
    return page.evaluate("() => window.viewer.hovered")


def rewrite(page, old, new):
    """Edits a message the way a person does."""
    mine = page.locator(".mine").filter(has_text=old).last; mine.hover(); mine.locator(".edit").click(); page.get_by_label("Your message", exact=True).fill(new); page.locator(".rewrite .primary").click()


def run(browser):
    assert status("/api/designs") == 401 and status("/api/login", data=b'{"password":"wrong"}', method="POST") == 403
    ctx = browser.new_context(viewport={"width": 1360, "height": 850}); page = ctx.new_page(); errors = []
    page.on("pageerror", lambda e: errors.append(str(e))); page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
    page.goto(URL); page.fill("#password", PASSWORD); page.click("#login button"); expect(page.locator("#app")).to_be_visible()

    # The first sign-in asks for the printers. The one in .env is ticked, and going without stock profiles says what is missing.
    expect(page.locator("#printers")).to_be_visible(timeout=20000); row = lambda name: page.locator("#printer-list > li").filter(has=page.locator(f"label:text-is('{name}')"))
    expect(page.locator("#printer-list > li")).to_have_count(16); expect(row("P1S").locator("input >> nth=0")).to_be_checked(); expect(page.locator("#printer-list > li > label > input:checked")).to_have_count(1); expect(page.locator("#use-row")).to_be_hidden()
    row("A1 mini").locator("> label input").check(); row("A1 mini").get_by_label("Use Bambu's stock profiles").uncheck(); expect(row("A1 mini").locator(".error")).to_contain_text("there's no process or filament profile for this printer yet")
    expect(page.locator("#use")).to_have_value("Bambu Lab P1S 0.4 nozzle"); page.screenshot(path=SHOTS / "printers.png"); page.click("#save-printers"); expect(page.locator("#printers")).to_be_hidden()
    page.reload(); expect(page.locator("#home")).to_be_visible(); page.wait_for_timeout(1000); expect(page.locator("#printers")).to_be_hidden()
    expect(page.locator("#my-printers")).to_contain_text("P1S"); expect(page.locator("#no-designs")).to_be_visible(); page.click("#new"); expect(page.locator("#empty")).to_be_visible()

    # The first script fails, Claude sees the error and fixes it, and only the good one becomes a version.
    page.fill("#text", "A plate with two holes, 30 mm apart"); mood = page.locator("#mood"); expect(mood).to_have_attribute("data-mood", "done")
    page.evaluate("() => { window.went = []; const n = document.querySelector('#name'), m = document.querySelector('#mood'); new MutationObserver(() => { const s = `${m.dataset.mood}: ${n.textContent}, ${document.querySelectorAll('#versions button').length}`; if (went.at(-1) !== s) went.push(s); }).observe(document.querySelector('header'), { subtree: true, childList: true, attributes: true }); }")
    page.keyboard.press("Enter"); expect(page.locator("#versions button")).to_have_count(1, timeout=60000)
    expect(page.locator(".claude strong")).to_have_text("60 mm plate", timeout=30000)
    expect(page.locator("#size")).to_have_text("60.0 × 40.0 × 10.0 mm"); expect(page.locator("#status")).to_be_hidden()
    # The name follows from the message at once, then from Claude as soon as it starts drawing, before there is a model.
    expect(mood).to_have_attribute("data-mood", "done"); went = page.evaluate("went"); assert "think: Plate, 0" in went and "draw: Two-hole plate, 0" in went and went[-1] == "done: Two-hole plate, 1", went
    expect(page.locator("#name")).to_have_text("Two-hole plate"); expect(page.locator("#cost")).to_contain_text("$0.0")

    # Measure: two holes, then opposite sides.
    sizes = page.locator(".extent:visible"); expect(sizes).to_have_count(0); page.click("#measure"); expect(sizes).to_have_text(["60.0 mm", "40.0 mm", "10.0 mm"]); assert page.evaluate("() => { const p = document.querySelector('#panel').getBoundingClientRect(); return [...document.querySelectorAll('.extent')].every(e => { const r = e.getBoundingClientRect(); return r.left > p.right || r.top > p.bottom || r.right < p.left || r.bottom < p.top; }); }"), "a size is behind the panel"; page.screenshot(path=SHOTS / "outside.png")   # the box around the model, with its sizes
    page.click("[data-view='0,-0.001,1']"); page.click("[data-filter=edge]"); page.wait_for_timeout(400); expect(sizes).to_have_text(["60.0 mm", "40.0 mm"])   # from above, the height is seen end on
    assert hover_at(page, [20, 0, 10]).startswith("edge"); expect(page.locator("#readout")).not_to_contain_text("10.00 mm"); page.screenshot(path=SHOTS / "hover-edge.png")
    page.click("[data-filter=face]"); assert page.evaluate("() => window.viewer.hovered") is None, "still lit after the mouse left"
    assert hover_at(page, [0, 0, 10]).startswith("face"); page.screenshot(path=SHOTS / "hover-face.png"); page.click("[data-filter=point]"); assert "," in hover_at(page, [15, 0, 10]); page.click("[data-filter=edge]")
    click_at(page, [20, 0, 10]); expect(page.locator("#readout")).to_contain_text("10.00 mm")
    click_at(page, [-20, 0, 10]); expect(page.locator("#readout")).to_contain_text("Center to center30.00 mm"); expect(page.locator("#readout")).to_contain_text("Between the rims20.00 mm")
    expect(page.locator(".dimension")).to_have_text("30.00 mm"); page.screenshot(path=SHOTS / "measure-holes.png")
    page.keyboard.press("Escape"); page.click("[data-view='1,-1.4,0.9']"); page.click("[data-filter=face]"); page.wait_for_timeout(400)
    click_at(page, [0, -20, 5]); expect(page.locator("#readout")).to_contain_text("Flat face"); page.screenshot(path=SHOTS / "desktop.png")

    # Change it with that face selected. The old version stays and can be opened again.
    page.fill("#text", "Make it longer"); page.click("#send"); expect(page.locator("#versions button")).to_have_count(2, timeout=60000)
    expect(page.locator("#size")).to_have_text("80.0 × 40.0 × 10.0 mm"); expect(page.locator("#status")).to_be_hidden(timeout=30000)
    page.click("#versions button >> nth=0"); expect(page.locator("#size")).to_have_text("60.0 × 40.0 × 10.0 mm")
    sent = json.load(urllib.request.urlopen("http://localhost:7000"))
    asked = next(s for s in sent if s["messages"][-1]["content"][-1].get("text") == "Make it longer"); note = asked["messages"][-1]["content"][0]["text"]
    assert "version 1 of 1" in note and "Selected: flat face" in note, note
    assert all(s["grew"] for s in sent), "the history was rewritten"
    assert sent[0]["model"] == "claude-opus-5-6" and sent[0]["fallbacks"] == "default" and "fallback" in sent[0]["beta"]

    # Slice, and fetch the file the way Bambu Studio does: without being signed in.
    page.click("#slice"); expect(page.locator("[name=filament]")).to_have_value("Generic PLA"); expect(page.locator("[name=process]")).to_have_value("0.20mm Standard @BBL X1C")
    page.click("#go"); link = page.locator("#sliced a.primary"); expect(link).to_have_text("Print: open in Bambu Studio", timeout=120000); page.screenshot(path=SHOTS / "slice.png")
    print("sliced:", page.locator("#sliced strong").inner_text()); href = link.get_attribute("href"); assert href.startswith("bambustudio://open?file=http%3A%2F%2F"), href
    file = page.locator("#sliced a >> nth=1").get_attribute("href"); assert file.endswith("/two-hole-plate-v1.gcode.3mf"), file
    gcode = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(URL + file).read())).read("Metadata/plate_1.gcode").decode()
    for want in ("filament_type = PLA", "printer_model = Bambu Lab P1S", "layer_height = 0.2", "curr_bed_type = Textured PEI Plate"):
        assert want in gcode, want
    assert status(re.sub(r"/[0-9a-f]{64}/", f"/{'0' * 64}/", file)) == 403

    # The other printer has no profiles, so it can't slice until someone uploads theirs. Those come as Bambu Studio exports them: only what differs from a stock one.
    page.select_option("#slice-printer", label="A1 mini 0.4 mm nozzle"); expect(page.locator("#advice")).to_contain_text("There's no process or filament profile for this printer yet"); expect(page.locator("#go")).to_be_disabled()
    page.click("#edit-printers"); expect(page.locator("#slicer")).to_be_hidden(); expect(page.locator("#printers")).to_be_visible(); bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("bundle_structure.json", "{}"); z.writestr("process/Strong.json", json.dumps({"from": "User", "inherits": "0.20mm Standard @BBL A1M", "name": "Strong", "print_settings_id": "Strong", "wall_loops": "5", "post_process": ["touch /tmp/ran"]}))
        z.writestr("filament/Shop PLA.json", json.dumps({"from": "User", "inherits": "Generic PLA @BBL A1M", "name": "Shop PLA", "filament_settings_id": ["Shop PLA"], "nozzle_temperature": ["213"]})); z.writestr("process/Old.json", json.dumps({"inherits": "Long gone", "name": "Old", "print_settings_id": "Old"}))
        z.writestr("printer/My mini.json", json.dumps({"from": "User", "inherits": "Bambu Lab A1 mini 0.4 nozzle", "name": "My mini", "printer_settings_id": "My mini"}))
    page.set_input_files("#profiles", [{"name": "mine.bbscfg", "mimeType": "application/octet-stream", "buffer": bundle.getvalue()}, {"name": "notes.json", "mimeType": "application/json", "buffer": b"[]"}])
    expect(page.locator("#profiles-note")).to_contain_text("Added 3 profiles.", timeout=20000); expect(page.locator("#profiles-note .error")).to_have_text(["Old can't be used: No process profile called 'Long gone'.", "notes.json isn't a Bambu Studio profile."])
    expect(row("A1 mini").locator("p")).to_have_text("Only your own profiles will be used."); row("My mini (yours)").locator("> label input").check(); row("My mini (yours)").get_by_label("Use Bambu's stock profiles").uncheck()
    page.select_option("#use", "My mini"); page.screenshot(path=SHOTS / "profiles.png"); page.click("#save-printers"); expect(page.locator("#printers")).to_be_hidden()
    page.click("#slice"); expect(page.locator("#slice-printer")).to_have_value("My mini"); expect(page.locator("[name=process] option")).to_have_text(["Strong"]); expect(page.locator("[name=filament]")).to_have_value("Shop PLA"); page.screenshot(path=SHOTS / "own-profiles.png")
    page.click("#go"); expect(link).to_have_text("Print: open in Bambu Studio", timeout=120000); file = page.locator("#sliced a >> nth=1").get_attribute("href")
    gcode = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(URL + file).read())).read("Metadata/plate_1.gcode").decode()
    for want in ("printer_model = Bambu Lab A1 mini", "wall_loops = 5", "nozzle_temperature = 213"):
        assert want in gcode, want
    page.select_option("#slice-printer", "Bambu Lab P1S 0.4 nozzle"); expect(page.locator("[name=process]")).to_have_value("0.20mm Standard @BBL X1C")

    # From there to a CAD program: a named solid, and a ZIP with every version and what changed.
    page.click("#edit-first"); expect(page.locator("#slicer")).to_be_hidden(); expect(page.locator("#cad-title")).to_have_text("Download version 1"); expect(page.locator("#cad-mesh")).to_be_hidden(); page.screenshot(path=SHOTS / "cad.png")

    def save(button):
        with page.expect_download() as got:
            page.click(button)
        return got.value.suggested_filename, Path(got.value.path()).read_bytes()
    name, step = save("#get-step"); assert name == "two-hole-plate-v1.step" and b"PRODUCT('Two-hole plate v1'" in step, name
    assert save("#get-stl")[0] == "two-hole-plate-v1.stl"; name, pack = save("#get-all"); assert name == "two-hole-plate-v1-cad.zip", name
    z = zipfile.ZipFile(io.BytesIO(pack)); top = "two-hole-plate-v1/"; assert not z.testzip()
    assert {n.removeprefix(top) for n in z.namelist()} == {"START HERE.txt", "two-hole-plate-v1.step", "two-hole-plate-v1.stl", "history/two-hole-plate-v1.step", "history/two-hole-plate-v2.step",
                                                           "scripts/two-hole-plate-v1.py", "scripts/two-hole-plate-v2.py"}, z.namelist()
    guide = z.read(top + "START HERE.txt").decode("utf-8-sig"); assert "Asked for: Make it longer" in guide and "Size: 80.00 x 40.00 x 10.00 mm" in guide, guide
    page.click("#cad [data-close]")

    # A piece in mid-air: Claude is told, and so is the person, on the page and before slicing.
    here = page.url; page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible()
    page.fill("#text", "A box with the lid hovering over it"); page.click("#send"); expect(page.locator(".claude").last).to_have_text("The lid is still in the air.", timeout=60000)
    expect(page.locator("#floating")).to_contain_text("A piece floats in mid-air"); page.click("#slice"); expect(page.locator("#advice")).to_contain_text("A piece floats", timeout=20000); page.click("#slicer [data-close]")
    page.screenshot(path=SHOTS / "floating.png")

    # Sculpting is off until it's switched on, which the design remembers. A sculpted version has no STEP file.
    page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible()
    switch = page.locator("#sculpt"); expect(switch).not_to_be_checked(); page.fill("#text", "An ornate tile"); page.click("#send")
    expect(page.locator(".claude").last).to_have_text("Turn on Sculpted for that.", timeout=60000); expect(page.locator("#versions button")).to_have_count(0)
    page.hover("#mode"); expect(page.locator("#sculpt-help")).to_be_visible(); expect(page.locator("#sculpt-help")).to_contain_text("doesn't have a STEP file")
    switch.check(); page.screenshot(path=SHOTS / "sculpt.png"); page.fill("#text", "An ornate tile"); page.click("#send"); expect(page.locator("#versions button")).to_have_count(1, timeout=60000); expect(page.locator("#status")).to_be_hidden(timeout=60000)
    page.hover("#name"); expect(page.locator("#sculpt-help")).to_be_hidden(); page.click("#download"); expect(page.locator("#get-stl")).to_be_visible(); expect(page.locator("#get-step")).to_be_hidden(); page.click("#cad [data-close]")
    page.reload(); expect(switch).to_be_checked(timeout=20000); page.click("#open-designs"); page.once("dialog", lambda d: d.accept()); page.click("#design-list li:has-text('Ornate tile') button:has-text('Delete')"); expect(page.locator("#design-list li")).to_have_count(2); page.locator("#design-list li:has-text('Box with lid') .open").click(); expect(switch).not_to_be_checked()

    # Editing a message takes the chat back to it, for Claude as well. Work in progress is stopped, and versions stay.
    page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible(); page.fill("#text", "Do this slowly"); page.click("#send")
    expect(page.locator("#status-text")).to_have_text("Building the model", timeout=20000); expect(page.locator("#send")).to_be_hidden(); expect(page.locator("#stop")).to_be_visible()
    rewrite(page, "slowly", "A plate with two holes"); expect(page.locator(".claude strong")).to_have_text("60 mm plate", timeout=60000); expect(page.locator("#status")).to_be_hidden(); expect(page.locator("#name")).to_have_text("Two-hole plate")
    expect(page.locator(".mine")).to_have_count(1); expect(page.locator("#log .error")).to_have_count(0); expect(page.locator("#versions button")).to_have_count(1)
    said = lambda t: (page.fill("#text", t), page.click("#send"), expect(page.locator("#status")).to_be_hidden(timeout=60000))
    said("Make it longer"); expect(page.locator("#versions button")).to_have_count(2, timeout=60000); expect(page.locator("#status")).to_be_hidden(timeout=60000)
    page.locator(".mine").last.hover(); page.locator(".mine .edit").last.click(); expect(page.locator(".rewrite small")).to_have_text("Claude will answer again. Your versions stay."); page.screenshot(path=SHOTS / "edit.png"); page.keyboard.press("Escape"); expect(page.locator(".mine")).to_have_count(2)
    rewrite(page, "longer", "Tell me what was said"); expect(page.locator(".claude").last).to_have_text("You said: A plate with two holes / Tell me what was said", timeout=30000); expect(page.locator("#versions button")).to_have_count(2)
    page.reload(); expect(page.locator(".mine")).to_have_count(2, timeout=20000)
    page.once("dialog", lambda d: d.accept()); page.click("#open-designs"); page.click("#design-list li >> nth=0 >> text=Delete"); expect(page.locator("#design-list li")).to_have_count(2); page.locator("#design-list li:has-text('Box with lid') .open").click(); expect(page.locator("#floating")).to_be_visible()

    # The plain address is the home page, a design has its own, and the browser's Back button works between them.
    own = page.url; page.goto(URL); expect(page.locator("#home")).to_be_visible(); expect(page.locator("#design-list li")).to_have_count(2); expect(page.locator("#my-ai")).to_contain_text("Claude API"); expect(page.locator("#slice")).to_be_hidden()
    page.wait_for_function("() => [...document.querySelectorAll('#design-list img')].every(i => i.complete && i.naturalWidth)"); page.screenshot(path=SHOTS / "home.png")
    # Every card says how much room its design takes. Ticked ones are added up, and can be deleted together.
    page.evaluate("""async () => { for (const name of ['Spare one', 'Spare two']) { const d = await (await fetch('/api/designs', { method: 'POST' })).json(); await fetch(`/api/designs/${d.id}`, { method: 'PATCH', body: JSON.stringify({ name }) }); } }"""); page.reload(); cards = page.locator("#design-list li"); expect(cards).to_have_count(4)
    sizes = page.evaluate("async () => Object.fromEntries((await (await fetch('/api/designs')).json()).map(d => [d.name, d.bytes]))"); assert sizes["Box with lid"] > 20_000 and sizes["Spare one"] < 2000, sizes
    expect(page.locator("#chosen")).to_be_hidden(); page.get_by_label("Select Box with lid").check(); page.get_by_label("Select Two-hole plate").check(); both = sizes["Box with lid"] + sizes["Two-hole plate"]
    expect(page.locator("#chosen-text")).to_have_text(f"2 selected, {both / 1e6:.1f} MB" if both >= 1e6 else re.compile(rf"2 selected, ({both // 1000}|{both // 1000 + 1}) KB")); page.screenshot(path=SHOTS / "chosen.png")
    page.click("#choose-none"); expect(page.locator("#chosen")).to_be_hidden(); page.get_by_label("Select Spare one").check(); page.click("#design-list li:has-text('Spare two') .open"); expect(page.locator("#chosen-text")).to_contain_text("2 selected")   # with some ticked, a tap on a card ticks it
    asked = []; page.once("dialog", lambda d: (asked.append(d.message), d.dismiss())); page.click("#delete-chosen"); expect(cards).to_have_count(4); assert "Spare one" in asked[0] and "Spare two" in asked[0] and "Box" not in asked[0], asked
    page.once("dialog", lambda d: d.accept()); page.click("#delete-chosen"); expect(cards).to_have_count(2); expect(page.locator("#chosen")).to_be_hidden()
    page.click("#new"); expect(page.locator("#empty")).to_be_visible(); page.go_back(); expect(page.locator("#home")).to_be_visible(); expect(page.locator("#design-list li")).to_have_count(2)   # an unused design isn't listed
    page.click("#design-list li:has-text('Box with lid') .open"); expect(page.locator("#floating")).to_be_visible(timeout=20000); assert page.url == own; page.go_back(); expect(page.locator("#home")).to_be_visible(); page.go_forward(); expect(page.locator("#floating")).to_be_visible(timeout=20000)
    page.goto(URL + "/#000000000000"); page.reload(); expect(page.locator("#home")).to_be_visible(); page.goto(own); page.reload(); expect(page.locator("#floating")).to_be_visible(timeout=20000)

    # The chat can be dragged wider, keeps its width, and goes back with a double-click.
    line = page.locator("#divider"); wide = lambda: page.locator("#chat").bounding_box()["width"]; first, bar = wide(), line.bounding_box(); x, y = bar["x"] + bar["width"] / 2, bar["y"] + bar["height"] / 2
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 90, y, steps=4); page.mouse.move(x + 180, y, steps=4); page.mouse.up(); assert abs(wide() - first - 180) < 2, (first, wide())
    page.reload(); expect(page.locator("#versions button")).to_have_count(1, timeout=20000); assert abs(wide() - first - 180) < 2, wide(); page.mouse.move(x + 180, y); page.mouse.down(); page.mouse.move(5, y); page.mouse.up(); assert 279 < wide() < 282, wide()
    page.locator("#divider").dblclick(); assert abs(wide() - first) < 2, wide()

    # Back up, delete a design, and restore it. The one that's still here isn't touched, and nothing secret is in the file.
    page.click("#open-designs"); name, pack = save("#backups a"); assert re.fullmatch(r"chat-to-print-backup-[\d-]+\.zip", name), name
    z = zipfile.ZipFile(io.BytesIO(pack)); assert not z.testzip() and all(n.startswith("designs/") for n in z.namelist()) and not [n for n in z.namelist() if "/slices/" in n], z.namelist()
    everything = b"".join(z.read(n) for n in z.namelist()); assert b"not-a-real-key" not in everything and b"test-password" not in everything
    page.once("dialog", lambda d: d.accept()); page.click("#design-list li:has-text('Two-hole plate') button:has-text('Delete')"); expect(page.locator("#design-list li")).to_have_count(1)
    give = lambda data: page.set_input_files("#backup", {"name": "backup.zip", "mimeType": "application/zip", "buffer": data})
    give(b"junk"); expect(page.locator("#backup-note")).to_have_text("That file can't be read as a backup.")
    page.wait_for_timeout(200); assert len(errors) == 1 and "422" in errors.pop(), errors   # the browser notes the refusal
    give(pack); expect(page.locator("#backup-note")).to_have_text("Restored 1 design. 1 design already here was left alone.", timeout=20000); page.screenshot(path=SHOTS / "backup.png")
    page.click("#design-list li:has-text('Two-hole plate') .open"); expect(page.locator("#versions button")).to_have_count(2); expect(page.locator("#size")).to_have_text("80.0 × 40.0 × 10.0 mm"); expect(page.locator("#floating")).to_be_hidden()
    assert page.url == here

    # Stop a script that never ends, then carry on. A photo and an STL can be attached.
    page.fill("#text", "Do this slowly"); page.click("#send"); expect(page.locator("#status-text")).to_have_text("Building the model", timeout=20000)
    page.click("#stop"); expect(page.locator("#log .error")).to_have_text("Stopped."); expect(page.locator("#status")).to_be_hidden()
    from PIL import Image
    photo = io.BytesIO(); Image.new("RGB", (3000, 2000), "#7a5").save(photo, "JPEG")
    page.set_input_files("#file", [{"name": "door.jpg", "mimeType": "image/jpeg", "buffer": photo.getvalue()}])
    page.fill("#text", "Use this photo"); page.click("#send"); expect(page.locator(".claude").last).to_have_text("I can see the photo.", timeout=20000)
    expect(page.locator("#status")).to_be_hidden()

    # A phone, opening the same design.
    phone = browser.new_context(**P.devices["Pixel 7"], storage_state=ctx.storage_state()).new_page(); phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.goto(page.url); expect(phone.locator("#size")).to_have_text("80.0 × 40.0 × 10.0 mm", timeout=20000); phone.wait_for_timeout(500); phone.screenshot(path=SHOTS / "phone.png")
    assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page is wider than the phone"
    assert phone.evaluate("() => { const n = document.querySelector('#name'); return n.scrollWidth <= n.clientWidth && n.clientWidth > 100; }"), "the name doesn't fit on the phone"
    phone.tap("#measure"); phone.tap("[data-filter=face]"); phone.wait_for_timeout(400); x, y = phone.evaluate("() => window.viewer.screen([0, 0, 10])"); b = phone.locator("#stage").bounding_box()
    phone.touchscreen.tap(b["x"] + x, b["y"] + y); expect(phone.locator("#readout")).to_contain_text("Flat face"); phone.screenshot(path=SHOTS / "phone-measure.png")
    x, y = phone.evaluate("() => window.viewer.screen([0, -20, 5])"); b = phone.locator("#stage").bounding_box(); phone.touchscreen.tap(b["x"] + x, b["y"] + y); expect(phone.locator("#readout")).to_contain_text("Angle90.0°"); phone.screenshot(path=SHOTS / "phone-two.png")
    phone.tap("#slice"); expect(phone.locator("[name=filament]")).to_have_value("Generic PLA"); phone.screenshot(path=SHOTS / "phone-slice.png")
    assert not errors, errors

    # The browser takes 3D graphics away: the viewer restarts. A browser without any: a picture instead, and the chat still works.
    page.reload(); expect(page.locator("#size")).to_contain_text("80.0"); page.evaluate("() => { window.old3d = viewer; const g = viewer.renderer.getContext(); g.getExtension('WEBGL_lose_context').loseContext(); }")
    page.wait_for_function("() => old3d !== viewer && viewer.solid && !viewer.renderer.getContext().isContextLost()", timeout=10000); expect(page.locator("#flat")).to_have_count(0)
    off = browser.new_context(viewport={"width": 1360, "height": 850}, storage_state=ctx.storage_state())
    off.add_init_script("const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (t, ...a) { return /webgl/.test(t) ? null : get.call(this, t, ...a); };")
    flat = off.new_page(); bad = []; flat.on("pageerror", lambda e: bad.append(str(e))); flat.goto(page.url)
    expect(flat.locator("#flat")).to_be_visible(timeout=20000); expect(flat.locator("#size")).to_contain_text("80.0"); expect(flat.locator("#tools")).to_be_hidden()
    assert flat.evaluate("() => document.querySelector('#flat img').decode().then(() => true)"); flat.screenshot(path=SHOTS / "no-3d.png")
    flat.click("#open-designs"); flat.click("#new"); expect(flat.locator("#empty")).to_be_visible(); expect(flat.locator("#flat")).to_be_hidden()
    flat.fill("#text", "A plate with two holes, 30 mm apart"); flat.click("#send"); expect(flat.locator("#flat")).to_be_visible(timeout=60000); expect(flat.locator("#log .error")).to_have_count(0)
    assert not bad, bad

    # Attach a 3MF: it shows at once as version 1, and Claude changes it. A broken file says so and asks Claude nothing.
    v = [(x, y, z) for x in (0, 40) for y in (0, 20) for z in (0, 10)]; t = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    xml = ('<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources><object id="1" type="model"><mesh><vertices>' + "".join('<vertex x="%d" y="%d" z="%d"/>' % p for p in v)
           + "</vertices><triangles>" + "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % p for p in t) + '</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("3D/3dmodel.model", xml)
    page.click("#open-designs"); page.click("#new"); expect(page.locator("#empty")).to_be_visible()
    page.set_input_files("#file", [{"name": "bracket.3mf", "mimeType": "model/3mf", "buffer": pack.getvalue()}]); page.fill("#text", "Cut a slot in the end of this"); page.click("#send")
    expect(page.locator("#versions button")).to_have_count(2, timeout=60000); expect(page.locator("#versions button >> nth=0")).to_contain_text("Your file: bracket.3mf"); expect(page.locator("#name")).to_have_text("bracket")
    expect(page.locator(".claude").last).to_have_text("The slot is in.", timeout=20000); expect(page.locator("#size")).to_have_text("40.0 × 20.0 × 10.0 mm")
    page.wait_for_timeout(500); page.screenshot(path=SHOTS / "uploaded.png")
    asked = len(json.load(urllib.request.urlopen("http://localhost:7000")))
    page.set_input_files("#file", [{"name": "broken.3mf", "mimeType": "model/3mf", "buffer": b"junk"}]); page.fill("#text", "And this one"); page.click("#send")
    expect(page.locator("#mood")).to_have_attribute("data-mood", "problem", timeout=20000)
    expect(page.locator("#log .error")).to_have_text("Couldn't open broken.3mf: This isn't a valid 3MF file.", timeout=20000); expect(page.locator("#status")).to_be_hidden()
    assert len(json.load(urllib.request.urlopen("http://localhost:7000"))) == asked, "a file that can't be opened still cost a request"

    # A mesh has no STEP. A part changed in a CAD program comes back as an exact version without asking Claude, who hears of it with the next message.
    page.click("#download"); expect(page.locator("#cad-mesh")).to_be_visible(); expect(page.locator("#cad-step")).to_be_hidden()
    page.set_input_files("#edited", {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"x"}); expect(page.locator("#edited-error")).to_contain_text("Can't open notes.txt")
    page.set_input_files("#edited", {"name": "mine.step", "mimeType": "model/step", "buffer": step}); expect(page.locator("#cad")).to_be_hidden()
    expect(page.locator("#versions button")).to_have_count(3, timeout=60000); expect(page.locator("#versions button >> nth=2")).to_contain_text("Edited by hand, from version 2"); expect(page.locator("#size")).to_have_text("60.0 × 40.0 × 10.0 mm")
    expect(page.locator("#status")).to_be_hidden(); assert len(json.load(urllib.request.urlopen("http://localhost:7000"))) == asked, "bringing a part back cost a request"
    page.click("#download"); expect(page.locator("#cad-step")).to_be_visible(); guide = zipfile.ZipFile(io.BytesIO(save("#get-all")[1])).read("bracket-v3/START HERE.txt").decode("utf-8-sig")
    assert "Changed by hand, starting from version 2" in guide and guide.count("A mesh, so there is no STEP file") == 2, guide
    page.click("#cad [data-close]"); page.fill("#text", "Do you remember this?"); page.click("#send"); expect(page.locator(".claude").last).to_contain_text("I ", timeout=20000); expect(page.locator("#status")).to_be_hidden()
    assert "Version 3 was built: Edited by hand, from version 2" in json.dumps(json.load(urllib.request.urlopen("http://localhost:7000"))[-1]["messages"][-1]), "Claude doesn't know about the edit"


with sync_playwright() as P:
    b = P.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    try:
        run(b); print("all passed")
    except BaseException:
        for i, c in enumerate(b.contexts):
            for pg in c.pages:
                pg.screenshot(path=SHOTS / f"failed-{i}.png")
        raise
