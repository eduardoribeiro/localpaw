"""LPW-233: a `<span class="sw">` switch must be clickable on its visible part, like the `<label class="sw">` one."""

from pathlib import Path

CSS = (
    Path(__file__).resolve().parent.parent / "localpaw" / "web" / "static" / "styles.css"
).read_text()


def test_the_switch_input_fills_the_switch_so_a_click_on_it_toggles():
    block = CSS[CSS.index(".sw input {") : CSS.index("}", CSS.index(".sw input {"))]
    assert "inset: 0" in block and "width: 100%" in block and "height: 100%" in block
    assert "width: 0;" not in block
