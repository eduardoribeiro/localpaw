"""LPW-215: with no devices the page is just the Add a device card, and an offline card says its values are old."""

from pathlib import Path

JS = (
    Path(__file__).resolve().parent.parent / "localpaw" / "web" / "static" / "js" / "cards.js"
).read_text()


def test_empty_list_is_only_the_add_card():
    body = JS[JS.index("function bodyHtml()") : JS.index("function renderCards")]
    assert 'if (!CARDS.length) return `<div class="dgrid">${addCardHtml()}</div>`;' in body
    assert "No devices connected yet" not in JS
    # the in-place patcher must recognise that card, not the old panel, or it would rebuild forever
    assert "box.querySelector('.dadd')" in JS


def test_offline_card_marks_its_readings_as_old():
    assert "const stale = !c.online && (c.facts || []).length > 0;" in JS
    assert "Readings are old" in JS and '<span class="old">(old)</span>' in JS
