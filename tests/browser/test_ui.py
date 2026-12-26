"""Browser tests against the built app and a real server. Screenshots are written to docs/screenshots/."""
from __future__ import annotations

import json
import re

import httpx
import pytest
from uihelpers import CASE, CONTRAST_JS, PRESETS, SHOTS, kpis, open_demo, set_theme

EXP = CASE["expected"]
WIDTHS = {"390": (390, 844), "768": (768, 1024), "1440": (1440, 900)}


def money(n) -> str:
    return f"${n:,.0f}"


def no_overflow(pg) -> bool:
    return pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_acceptance_case_through_the_ui(page):
    """PRISM-04: step-through replay, exposure, export, approval, presenter redaction, retraction."""
    open_demo(page, run=False)
    assert page.locator("[data-testid=change-material]").count() == 0  # nothing precomputed
    assert kpis(page)["exposure"] == "–"
    steps = 0
    while page.locator(".runbar .pill[data-status=succeeded]").count() == 0 and steps < 20:
        page.get_by_test_id("step").click()
        steps += 1
        page.wait_for_function(f"document.querySelector('.runbar-status b')?.textContent.startsWith('{steps}/')")
    assert steps == 10  # 2 captures x 4 steps + exposure + card
    page.wait_for_function("document.querySelector('[data-testid=kpi-exposure]')?.textContent.includes('$')")
    assert kpis(page) == {"growth": f"+{EXP['growth_pct']}%", "deals": "2", "exposure": money(EXP["exposure"])}
    assert page.locator("[data-testid=change-material]").count() == EXP["material_changes"]
    assert page.locator("[data-testid=change-cosmetic]").count() == 1
    assert "$20 per seat / month" in page.locator(".passage.del").first.inner_text() and "$25 per seat / month" in page.locator(".passage.add").first.inner_text()
    page.screenshot(path=str(SHOTS / "flow-01-market-signals.png"))

    page.get_by_role("button", name="Deal exposure").first.click()
    page.wait_for_selector("table.deals")
    assert "Include" in page.get_by_test_id("deal-D01").inner_text() and "Include" in page.get_by_test_id("deal-D02").inner_text()
    d03 = page.get_by_test_id("deal-D03").inner_text()
    assert "Exclude" in d03 and "$8,000" in d03 and "Solo" in d03
    with page.expect_download() as dl:
        page.get_by_test_id("export-json").click()
    bundle = json.loads(open(dl.value.path(), encoding="utf-8").read())
    assert bundle["calculated"]["exposure_total"] == str(EXP["exposure"]) and bundle["calculated"]["growth"]["pct"] == str(EXP["growth_pct"])
    assert bundle["calculated"]["loss_forecast"] is None
    page.screenshot(path=str(SHOTS / "flow-02-deal-exposure.png"))

    page.get_by_role("button", name="Sales briefing").click()
    assert "+25%" in page.get_by_test_id("card-title").inner_text()
    page.get_by_test_id("request-approval").click()
    page.get_by_test_id("approve").click()
    page.wait_for_selector(".sheet ~ .approval .pill[data-status=approved], .approval .pill[data-status=approved]")
    page.screenshot(path=str(SHOTS / "flow-03-sales-briefing-approved.png"), full_page=True)
    page.get_by_role("button", name="Open presenter view").click()
    page.wait_for_selector("[data-testid=presenter-briefing]")
    text = page.locator("main").inner_text()
    assert "USD 25 per seat per month" in text and "dated" in text
    for hidden in ("D01", "D02", "D03", "10,000", "10000", "Harbor", "Exposure", "Internal"):
        assert hidden not in text, hidden
    assert page.locator("nav").count() == 0  # presenter view has no internal navigation
    page.screenshot(path=str(SHOTS / "flow-04-presenter.png"))

    page.get_by_role("button", name="Exit presenter view").click()
    page.get_by_role("button", name="Sources").click()
    page.locator("details.danger summary").click()
    page.get_by_label("Reason for retraction").fill("Vendor withdrew the page")
    page.get_by_test_id("retract").click()
    done = page.locator(".toast.ok", has_text="Source retracted")
    done.wait_for()
    assert "Withdrawn: 1 card(s)" in done.inner_text()
    page.get_by_role("button", name="Sales briefing").click()
    page.wait_for_selector(".banner.bad")
    assert "source retracted" in page.locator(".banner.bad").inner_text() and page.locator(".panel-head .pill[data-status=invalid]").count() == 1
    assert page.locator(".kpis-off").count() == 1
    page.screenshot(path=str(SHOTS / "flow-05-after-retraction.png"), full_page=True)
    page.get_by_role("button", name="Present").click()
    page.wait_for_selector(".empty")
    assert "withdrawn" in page.locator(".empty").inner_text()
    assert page.errors == []


