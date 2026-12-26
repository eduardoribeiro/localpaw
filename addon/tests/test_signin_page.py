"""LPW-214: the sign-in page follows the concept's, and says only what is true of LocalPaw's own sign-in."""

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "localpaw" / "web"
HTML = (WEB / "templates" / "login.html").read_text()
JS = (WEB / "static" / "js" / "login.js").read_text()


def test_page_has_brand_card_field_and_the_network_line():
    for needle in (
        'class="si-brand"',
        'class="si-card"',
        'id="token"',
        'id="msg"',
        "Everything stays on your network.",
    ):
        assert needle in HTML
    assert "logo-app.svg" in HTML  # the house with the paw, never a different mark


def test_copy_matches_how_the_token_really_works():
    # the token is the owner's own `panel_token` option (>= 24 characters); it is never generated, shown or logged,
    # so the page must not claim an `lp_` prefix or that it can be read in settings or the log
    assert "panel_token" in HTML and "24 characters" in HTML
    assert "lp_" not in HTML and "lp_" not in JS
    assert "add-on log" not in HTML


def test_throttle_and_misconfiguration_are_told_apart_and_lock_the_form():
    assert "r.status === 429" in JS and "r.status === 503" in JS
    assert "5 minutes" in JS  # auth.FAILURE_WINDOW_SECONDS = 300
    assert "{ lock: true }" in JS
    assert "setAttribute('aria-invalid', 'true')" in JS  # an empty aria-invalid means false
    assert "required" not in HTML  # the page's own message shows instead of the browser's tooltip
