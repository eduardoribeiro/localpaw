"""A Bluetooth accessory's and a Petlibro device's drawers are the PetKit drawer's layout (LPW-180).

Same blocks (collapsible), Actions first and sticky, then State, with the parts that only that kind of device has.
"""
from pathlib import Path

DEVICES = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js" / "devices.js").read_text()


def _fn(name: str) -> str:
    start = DEVICES.index(f"function {name}(")
    return DEVICES[start:DEVICES.index("\n}\n", start)]


def test_an_accessory_drawer_is_actions_then_state_connection_identity_with_controls_in_settings():
    sections = _fn("accSections")
    order = ["${guessed}", "actionsBlock(adapter", "${state}", "connectionBlock(a)", "'Identity'", "<!--tab:settings-->"]
    positions = [sections.index(item) for item in order]
    assert positions == sorted(positions)
    assert "block(" in sections and 'class="card' not in sections
    assert "settingRow(a.petkit_id, e, 'ble'" in sections
    assert "'Controls'" in sections


def test_an_accessory_can_always_be_asked_for_a_reading_and_read_only_is_said_not_hidden():
    actions = _fn("accActions")
    assert "ble-read-now" in actions and "press-entity" in actions and "disabled: !canWrite" in actions
    sections = _fn("accSections")
    assert "banner" in sections and "READINGS_ONLY_NOTE" in sections


def test_a_petlibro_drawer_has_the_same_blocks_and_a_danger_block_in_advanced():
    body = _fn("plBody")
    order = ["${plActionsBlock(c)}", "'What it reported'", "'Facts'", "'History'", "<!--tab:advanced-->", "'Forget this device'"]
    positions = [body.index(item) for item in order]
    assert positions == sorted(positions)
    assert "{ cls: 'danger' }" in body and 'class="card' not in body


def test_petlibro_actions_are_buttons_in_the_shared_actions_block_and_keep_their_receipts():
    block = _fn("plActionsBlock")
    assert "actionsBlock(" in block and "data-receipt" in block and "data-feed-portions" in block
    paint = _fn("plPaint")
    # the sticky bar holds a second copy of each button, so every copy is updated
    assert "querySelectorAll" in paint


def test_every_kind_of_drawer_repaints_through_one_helper_that_keeps_the_sticky_bar():
    helper = _fn("paintBody")
    assert "setupPin(body, wasStuck)" in helper
    for stale in ("innerHTML = accBody(a)", "innerHTML = plBody(c)"):
        assert stale not in DEVICES