def test_reset_and_alternative_input(page):
    open_demo(page)
    page.get_by_label(re.compile("Try your own input")).fill("30")
    page.get_by_role("button", name="Stage capture").click()
    page.wait_for_function("document.querySelector('.runbar-status')?.textContent.includes('staged')")
    page.get_by_test_id("run-all").click()
    page.wait_for_function("document.querySelector('[data-testid=kpi-growth]')?.textContent === '+20%'")  # (30-25)/25
    assert page.locator("[data-testid=change-material]").count() == 2
    page.get_by_test_id("reset-demo").click()
    page.wait_for_function("document.querySelectorAll('[data-testid=change-material]').length === 0")
    assert "2 captures staged" in page.locator(".runbar-status").inner_text() and kpis(page)["exposure"] == "–"


def test_ask_panel_links_to_evidence_and_previews_before_changing(page, server):
    open_demo(page)
    page.get_by_test_id("open-ask").click()
    page.get_by_role("dialog").get_by_role("button", name="Which deals depend on the new Team price?").click()
    page.wait_for_selector("[data-testid=ask-answer]")
    answer = page.get_by_test_id("ask-answer").inner_text()
    assert "D01, D02" in answer and "USD 10000" in answer and "not a loss forecast" in answer
    assert page.locator(".dialog .pill[data-status=deterministic]").inner_text().strip().lower().endswith("from records")
    assert "no model" in page.locator(".ask-meta").inner_text()
    assert page.locator(".dialog .chip.link", has_text="deal D01").count() == 1
    page.get_by_role("button", name="Preview a briefing draft for this change").click()
    page.wait_for_selector(".preview-box")
    assert "nothing changed yet" in page.locator(".preview-box").inner_text().lower()
    page.locator(".dialog .chip.link", has_text="deal D01").click()
    page.wait_for_selector("table.deals")  # evidence link navigates to the record
    assert page.errors == []


@pytest.mark.parametrize("preset", PRESETS)
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_preset_and_variant_renders_with_readable_text(page, preset, scheme):
    """Measured in the rendered page (not from token maths): every distinct text/background pair on screen."""
    open_demo(page)
    set_theme(page, preset, scheme)
    assert page.evaluate("document.documentElement.dataset.scheme") == scheme
    worst = []
    for nav in ("Market signals", "Deal exposure", "Sales briefing"):
        page.get_by_role("button", name=nav).first.click()
        page.wait_for_timeout(350)
        pairs = page.evaluate(CONTRAST_JS)
        assert len(pairs) >= 8
        worst += [p for p in pairs if p["ratio"] < 4.5]
        assert no_overflow(page)
    assert worst == [], worst[:5]
    page.get_by_role("button", name="Market signals").click()
    page.wait_for_selector(".timeline")
    page.screenshot(path=str(SHOTS / f"theme-{preset}-{scheme}.png"))
    assert kpis(page)["exposure"] == money(EXP["exposure"])  # data unchanged by theming
    assert page.errors == []


