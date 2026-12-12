"""The device drawer's Settings tab follows the concept (LPW-180).

Concept: drawer.js `ctlRow`, `controlsBlock`, `pkSettings`, `schedBlock`; app.css `.setrow`, `.sched-row`, `.rtl`.
The tab is a stack of collapsible blocks; every setting is a row (name and what it does on the left, control on the
right) and a write shows its own receipt under the control.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_panel_script_loads import DOM_STUB

STATIC = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static"
JS = STATIC / "js"
DEVICES = (JS / "devices.js").read_text()
SCHEDULES = (JS / "schedules.js").read_text()
ENTITIES = (JS / "entities.js").read_text()
COMMANDS = (JS / "commands.js").read_text()
CSS = (STATIC / "styles.css").read_text()


def test_settings_is_a_stack_of_blocks_in_the_concepts_order():
    sections = DEVICES[DEVICES.index("function renderPanelSections"):]
    order = [
        "${controlsBlock(d, controls)}", "${renderSection('schedules', d, schedules)}", "${mediaBlock(d)}",
        "${timezoneBlock(d)}", "${soundsBlock(d)}", "${deferredBlock(d)}", "${bleBlock(d)}",
    ]
    positions = [sections.index(item) for item in order]
    assert positions == sorted(positions)
    # one run of Settings chunks, so no card of the tab is left behind the Advanced ones
    assert sections.count("<!--tab:settings-->${controlsBlock") == 1


def test_every_card_of_the_tab_is_a_collapsible_block_and_none_is_a_bare_card():
    for name in ("controlsBlock", "mediaBlock", "timezoneBlock", "soundsBlock", "deferredBlock", "bleBlock"):
        body = DEVICES[DEVICES.index(f"function {name}("):]
        body = body[:body.index("\n}\n")]
        assert "block(" in body, name
        assert '<div class="card">' not in body, name
    assert "block(" in SCHEDULES[SCHEDULES.index("function renderTarget("):]


def test_a_setting_is_a_row_with_a_description_and_a_receipt_slot():
    row = ENTITIES[ENTITIES.index("function settingRow("):]
    assert 'class="setrow"' in row and 'class="od-fill"' in row and 'class="ctl"' in row
    assert "receiptHtml(id, key)" in row and 'class="h"' in row
    # the whole switch is a label, so a click on the track toggles it (a bare span made it inert)
    assert '<label class="sw">' in row
    # a number is sent by its Set button, which appears only once it differs from the device
    assert ".setrow .set-btn {\n  display: none;" in CSS and ".setrow input.dirty ~ .set-btn" in CSS


def test_a_write_follows_its_receipt_and_never_claims_more_than_it_has():
    assert "watchReceipt(id, key, r)" in COMMANDS
    watch = ENTITIES[ENTITIES.index("const RECEIPT_TEXT"):ENTITIES.index("function paintReceipt")]
    # `confirmed` is the only state that says so, and it is the device's report; a sent write stays "Sent"
    assert watch.count("Confirmed by its report") == 1
    assert "confirmed: ['ok'" in watch and "sent: ['sent', 'Sent to the device']" in watch
    for failure in ("failed", "rejected", "expired"):
        assert f"{failure}: ['fail'" in watch


def test_a_schedule_ends_in_a_footer_with_its_status_and_a_save_that_is_not_behind_a_disclosure():
    foot = SCHEDULES[SCHEDULES.index("function schedFoot("):SCHEDULES.index("function renderTarget(")]
    assert 'data-action="sched-save"' in foot and 'data-action="sched-revert"' in foot and "sched-status" in foot
    assert "Save to device" in foot and "Discard" in foot
    # Save and Discard are inside .sched, which is what Save's validation walks up to
    assert 'class="sched${dirty' in SCHEDULES[SCHEDULES.index("function renderTarget("):]
    # "in sync" is never claimed: nothing reads a schedule back from the device
    assert "In sync" not in SCHEDULES


def test_a_feeder_schedule_is_days_above_and_a_row_per_meal():
    editor = SCHEDULES[SCHEDULES.index("function renderFeedEditor("):SCHEDULES.index("// `type` 0 is a cleaning")]
    assert editor.index('class="group-head"') < editor.index("${rows ||")
    assert "weekdayBar(id, t.target, group.re, gi)" in editor
    # the meal's time and its portions stay real inputs, so Save validates them like before
    assert 'type="number" class="sched-portion"' in SCHEDULES and 'data-change="sched-meal-time"' in editor


def test_the_raw_schedule_json_lives_in_advanced_and_still_has_its_save():
    raw = SCHEDULES[SCHEDULES.index("function renderRawSchedules("):]
    assert "block(" in raw and 'data-action="save-schedule"' in raw
    assert "onSection('raw-schedules', renderRawSchedules)" in SCHEDULES
    advanced = DEVICES[DEVICES.index("function advancedTab("):DEVICES.index("function productKeyBlock(")]
    assert "renderSection('raw-schedules', d)" in advanced


def test_advanced_is_a_warning_then_blocks_ending_in_the_danger_zone():
    advanced = DEVICES[DEVICES.index("function advancedTab("):DEVICES.index("function productKeyBlock(")]
    order = ["advancedBanner()", "productKeyBlock(d)", "debugBlock(d)", "diagnosticsBlock(d)", "notShownBlock(d, unrouted)",
             "rawCommandBlock(d)", "dangerBlock(d)"]
    positions = [advanced.index(item) for item in order]
    assert positions == sorted(positions)
    for name in ("productKeyBlock", "debugBlock", "diagnosticsBlock", "notShownBlock", "rawCommandBlock", "dangerZone"):
        body = DEVICES[DEVICES.index(f"function {name}("):]
        assert "block(" in body[:body.index("\n}\n")], name
    # no bare card or disclosure is left in the tab, and the one-way action is in the error colour
    sections = DEVICES[DEVICES.index("function renderPanelSections"):DEVICES.index("//: Worked examples")]
    assert 'data-sec="diag"' not in sections and 'data-sec="raw"' not in sections
    assert "{ cls: 'danger' }" in DEVICES and ".drawer .block.danger" in CSS and 'class="act danger"' in DEVICES


def test_deferred_feeds_can_be_cancelled_from_a_list():
    assert "function deferredBlock(" in DEVICES
    listing = DEVICES[DEVICES.index("function deferredList("):DEVICES.index("function deferredBlock(")]
    assert 'data-action="delete-deferred"' in listing and ">Cancel<" in listing


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_switch_row_renders_its_name_description_and_receipt_slot(tmp_path):
    harness = tmp_path / "row.mjs"
    harness.write_text(
        DOM_STUB
        + f"const {{settingRow}} = await import({(JS / 'entities.js').as_uri()!r});\n"
        + """
const sw = {component: 'switch', key: 'child_lock', name: 'Child Lock', value: 1};
const html = settingRow(7, sw);
for (const want of ['class="setrow"', 'Child Lock', 'Locks the buttons on the device.', 'type="checkbox"', 'checked',
                    'data-key="child_lock"', 'class="rcpt"', 'data-rk="7:child_lock"'])
  if (!html.includes(want)) throw new Error('missing ' + want + ' in ' + html);
const sel = settingRow(7, {component: 'select', key: 'flow_mode', name: 'Flow Mode', value: 1,
                           options: ['a', 'b'], option_values: [0, 1]});
if (!/<option selected>b<\\/option>/.test(sel)) throw new Error('select lost its value: ' + sel);
const num = settingRow(7, {component: 'number', key: 'volume', name: 'Volume', value: 4, min: 0, max: 9});
if (!num.includes('0 to 9') || !num.includes('set-btn')) throw new Error('number row: ' + num);
console.log('ROW_OK');
"""
    )
    r = subprocess.run(["node", str(harness)], capture_output=True, text=True, timeout=60)
    assert "ROW_OK" in r.stdout, r.stderr.strip()[:2000]
