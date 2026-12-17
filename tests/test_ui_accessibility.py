from pathlib import Path
import re


CSS = Path(__file__).resolve().parents[1] / "visionline/static/station.css"


def _tokens(block):
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{3,8})\s*;", block))


def _luminance(hex_color):
    value = hex_color.lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    channels = [int(value[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(foreground, background):
    values = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (values[0] + 0.05) / (values[1] + 0.05)


def _theme_tokens(css, pattern):
    match = re.search(pattern, css, flags=re.DOTALL)
    assert match, f"Missing theme token block: {pattern}"
    return _tokens(match.group(1))


def _assert_text_contrast(tokens):
    for foreground in ("ink", "muted", "faint", "accent"):
        for background in ("page", "surface"):
            ratio = _contrast(tokens[foreground], tokens[background])
            assert ratio >= 4.5, f"--{foreground} on --{background} is {ratio:.2f}:1"
    for foreground, background in (
        ("success", "success-soft"),
        ("warning", "warning-soft"),
        ("danger", "danger-soft"),
    ):
        ratio = _contrast(tokens[foreground], tokens[background])
        assert ratio >= 4.5, f"--{foreground} on --{background} is {ratio:.2f}:1"
    assert _contrast(tokens["focus"], tokens["surface"]) >= 3


def test_light_theme_text_and_status_contrast():
    css = CSS.read_text(encoding="utf-8")
    tokens = _theme_tokens(css, r":root\s*\{([^}]+)\}")
    _assert_text_contrast(tokens)
    assert _contrast("#ffffff", tokens["accent"]) >= 4.5


def test_dark_theme_text_and_status_contrast():
    css = CSS.read_text(encoding="utf-8")
    tokens = _theme_tokens(
        css,
        r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{([^}]+)\}",
    )
    _assert_text_contrast(tokens)
    assert _contrast("#102437", tokens["accent"]) >= 4.5


def test_css_preserves_reduced_motion_and_forced_colors():
    css = CSS.read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "@media (forced-colors: active)" in css
    assert "@media (prefers-color-scheme: dark)" in css


def test_operator_templates_have_skip_links_and_accessible_data_tables():
    root = Path(__file__).resolve().parents[1] / "visionline/templates"
    base_html = (root / "base.html").read_text(encoding="utf-8")
    assert 'href="#main-content"' in base_html
    assert 'id="main-content"' in base_html
    names = ("station.html", "replay_history.html", "replay_detail.html", "review_queue.html", "review_detail.html")
    for name in names:
        html = (root / name).read_text(encoding="utf-8")
        assert '{% extends "base.html" %}' in html
    for name in ("station.html", "replay_history.html", "replay_detail.html", "review_queue.html"):
        html = (root / name).read_text(encoding="utf-8")
        assert '<caption class="visually-hidden">' in html
        assert 'role="region"' in html and 'tabindex="0"' in html


def test_interface_copy_uses_separate_fields_not_middle_dot_metadata():
    root = Path(__file__).resolve().parents[1]
    files = [
        *(root / "visionline/templates" / name for name in (
            "station.html", "replay_history.html", "replay_detail.html",
            "review_queue.html", "review_detail.html",
        )),
        root / "visionline/static/station.js",
    ]
    separator = chr(0x00B7)
    for path in files:
        assert separator not in path.read_text(encoding="utf-8"), f"Centered-dot separator found in {path.name}"

    station = (root / "visionline/templates/station.html").read_text(encoding="utf-8")
    for field in ("count-pass", "count-fail", "count-error", "delivery-status", "delivery-attempts"):
        assert f'id="{field}"' in station