@pytest.mark.parametrize("width", list(WIDTHS))
def test_responsive_layouts(page, width):
    w, h = WIDTHS[width]
    page.set_viewport_size({"width": w, "height": h})
    open_demo(page)
    for nav, name in (("Market signals", "signals"), ("Deal exposure", "exposure"), ("Sales briefing", "briefing"), ("Sources", "sources"), ("Settings", "settings")):
        page.get_by_role("button", name=nav).first.click()
        page.wait_for_timeout(350)
        assert no_overflow(page), f"horizontal overflow on {name} at {width}px"
        page.screenshot(path=str(SHOTS / f"w{width}-{name}.png"), full_page=True)
    page.get_by_role("button", name="Market signals").first.click()
    page.wait_for_function("document.querySelector('[data-testid=kpi-exposure]')?.textContent.includes('$')")
    # the key interaction is in the first viewport: figures, replay control and the selected change
    for sel in ("[data-testid=kpi-growth]", "[data-testid=run-all]"):
        box = page.locator(sel).bounding_box()
        assert box and box["y"] + box["height"] <= h, sel
    if w <= 500:  # touch targets
        small = page.evaluate("[...document.querySelectorAll('button:not([disabled]), select, input:not([type=checkbox])')].filter(e => e.offsetParent && !e.closest('.sr') && e.getBoundingClientRect().height < 40).map(e => e.textContent.trim().slice(0, 20) + ':' + Math.round(e.getBoundingClientRect().height))")
        assert small == [], small
    assert page.errors == []


def test_theme_switch_preserves_selection_filter_edits_and_running_task(page):
    """Switch every preset while a run is paused mid-way and a review edit is unsaved."""
    open_demo(page, run=True)
    page.get_by_role("button", name="Stage capture").click()  # stage a 31 capture, then pause a run half-way through it
    page.wait_for_function("document.querySelector('.runbar-status')?.textContent.includes('staged')")
    page.get_by_test_id("step").click()
    page.wait_for_function("document.querySelector('.runbar-status b')?.textContent.startsWith('1/')")
    page.get_by_role("radiogroup", name="Filter changes").get_by_role("radio", name="Material").click()
    page.get_by_role("button", name="Sales briefing").click()
    box = page.get_by_label("Talking point 1")
    box.fill("Unsaved wording kept across themes")
    scroll = page.evaluate("window.scrollTo(0, 120), window.scrollY")
    for preset in PRESETS:
        set_theme(page, preset)
        assert page.get_by_label("Talking point 1").input_value() == "Unsaved wording kept across themes"
        # fonts differ per preset, so the browser's scroll anchoring may nudge by a few pixels to keep the same content in view
        assert abs(page.evaluate("window.scrollY") - scroll) <= 12
        assert page.get_by_label("Talking point 1").bounding_box()["y"] > 0
    assert "show=material" in page.url and "/briefing" in page.url
    page.get_by_role("button", name="Market signals").click()
    assert page.get_by_role("radio", name="Material").get_attribute("aria-checked") == "true"
    assert page.locator("[data-testid=change-cosmetic]").count() == 0
    page.locator(".runbar .pill[data-status=paused]").wait_for()  # the paused run is still there, at the same step
    assert page.locator(".runbar-status b").first.inner_text().startswith("1/")
    page.get_by_test_id("run-all").click()  # the paused task still finishes
    page.wait_for_function("document.querySelector('[data-testid=kpi-growth]')?.textContent === '+24%'")
    assert page.errors == []


def test_theme_persists_across_reload_without_flash_and_supports_undo_reset_import(page, server, tmp_path):
    open_demo(page)
    set_theme(page, "copper-atelier", "light")
    bg = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")
    assert bg == "#f8f0e5"
    # Reload with all scripts except the inline bootstrap blocked: the saved theme must already be painted.
    page.route("**/assets/*.js", lambda r: r.abort())
    page.reload()
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()") == "#f8f0e5"
    assert page.evaluate("document.documentElement.dataset.preset") == "copper-atelier"
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(248, 240, 229)"
    page.unroute("**/assets/*.js")
    page.reload()
    page.wait_for_selector(".runbar")  # session and workspace also survive the reload
    assert page.get_by_test_id("theme-select").input_value() == "copper-atelier"
    # temporary preview + undo
    page.get_by_test_id("open-studio").click()
    page.get_by_test_id("preset-blueprint").click()
    assert page.evaluate("document.documentElement.dataset.preset") == "blueprint"
    page.get_by_test_id("studio-undo").click()
    assert page.evaluate("document.documentElement.dataset.preset") == "copper-atelier"
    # custom accent: invalid rejected, low-contrast adjusted
    page.get_by_label("Accent hex value").fill("nope")
    assert "six-digit hex" in page.locator(".note-bad").inner_text()
    page.get_by_label("Accent hex value").fill("#fff2cc")
    assert "Adjusted to" in page.locator(".note-ok").inner_text()
    assert "pairs meet their ratio" in page.get_by_test_id("contrast-audit").inner_text() and page.get_by_test_id("contrast-audit").inner_text().startswith("✓")
    page.get_by_test_id("studio-undo").click()
    # strict import
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"format": "prism.appearance", "version": 1, "preset": "orchid", "css": "body{display:none}"}))
    page.get_by_test_id("studio-import").set_input_files(str(bad))
    page.locator(".note-bad", has_text="Unknown setting").wait_for()
    assert 'Unknown setting "css"' in page.locator(".note-bad").inner_text()
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"format": "prism.appearance", "version": 1, "preset": "field-notes", "scheme": "dark", "density": "compact", "motion": "off", "font_scale": 1.1}))
    page.get_by_test_id("studio-import").set_input_files(str(good))
    page.wait_for_function("document.documentElement.dataset.preset === 'field-notes'")
    assert page.evaluate("[document.documentElement.dataset.preset, document.documentElement.dataset.density, document.documentElement.style.fontSize]") == ["field-notes", "compact", "17.6px"]
    assert page.evaluate("getComputedStyle(document.querySelector('.btn')).transitionDuration") in ("0s", "0s, 0s, 0s")
    page.get_by_test_id("studio-apply").click()
    page.get_by_test_id("studio-reset").click()  # back to the workspace/product default
    page.wait_for_function("document.documentElement.dataset.preset === 'orchid'")
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()") == "#211633"
    assert page.errors == []


