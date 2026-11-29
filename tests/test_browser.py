import os

import pytest

from visionline.dataset import freeze, make_demo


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
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(live_server.url)
        expect(page.get_by_role("heading", name="VisionLine Edge QA")).to_be_visible()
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
        station_page = page
        with page.expect_popup() as review_tab:
            page.get_by_role("link", name="Review exceptions (new tab)").click()
        page = review_tab.value
        page.on("pageerror", lambda error: errors.append(str(error)))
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

        history_link = station_page.get_by_role("link", name="Replay history (new tab)")
        with station_page.expect_popup() as history_tab:
            history_link.focus()
            history_link.press("Enter")
        history = history_tab.value
        history.set_viewport_size({"width": 390, "height": 844})
        older_run = history.get_by_role("row").filter(has=history.get_by_role("cell", name="Stopped", exact=True))
        older_run.get_by_role("link").click()
        expect(history.get_by_text("1 / 3", exact=True)).to_be_visible()
        history.get_by_text("Planned source files").click()
        expect(history.get_by_role("listitem").filter(has_text="024.png")).to_be_visible()
        history.get_by_role("link", name="Back to replay history").click()
        complete = history.get_by_role("row").filter(has=history.get_by_role("cell", name="Complete", exact=True))
        complete.get_by_role("link").click()
        history.reload()
        expect(history.get_by_text("3 / 3", exact=True)).to_be_visible()
        run_url = history.url
        failure = history.get_by_role("row").filter(has=history.get_by_role("cell", name="FAIL", exact=True))
        failure.get_by_role("link").click()
        expect(history.get_by_text("False reject", exact=True)).to_be_visible()
        history.get_by_role("link", name=run_url.rstrip("/").split("/")[-1]).click()
        expect(history).to_have_url(run_url)
        assert errors == []
        browser.close()
