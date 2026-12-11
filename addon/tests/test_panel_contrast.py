"""WCAG AA contrast of the panel's colour tokens (ADR-0018).

Reads the fallback hex values out of styles.css (the ones used outside Home Assistant) for the light
block and the manual dark block, and checks the pairs the panel actually draws: 4.5:1 for text,
3:1 for the focus ring and other non-text marks.
"""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parent.parent / "localpaw/web/static/styles.css").read_text()


def _block(selector: str) -> dict[str, str]:
    m = re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", CSS, re.S)
    assert m, selector
    out = {}
    for name, val in re.findall(r"(--lp-[\w-]+):\s*([^;]+);", m.group(1)):
        hexes = re.findall(r"#[0-9a-fA-F]{6}\b", val)
        if hexes:
            out[name] = hexes[-1]  # the fallback after any var(--host, #hex)
    return out


def _lum(h: str) -> float:
    c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


LIGHT = _block(":root")
DARK = {**LIGHT, **_block(":root[data-theme='dark']")}

TEXT_PAIRS = [
    ("--lp-text", "--lp-bg"),
    ("--lp-text", "--lp-surface"),
    ("--lp-text-2", "--lp-bg"),
    ("--lp-text-2", "--lp-surface"),
    ("--lp-accent-text", "--lp-surface"),
    ("--lp-accent-text", "--lp-bg"),
    ("--lp-btn-fg", "--lp-btn-bg"),
    ("--lp-btn-fg", "--lp-btn-bg-hover"),
    ("--lp-ok", "--lp-ok-bg"),
    ("--lp-warn", "--lp-warn-bg"),
    ("--lp-err", "--lp-err-bg"),
    ("--lp-info", "--lp-info-bg"),
    ("--lp-off", "--lp-off-bg"),
    ("--lp-exp", "--lp-exp-bg"),
    ("--lp-err", "--lp-surface"),
]


@pytest.mark.parametrize("scheme,tokens", [("light", LIGHT), ("dark", DARK)])
@pytest.mark.parametrize("fg,bg", TEXT_PAIRS)
def test_text_pairs_meet_aa(scheme, tokens, fg, bg):
    assert ratio(tokens[fg], tokens[bg]) >= 4.5, f"{scheme}: {fg} on {bg}"


@pytest.mark.parametrize("scheme,tokens", [("light", LIGHT), ("dark", DARK)])
def test_focus_ring_is_visible(scheme, tokens):
    for bg in ("--lp-bg", "--lp-surface"):
        assert ratio(tokens["--lp-focus"], tokens[bg]) >= 3.0, f"{scheme} on {bg}"
