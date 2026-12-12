"""The top bar and the Devices page header follow the concept (LPW-179).

Concept: shell.js header() and app.css .hdr/.tab/.live/.page-h/.serif-i. The logo is LocalPaw's own, the blue
house with the paw, identical to logo.svg and the add-on's icon.
"""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "localpaw" / "web"
HTML = (WEB / "templates" / "index.html").read_text()
CSS = (WEB / "static" / "styles.css").read_text()


def _header() -> str:
    return HTML[HTML.index("<header>"):HTML.index("</header>")]


def test_the_right_side_is_state_then_add_device_then_theme():
    end = _header()[_header().index('class="hdr-end"'):]
    state, add, theme = end.index('id="wsState"'), end.index('data-action="open-add"'), end.index('data-action="toggle-theme"')
    assert state < add < theme
    assert 'class="live"' in end and 'class="dot"' in end and "pill" not in end


def test_the_theme_button_has_no_border_and_shows_the_theme_it_switches_to():
    assert 'class="act ghost icon-btn"' in _header()
    rule = CSS[CSS.index(".act.icon-btn {"):]
    assert "border-color: transparent" in rule[:rule.index("}")]
    theme = (WEB / "static" / "js" / "theme.js").read_text()
    assert "icon(dark ? 'sun' : 'moon')" in theme
    icons = (WEB / "static" / "js" / "icons.js").read_text()
    assert "\n  sun: '" in icons and "\n  moon: '" in icons


def test_the_brand_is_our_blue_logo_and_the_wordmark():
    head = _header()
    assert 'src="static/logo-app.svg' in head and "<b>Local</b><span>Paw</span>" in head
    logo = (WEB / "static" / "logo-app.svg").read_text()
    assert logo == (WEB / "static" / "logo.svg").read_text()
    assert "#03A9F4" in logo and "#FC560B" not in logo
    # shown inside Home Assistant too, not hidden by the embedded rule
    assert "html.embedded header h1 .full" not in CSS


def test_the_tabs_fill_the_bar_so_the_underline_sits_on_its_edge():
    assert "header nav {\n  align-self: stretch;" in CSS
    assert "bottom: -1px; /* on the bar's bottom border */" in CSS
    nav = CSS[CSS.index("nav button {"):]
    assert "font-size: 16px;" in nav[:nav.index("}")]


def test_home_is_the_serif_accent_word():
    assert "Your pets’ <span class=\"serif-i\">home</span>" in HTML
    rule = CSS[CSS.index(".serif-i {"):]
    rule = rule[:rule.index("}")]
    assert "font-style: italic" in rule and "var(--lp-accent-text)" in rule


def test_the_page_starts_32px_under_the_bar_in_the_same_column():
    assert "main {\n  padding: 32px 24px 64px;\n  max-width: 1280px;" in CSS
    assert "padding: 0 max(24px, calc((100% - 1280px) / 2 + 24px));" in CSS


def test_on_a_phone_the_bar_is_48px_and_leaves_add_device_to_the_devices_page():
    css = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "styles.css").read_text()
    phone = css[css.index("@media (max-width: 680px) {\n  header {"):]
    phone = phone[:phone.index("\n}\n")]
    assert "min-height: 48px" in phone
    assert ".hdr-end .act.primary {\n    display: none;" in phone


def test_group_by_sits_on_one_line():
    css = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "styles.css").read_text()
    rule = css[css.index("#devGroup:not([hidden]) {"):]
    rule = rule[:rule.index("}")]
    assert "flex-direction: row" in rule and "white-space: nowrap" in rule
