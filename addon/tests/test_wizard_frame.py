"""LPW-213: the Add device wizard follows the concept's frame: an 880px dialog, the chosen method's name as its
title, and a stepper of only that method's own steps."""

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "localpaw" / "web"


def test_dialog_has_header_scrolling_body_and_footer():
    html = (WEB / "templates" / "index.html").read_text()
    dlg = html[
        html.index('<dialog id="addDlg"') : html.index(
            "</dialog>", html.index('<dialog id="addDlg"')
        )
    ]
    assert dlg.index("wiz-head") < dlg.index("wiz-main") < dlg.index('id="wizNav"')
    assert 'id="wizSteps"' in dlg and 'id="wizBody"' in dlg


def test_dialog_is_880_wide_and_full_screen_on_a_phone():
    css = (WEB / "static" / "styles.css").read_text()
    assert "width: min(880px, calc(100vw - 32px));" in css
    assert (
        "height: 100dvh;"
        in css[css.index(".adddlg.wiz {", css.index("@media (max-width: 768px)")) :]
    )


def test_stepper_counts_only_the_chosen_methods_steps():
    js = (WEB / "static" / "js" / "wizard.js").read_text()
    paint = js[js.index("function paint()") : js.index("async function goTo")]
    assert "W.method.steps.length" in paint  # brand and method are not stepper steps
    assert "stepper.hidden = !W.method" in paint
    assert "W.method.title" in paint  # the dialog is titled for the method
    assert "data-done" in paint and "aria-current" in paint


def test_brand_tiles_become_rows_on_a_phone():
    css = (WEB / "static" / "styles.css").read_text()
    phone = css[css.index("@media (max-width: 768px) {\n  .brandgrid") :]
    assert "grid-template-columns: 1fr" in phone.split(".brand-tile {")[0]
    assert ".brand-name" in phone and ".brand-tile .tag" in phone
    js = (WEB / "static" / "js" / "wizard.js").read_text()
    assert 'class="brand-name"' in js