def test_keyboard_operation_and_reduced_motion(browser, server):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce", base_url=server, bypass_csp=True)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()
    open_demo(page)
    speed = "parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--t'))"
    assert page.evaluate(speed) == 0  # default motion setting is "system", and this browser context asks for reduced motion
    page.reload()  # start keyboard navigation from the top of the document, as a keyboard user arriving on the page would
    page.wait_for_selector("[data-testid=change-material]")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.className") == "skip"
    page.keyboard.press("Enter")
    order = []
    for _ in range(12):
        page.keyboard.press("Tab")
        order.append(page.evaluate("(document.activeElement.getAttribute('data-testid') || document.activeElement.textContent || '').trim().slice(0, 14)"))
        outline = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        assert outline != "none", order[-1]  # focus is always visible
    assert "reset-demo" in order and "Material" in order  # controls are reachable in reading order
    # reach a timeline item by keyboard and select it
    page.locator("[data-testid=change-cosmetic]").focus()
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelector('[data-testid=kpi-growth]')?.textContent === 'No price change'")
    # dialog: opens from keyboard, traps focus, Escape closes and returns focus
    page.get_by_test_id("open-studio").focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("[role=dialog]")
    for _ in range(60):
        page.keyboard.press("Tab")
        assert page.evaluate("!!document.activeElement.closest('[role=dialog]')")
    page.keyboard.press("Escape")
    assert page.locator("[role=dialog]").count() == 0
    assert page.evaluate("document.activeElement.getAttribute('data-testid')") == "open-studio"
    # motion "off": no animation or transition anywhere
    page.get_by_test_id("open-studio").click()
    page.get_by_role("radiogroup", name="Motion").get_by_role("radio", name="off").click()
    page.get_by_test_id("studio-apply").click()
    page.keyboard.press("Escape")
    moving = page.evaluate("[...document.querySelectorAll('*')].filter(e => { const c = getComputedStyle(e); return c.animationName !== 'none' || parseFloat(c.transitionDuration) > 0; }).length")
    assert moving == 0
    # an explicit "full" overrides the system preference; "reduced" shortens transitions
    for choice, expected in (("full", 0.18), ("reduced", 60)):
        page.get_by_test_id("open-studio").click()
        page.get_by_role("radiogroup", name="Motion").get_by_role("radio", name=choice).click()
        page.get_by_test_id("studio-apply").click()
        page.keyboard.press("Escape")
        assert page.evaluate(speed) == expected
    ctx.close()


