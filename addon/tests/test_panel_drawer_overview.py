"""The device drawer's frame and its Overview tab follow the concept (LPW-180).

Concept: drawer.js `pkOverview`, `block`, `groupsFor`, `setupPin`; app.css `.block`, `.stat`, `.dl`, `.pin-bar`,
`.drawer-h`. Only the PetKit Overview and the frame shared by every drawer are covered here; the Petlibro and
Bluetooth accessory Overviews, and the other tabs, are reviewed separately.
"""
import re
from pathlib import Path

from localpaw.manufacturers.petkit.commands import ALL_ACTIONS
from localpaw.web.api.devices import ACTION_GROUP_ORDER, ACTION_GROUPS, ACTION_ICONS

STATIC = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static"
DEVICES = (STATIC / "js" / "devices.js").read_text()
CARDS = (STATIC / "js" / "cards.js").read_text()
ICONS = (STATIC / "js" / "icons.js").read_text()
CSS = (STATIC / "styles.css").read_text()


def _rule(selector: str) -> str:
    """The declarations of the first rule that is exactly `selector {`."""
    start = CSS.index(selector + " {")
    return CSS[start:CSS.index("}", start)]


def test_every_action_has_a_group_and_an_icon_the_panel_can_draw():
    # prettier may wrap a long path onto the next line, so the name is whatever starts a line before the colon
    outline = set(re.findall(r"^  '?([a-z0-9-]+)'?:", ICONS[ICONS.index("export const OUTLINE"):], re.M))
    for key in ALL_ACTIONS:
        assert ACTION_GROUPS.get(key) in ACTION_GROUP_ORDER, f"{key} has no group, so it would fall to Other"
        assert ACTION_ICONS.get(key) in outline, f"{key} has no outline icon"


def test_the_overview_reads_actions_then_state_then_identity():
    sections = DEVICES[DEVICES.index("function renderPanelSections"):]
    assert sections.index("${actionsBlock(d)}") < sections.index("${stateBlock(d, sensors, ents)}") < sections.index(
        "${identityBlock(d)}")
    # the serial / MAC card that opened the tab is gone
    assert 'class="m-k">Serial' not in sections


def test_blocks_fold_and_stay_folded_across_the_repaint():
    assert "const COLLAPSED = new Set()" in DEVICES
    block = DEVICES[DEVICES.index("function block("):DEVICES.index("onAction('toggle-block'")]
    assert 'aria-expanded="${!col}"' in block and "is-collapsed" in block and "${col ? ' hidden' : ''}" in block
    assert ".block.is-collapsed > .block-h" in CSS and ".is-collapsed .blk-chev" in CSS


def test_actions_are_grouped_with_an_icon_each_and_say_only_what_is_true():
    body = DEVICES[DEVICES.index("function actionsBlock("):DEVICES.index("// Show the bar only while")]
    assert 'class="pin-grp"><span class="eyebrow">' in body and "outlineIcon(a.icon" in DEVICES
    # only DESTRUCTIVE_ACTIONS ask (commands.js), so the sentence must not claim every physical action does
    assert "Actions that cannot be undone ask before they run." in body
    assert "Physical actions ask" not in DEVICES


def test_the_actions_bar_sticks_to_the_top_once_the_block_scrolls_away():
    assert "function pinBar(" in DEVICES and "all.length > 3 ? all.slice(0, 2) : all" in DEVICES
    assert "new IntersectionObserver" in DEVICES and "rootMargin" in DEVICES
    # a repaint replaces the bar, so its state is carried over instead of fading in again
    paint = DEVICES[DEVICES.index("function paintPanelBody("):]
    assert "const wasStuck = !!body.querySelector('.pin-bar.is-stuck')" in paint and "setupPin(body, wasStuck)" in paint
    bar = _rule(".pin-bar")
    assert "position: sticky" in bar and "height: 0" in bar


def test_state_is_a_grid_of_tiles_with_raw_json_and_every_entity_behind_disclosures():
    state = DEVICES[DEVICES.index("function stateBlock("):DEVICES.index("function identityBlock(")]
    tile = DEVICES[DEVICES.index("function statTile("):DEVICES.index("const advancedBanner")]
    assert 'class="stats"' in state and "statTile(" in state
    assert 'class="stat-k"' in tile and 'class="stat-v' in tile
    assert "<summary>Raw JSON</summary>" in state and "All entities (" in state
    assert "Show every entity" not in DEVICES
    # a reading nobody has reported is Unknown, not a blank or a zero
    assert "'Unknown'" in state and "data-k=\"unknown\"" in tile
    assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in _rule(".stats")


def test_the_frame_has_no_line_under_the_header_a_borderless_close_and_24px_of_room():
    assert "border-bottom" not in _rule(".drawer-h")
    assert "border-color: transparent" in _rule(".dr-close")
    assert "padding: 16px 24px" in _rule(".drawer-h") and "padding: 0 24px 24px" in _rule(".drawer-body")
    assert "margin: 0 -24px 24px" in _rule(".dtabs") or "margin: 0 -24px 24px;" in CSS
    assert "padding: 24px;" in CSS[CSS.index(".drawer .card {"):CSS.index("}", CSS.index(".drawer .card {"))]


def test_the_drawer_header_shows_the_device_photo_with_the_icon_as_the_fallback():
    assert 'src="static/devices/${esc(c.image || c.type)}.png"' in CARDS[CARDS.index("iconBox"):]
    assert "closest('.dart, .dr-icon')" in CARDS
    assert ".dr-icon.has-img .dicon" in CSS
