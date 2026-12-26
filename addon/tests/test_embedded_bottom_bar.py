"""LPW-216: inside Home Assistant on a phone the bottom tab bar adds no safe-area padding of its own."""

from pathlib import Path

CSS = (
    Path(__file__).resolve().parent.parent / "localpaw" / "web" / "static" / "styles.css"
).read_text()


def test_standalone_keeps_the_safe_area_and_embedded_drops_it():
    assert (
        "padding-bottom: env(safe-area-inset-bottom);" in CSS
    )  # the home indicator must not cover the bar
    i = CSS.index("html.embedded header nav {")
    assert "padding-bottom: 0;" in CSS[i : i + 60]
    assert (
        CSS.rindex("@media (max-width: 680px)", 0, i)
        > CSS.rindex("}\n/* Inside Home Assistant", 0, i) - 1
    )