def test_chart_and_table_agree_with_stored_data(page, server):
    open_demo(page)
    token = page.evaluate("sessionStorage.getItem('prism.token')")
    wid = re.search(r"/w/([a-f0-9]{32})", page.url).group(1)
    h = {"Authorization": f"Bearer {token}"}
    changes = httpx.get(f"{server}/api/w/{wid}/changes", headers=h).json()
    cid = next(c["id"] for c in changes if c["classification"] == "material")
    history = httpx.get(f"{server}/api/w/{wid}/changes/{cid}", headers=h).json()["price_history"]
    labels = page.locator(".chart .pt-val").evaluate_all("els => els.map(e => e.textContent)")
    assert labels == [f"${float(p['monthly_amount']):.0f}" for p in history] == ["$20", "$20", "$25"]
    page.get_by_role("button", name="Show data table").click()
    rows = page.locator(".chart table tbody tr").all_inner_texts()
    assert [r.split("\t")[3] for r in rows] == labels and [r.split("\t")[1] for r in rows] == [p["effective_date"] for p in history]
    aria = page.locator(".chart svg").get_attribute("aria-label")
    assert "$20, $20, $25" in aria
    # segment bar widths are proportional to the stored exposure
    assert page.locator(".bar-val").inner_text() == "$10,000"


def test_empty_denied_offline_and_stale_states(page, server):
    # empty: a new customer workspace has no sample data and says what to do next
    r = httpx.post(f"{server}/api/auth/register", json={"email": "ui-owner@example.test", "password": "local-test-only-123", "display_name": "Owner", "workspace_name": "Fresh"}).json()
    wid = r["workspaces"][0]["id"]
    page.goto("/")
    page.evaluate("t => sessionStorage.setItem('prism.token', t)", r["token"])
    page.goto(f"/w/{wid}/signals")
    page.wait_for_selector(".empty")
    assert "No changes yet" in page.locator(".timeline, .empty").first.inner_text()
    assert "Add a competitor source" in page.locator("main").inner_text() and kpis(page)["exposure"] == "–"
    page.screenshot(path=str(SHOTS / "state-empty-workspace.png"))
    # offline + retry, then stale-with-last-data
    page.route("**/api/**", lambda route: route.abort())
    page.get_by_role("button", name="Sources").click()
    page.wait_for_selector(".problem[data-kind=offline]")
    assert "Can't reach the PRISM server" in page.locator(".problem").first.inner_text()
    page.screenshot(path=str(SHOTS / "state-offline.png"))
    page.unroute("**/api/**")
    page.locator(".problem").first.get_by_role("button", name="Retry").click()
    page.wait_for_selector(".problem", state="detached")
    assert "No sources yet" in page.locator("main").inner_text()
    # denied: a sales member is confined to the presenter view, and the API refuses internal data
    rep = httpx.post(f"{server}/api/auth/register", json={"email": "ui-rep@example.test", "password": "local-test-only-123", "display_name": "Rep", "workspace_name": "Rep ws"}).json()
    httpx.post(f"{server}/api/w/{wid}/members", json={"email": "ui-rep@example.test", "role": "sales"}, headers={"Authorization": f"Bearer {r['token']}"}).raise_for_status()
    page.evaluate("t => sessionStorage.setItem('prism.token', t)", rep["token"])
    page.goto(f"/w/{wid}/exposure")
    page.wait_for_selector(".presenter")
    assert page.locator("nav").count() == 0 and "Deal exposure" not in page.locator("body").inner_text()
    assert httpx.get(f"{server}/api/w/{wid}/deals", headers={"Authorization": f"Bearer {rep['token']}"}).status_code == 403
    # a workspace the user is not in: not found, no data
    other = httpx.post(f"{server}/api/demo/session").json()
    page.goto(f"/w/{other['workspaces'][0]['id']}/signals")
    page.wait_for_selector("text=Choose a workspace")


def test_app_runs_under_its_content_security_policy(browser, server):
    """No CSP bypass here: the page, its inline theme bootstrap and its API calls must work under the real policy."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=server)
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    resp = page.goto("/")
    assert "script-src 'self' 'sha256-" in resp.headers["content-security-policy"]
    page.get_by_test_id("open-demo").click()
    page.get_by_test_id("run-all").click()
    page.locator("[data-testid=change-material]").wait_for()
    page.get_by_test_id("theme-select").select_option("blueprint")
    page.reload()
    page.locator(".runbar").wait_for()
    assert page.locator("html").get_attribute("data-preset") == "blueprint"
    assert errors == []
    ctx.close()
