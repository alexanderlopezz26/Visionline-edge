import os
import time
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from threading import Event

import pytest
from django.core.management import call_command
from django.db import connections

from visionline.dataset import freeze, make_demo



def _launch_browser(playwright):
    """Use Edge locally and the Playwright-managed Chromium in CI."""
    channel = os.environ.get("VISIONLINE_BROWSER_CHANNEL", "msedge").strip().lower()
    options = {"headless": True}
    if channel not in {"", "bundled", "chromium"}:
        options["channel"] = channel
    return playwright.chromium.launch(**options)


@pytest.mark.django_db(transaction=True)
def test_single_image_retries_after_lost_response(live_server, tmp_path, settings):
    if os.environ.get("VISIONLINE_BROWSER") != "1":
        pytest.skip("Set VISIONLINE_BROWSER=1 to run on installed Microsoft Edge")
    from playwright.sync_api import expect, sync_playwright

    settings.REPLAY_ROOT = tmp_path
    with sync_playwright() as playwright:
        browser = _launch_browser(playwright)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server.url)
        panel = page.locator("#single-panel summary")
        panel.press("Enter")
        expect(page.get_by_text("No source images available.")).to_be_visible()
        panel.press("Enter")
        (tmp_path / "capture.png").write_bytes(b"unreadable synthetic capture")
        panel.press("Enter")
        page.get_by_label("Source image").select_option("capture.png")
        page.get_by_label("Part ID").fill("QA-17")
        receipts = []

        def lose_first_response(route):
            if route.request.method != "POST":
                route.continue_()
                return
            response = route.fetch()
            receipts.append((response.status, response.json()["id"]))
            if len(receipts) == 1:
                route.abort()
            else:
                route.fulfill(response=response)

        page.route("**/api/v1/inspections/", lose_first_response)
        button = page.get_by_role("button", name="Inspect image")
        button.press("Enter")
        expect(page.locator("#single-status")).to_contain_text("retry")
        button.press("Enter")
        expect(page.locator("#single-status")).to_contain_text("Inspection QA-17 was recorded as ERROR using source image capture.png.")
        assert receipts == [(201, receipts[0][1]), (200, receipts[0][1])]
        with page.expect_popup() as record:
            page.get_by_role("link", name="Open inspection record").click()
        expect(record.value).to_have_url(live_server.url + "/api/v1/inspections/" + receipts[0][1] + "/")
        record.value.reload()
        expect(record.value.locator("body")).to_contain_text("QA-17")
        browser.close()


