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
        page.get_by_label("Controller scenario").select_option("duplicate")
        page.get_by_role("button", name="Start replay").click()
        expect(page.locator("#decision")).to_have_text("PASS")
        expect(page.locator("#preview")).to_be_visible()
        page.get_by_role("button", name="Stop replay").click()
        expect(page.locator("#state")).to_have_text("stopped")
        page.get_by_role("button", name="Start replay").click()
        expect(page.locator("#state")).to_have_text("complete", timeout=10000)
        expect(page.locator("#decision")).to_have_text("ERROR")
        expect(page.locator("#delivery")).to_contain_text("acknowledged")
        expect(page.get_by_role("cell", name="FAIL", exact=True)).to_have_count(1)
        assert errors == []
        browser.close()
