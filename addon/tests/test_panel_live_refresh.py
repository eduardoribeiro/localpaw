"""Live updates repaint what changed, not the whole Devices page (LPW-177).

Every device message and every 25 s keep-alive runs loadDevices(). The drawer's tab used to be one value shared
by all drawers, so a hidden panel being repainted reset the open one to Overview, and the card grid was rebuilt
whenever any card's last_seen moved.
"""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"


def _js(name: str) -> str:
    return (JS / name).read_text()


def _body(src: str, head: str) -> str:
    """The source of one top-level function, from its head to the next top-level line."""
    start = src.index(head)
    end = re.search(r"\n(?:function |const |let |onAction|onToggle|export )", src[start + len(head):])
    return src[start:start + len(head) + (end.start() if end else len(src))]


def test_the_selected_tab_is_kept_per_drawer_not_shared():
    devices = _js("devices.js")
    assert "DRAWER_TAB" not in devices and "TAB_FOR" not in devices
    assert "const TAB_OF = new Map()" in devices
    with_tabs = _body(devices, "function withTabs(")
    # painting a drawer reads its own tab and changes no other drawer's
    assert "tabOf(id)" in with_tabs and "TAB_OF.set" not in with_tabs and "TAB_OF.delete" not in with_tabs


def test_a_drawer_that_closes_forgets_its_tab():
    devices = _js("devices.js")
    for handler in ("onToggle('dev-panel'", "onToggle('acc-panel'", "onToggle('pl-panel'"):
        assert "TAB_OF.delete(" in _body(devices, handler), handler


def test_a_refresh_paints_only_the_open_petlibro_drawer_and_paints_it_on_open():
    devices = _js("devices.js")
    load = _body(devices, "async function loadDevices(")
    pl = load[load.index("for (const c of plCards)"):]
    assert pl.index("if (!panel.open) continue;") < pl.index("plBody(c)")
    assert 'data-toggle="pl-panel"' in devices
    assert "plBody(c)" in _body(devices, "onToggle('pl-panel'")


def test_an_accessory_drawer_is_not_repainted_under_the_cursor():
    load = _body(_js("devices.js"), "async function loadDevices(")
    acc = load[load.index("for (const a of ACCESSORIES)"):]
    assert "panel.open && !typingIn(panel)" in acc


def test_the_card_grid_is_rebuilt_only_when_its_layout_changes():
    cards = _js("cards.js")
    render = _body(cards, "function renderCards(")
    assert "JSON.stringify(CARDS)" not in render, "the whole list as the signature rebuilt on every last_seen"
    assert "layout !== LAST_LAYOUT || !patchCards(box)" in render
    patch = _body(cards, "function patchCards(")
    # a card in use is left alone, and the product photo (.dart) is never replaced
    assert "el.contains(document.activeElement)" in patch and ".more-menu:not([hidden])" in patch
    assert "['.dtop', '.dbody']" in patch and "outerHTML" not in patch and "replaceWith" not in patch


def test_the_skeleton_is_only_for_the_first_load():
    assert "LAST_LAYOUT === null" in _body(_js("cards.js"), "function showSkeleton(")


def test_an_open_drawers_header_follows_its_device_on_every_update():
    # LPW-178: the status / link / "heard" line was painted only by applySelection(), so it went stale
    cards = _js("cards.js")
    render = _body(cards, "function renderCards(")
    assert "paintDrawerHeader(" in render and "SELECTED !== null" in render
    header = _body(cards, "function paintDrawerHeader(")
    assert "headerState(c)" in header
    # text only: no focus, scroll or photo work, so it is safe on every live update
    assert "focus" not in header and "scroll" not in header and "drIcon" not in header
    assert "paintDrawerHeader(" in _body(cards, "function applySelection(")
