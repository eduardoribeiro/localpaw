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


def test_a_petlibro_drawer_uses_the_same_blocks_in_the_same_order_as_every_device():
    body = _fn("plBody")
    order = ["${plActionsBlock(c)}", "${state}", "'Identity'", "'History'", "<!--tab:settings-->", "${plControlsBlock(c)}",
             "<!--tab:advanced-->", "${advancedBanner()}", "${dangerZone(id"]
    positions = [body.index(item) for item in order]
    assert positions == sorted(positions)
    assert "'State'" in body and 'class="card' not in body
    # the names the PetKit drawer uses, not private ones
    for private in ("What it reported", "'Facts'", "Forget this device'\n"):
        assert private not in body.replace("label: 'Forget this device'", "")


def test_a_petlibro_setting_is_the_same_row_every_devices_settings_are_with_the_shared_receipt():
    block, row = _fn("plControlsBlock"), _fn("plSettingRow")
    assert "plSettingRow(" in block and "'Controls'" in block and "'Settings'" in block
    for part in ('class="setrow"', 'class="ctl"', "receiptHtml(id, e.key)", 'data-change="petlibro-entity-switch"',
                 "const dis = c.online"):
        assert part in row, part
    # no button stands in for a switch
    assert "petlibro-control" not in DEVICES and "Turn pump" not in DEVICES


def test_petlibro_feeding_is_in_the_shared_actions_block_with_the_shared_receipt():
    block = _fn("plActionsBlock")
    assert "actionsBlock(" in block and "receiptHtml(c.id, 'feed_now')" in block and "data-feed-portions" in block
    assert "watchReceipt(serial, 'feed_now', r)" in DEVICES
    assert "PL_RECEIPTS" not in DEVICES and "plPaint" not in DEVICES


def test_every_kind_of_device_ends_in_the_same_advanced_banner_and_danger_zone():
    assert DEVICES.count("advancedBanner()") >= 3  # PetKit, Petlibro, accessory
    for body in (_fn("accSections"), _fn("plBody"), _fn("advancedTab")):
        assert "advancedBanner()" in body
    assert "dangerZone(" in _fn("accSections") and 'data-action="ble-unpair"' in _fn("accSections")
    assert "dangerZone(" in _fn("plBody") and "dangerZone(" in _fn("dangerBlock")


def test_every_kind_of_drawer_repaints_through_one_helper_that_keeps_the_sticky_bar():
    helper = _fn("paintBody")
    assert "setupPin(body, wasStuck)" in helper
    for stale in ("innerHTML = accBody(a)", "innerHTML = plBody(c)"):
        assert stale not in DEVICES