@pytest.mark.django_db(transaction=True)
def test_operator_replay(live_server, tmp_path, settings):
    if os.environ.get("VISIONLINE_BROWSER") != "1":
        pytest.skip("Set VISIONLINE_BROWSER=1 to run on installed Microsoft Edge")
    from playwright.sync_api import expect, sync_playwright

    root = tmp_path / "demo"
    make_demo(root)
    model = tmp_path / "model.json"
    freeze(root, "synthetic", model)
    settings.MODEL_PATH = model
    settings.REPLAY_ROOT = root / "replay"
    for image in settings.REPLAY_ROOT.iterdir():
        if image.name not in {"000.png", "001.png", "024.png"}:
            image.unlink()

    with sync_playwright() as playwright:
        browser = _launch_browser(playwright)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(live_server.url)
        expect(page.get_by_role("heading", name="Inspection station")).to_be_visible()
        expect(page.get_by_role("navigation", name="Primary navigation")).to_be_visible()
        expect(page.locator("#progress-meter")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.get_by_label("Controller scenario").select_option("disconnected")
        page.get_by_role("button", name="Start replay").click()
        expect(page.locator("#decision")).to_have_text("PASS")
        page.get_by_role("button", name="Stop replay").click()
        expect(page.locator("#state")).to_have_text("stopped")
        expect(page.locator("#preview")).to_be_visible()
        page.get_by_label("Controller scenario").select_option("duplicate")
        page.get_by_role("button", name="Start replay").click()
        expect(page.locator("#state")).to_have_text("complete", timeout=10000)
        expect(page.locator("#decision")).to_have_text("ERROR")
        expect(page.locator("#delivery")).to_contain_text("acknowledged")
        expect(page.get_by_role("cell", name="FAIL", exact=True)).to_have_count(1)
        page.get_by_role("link", name="Exception review", exact=True).click()
        page.on("pageerror", lambda error: errors.append(str(error)))
        expect(page).to_have_url(live_server.url + "/review/")
        expect(page.get_by_role("heading", name="Exception review")).to_be_visible()
        failure = page.get_by_role("row").filter(has=page.get_by_role("cell", name="FAIL", exact=True))
        failure.get_by_role("link").click()
        expect(page.get_by_role("img", name="Preview captured for this inspection")).to_be_visible()
        page.get_by_label("Reviewer name or initials").fill("QA")
        page.get_by_label("Disposition").select_option("false_reject")
        page.get_by_label("Review rationale").fill("Fixture checked against the reference part.")
        page.get_by_role("button", name="Record disposition").click()
        expect(page.get_by_text("False reject", exact=True)).to_be_visible()
        expect(page.get_by_text("FAIL", exact=True)).to_be_visible()
        page.get_by_role("link", name="Back to review queue").click()
        expect(page.get_by_role("cell", name="FAIL", exact=True)).to_have_count(0)
        page.get_by_label("Review state").select_option("reviewed")
        page.get_by_role("button", name="Apply filters").click()
        expect(page.get_by_role("cell", name="False reject", exact=True)).to_be_visible()

        page.get_by_role("link", name="Station", exact=True).click()
        expect(page).to_have_url(live_server.url + "/")
        page.get_by_role("link", name="Replay history", exact=True).click()
        expect(page).to_have_url(live_server.url + "/replays/")
        history = page
        history.set_viewport_size({"width": 390, "height": 844})
        older_run = history.get_by_role("row").filter(has=history.get_by_role("cell", name="Stopped", exact=True))
        older_run.get_by_role("link").click()
        expect(history.get_by_text("1 / 3", exact=True)).to_be_visible()
        expect(history.get_by_role("meter", name="Unprocessed outcomes")).to_have_attribute("value", "2")
        history.get_by_text("Planned source files").click()
        expect(history.get_by_role("listitem").filter(has_text="024.png")).to_be_visible()
        history.get_by_role("link", name="Back to replay history").click()
        complete = history.get_by_role("row").filter(has=history.get_by_role("cell", name="Complete", exact=True))
        complete.get_by_role("link").click()
        history.reload()
        expect(history.get_by_text("3 / 3", exact=True)).to_be_visible()
        expect(history.get_by_role("meter", name="ERROR outcomes")).to_have_attribute("value", "1")
        expect(history.get_by_role("meter", name="ERROR outcomes")).to_have_attribute("max", "3")
        run_url = history.url
        failure = history.get_by_role("row").filter(has=history.get_by_role("cell", name="FAIL", exact=True))
        failure.get_by_role("link").click()
        expect(history.get_by_text("False reject", exact=True)).to_be_visible()
        history.get_by_role("link", name=run_url.rstrip("/").split("/")[-1]).click()
        expect(history).to_have_url(run_url)
        assert errors == []
        browser.close()


@pytest.mark.django_db(transaction=True)
def test_process_clock_finishes_after_closing_station_tab(live_server, tmp_path, settings, monkeypatch):
    if os.environ.get("VISIONLINE_BROWSER") != "1":
        pytest.skip("Set VISIONLINE_BROWSER=1 to run on installed Microsoft Edge")
    from playwright.sync_api import expect, sync_playwright

    (tmp_path / "01.png").write_bytes(b"invalid capture fixture")
    settings.REPLAY_ROOT = tmp_path
    call_command("runstation", "--once", stdout=StringIO())
    shutdown = Event()

    def interruptible_sleep(seconds):
        if shutdown.wait(seconds):
            raise KeyboardInterrupt

    monkeypatch.setattr("visionline.management.commands.runstation.sleep", interruptible_sleep)

    def run_clock():
        try:
            call_command("runstation", stdout=StringIO())
        finally:
            connections.close_all()

    with sync_playwright() as playwright, ThreadPoolExecutor(max_workers=1) as executor:
        browser = _launch_browser(playwright)
        context = browser.new_context()
        page = context.new_page()
        status_url = live_server.url + "/api/v1/station/status/"
        page.goto(live_server.url)
        page.get_by_label("Controller scenario").select_option("timeout")
        with page.expect_response(
            lambda response: response.url.endswith("/station/commands/")
            and response.request.post_data_json["action"] == "start"
        ) as started:
            page.get_by_role("button", name="Start replay").click()
        assert started.value.json()["state"] == "running"
        page.close()
        assert context.request.get(status_url).json()["state"] == "running"
        worker = executor.submit(run_clock)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                state = context.request.get(status_url).json()
                if state["state"] == "complete":
                    break
                time.sleep(0.1)
            assert (state["state"], state["position"], state["pending"]) == ("complete", 1, False)
            reopened = context.new_page()
            reopened.goto(live_server.url)
            expect(reopened.locator("#clock")).to_have_text("Process clock")
            expect(reopened.locator("#decision")).to_have_text("ERROR")
            expect(reopened.locator("#delivery-status")).to_have_text("timeout")
            expect(reopened.locator("#delivery-attempts")).to_have_text("Attempts: 3")
        finally:
            shutdown.set()
            worker.result(timeout=5)
            browser.close()



@pytest.mark.django_db(transaction=True)
def test_operator_shell_keyboard_responsive_and_dark_mode(live_server):
    if os.environ.get("VISIONLINE_BROWSER") != "1":
        pytest.skip("Set VISIONLINE_BROWSER=1 to run the browser acceptance checks")
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright:
        browser = _launch_browser(playwright)
        page = browser.new_page(viewport={"width": 320, "height": 800})
        page.goto(live_server.url)
        page.keyboard.press("Tab")
        skip_link = page.get_by_role("link", name="Skip to main content")
        expect(skip_link).to_be_focused()
        expect(skip_link).to_be_visible()
        page.keyboard.press("Enter")
        expect(page.locator("#main-content")).to_be_focused()

        for width in (320, 390, 768, 1280):
            page.set_viewport_size({"width": width, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

        page.emulate_media(color_scheme="dark")
        dark_background = page.locator("body").evaluate("(element) => getComputedStyle(element).backgroundColor")
        assert dark_background == "rgb(16, 25, 35)"
        page.emulate_media(color_scheme="light")
        light_background = page.locator("body").evaluate("(element) => getComputedStyle(element).backgroundColor")
        assert light_background == "rgb(244, 247, 251)"
        browser.close()
