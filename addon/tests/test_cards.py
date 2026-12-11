"""The Devices page's cards: what is urgent, which actions answer it, which facts show."""
import pytest

from localpaw.manufacturers.petkit import cards
from localpaw.web.api.cards import accessory_card


def ent(key, value=None, component="sensor", name=None, **kw):
    return {"key": key, "name": name or key, "value": value, "component": component,
            "unit": kw.get("unit"), "device_class": None, "options": [], "option_values": []}


def test_waste_bin_full_is_a_bad_alert_and_scoop_leads():
    ents = [ent("waste_bin", 1, "binary_sensor"), ent("cleaning_start", None, "button", "Scoop"),
            ent("deodorize", None, "button", "Deodorize"), ent("dump_litter", None, "button")]
    alerts = cards.alerts_for(ents)
    assert alerts == [{"level": "bad", "text": "Waste bin full", "key": "waste_bin"}]
    acts = cards.actions_for("litter", ents, {"cleaning_start", "deodorize", "dump_litter"})
    assert [a["label"] for a in acts] == ["Scoop", "Deodorize"]


@pytest.mark.parametrize("v", [0, "0", None, False])
def test_waste_bin_not_full_is_quiet(v):
    assert cards.alerts_for([ent("waste_bin", v, "binary_sensor")]) == []


def test_empty_hopper_two_only_fires_for_that_hopper():
    ents = [ent("hopper1_level", 1), ent("hopper2_level", 0)]
    assert [a["text"] for a in cards.alerts_for(ents)] == ["Hopper 2 is empty"]


def test_unknown_hopper_reading_does_not_fire():
    assert cards.alerts_for([ent("hopper1_level", None)]) == []


def test_food_low_is_deliberately_not_an_alert():
    assert cards.alerts_for([ent("food_low", 1, "binary_sensor")]) == []


def test_dual_feeder_offers_feed_one_and_two():
    ents = [ent("feed_hopper_1", None, "button"), ent("feed_hopper_2", None, "button"),
            ent("feed", None, "button")]
    acts = cards.actions_for("feeder", ents, {"feed_hopper_1", "feed_hopper_2", "feed"})
    assert [a["label"] for a in acts] == ["Feed 1", "Feed 2"]


def test_single_feeder_offers_feed_and_an_action_the_table_does_not_know_is_skipped():
    ents = [ent("feed", None, "button"), ent("feed_hopper_1", None, "button")]
    acts = cards.actions_for("feeder", ents, {"feed"})
    assert [a["key"] for a in acts] == ["feed"]


def test_status_offline_beats_alerts_and_alerts_beat_online():
    a = [{"level": "bad", "text": "x", "key": "k"}]
    assert cards.status_for(False, a)["text"] == "Offline"
    assert cards.status_for(True, a) == {"level": "bad", "text": "Needs attention"}
    assert cards.status_for(True, []) == {"level": "ok", "text": "Online"}


def test_facts_are_capped_and_entity_shaped():
    ents = [ent("filter_percent", 97, unit="%"), ent("battery", 100), ent("drink_times", 4)]
    facts = cards.facts_for("fountain", ents)
    assert [f["key"] for f in facts] == ["filter_percent", "battery"]
    assert facts[0]["value"] == 97 and facts[0]["unit"] == "%"


def test_category_of_unknown_codename_is_other():
    assert cards.category_of("zzz") == "other"
    assert cards.category_of("t4") == "litter" and cards.category_of("ctw3") == "fountain"


def test_accessory_card_names_its_parent_and_follows_parent_liveness():
    view = {"petkit_id": 7, "ble_type": "ctw3", "name": "Fountain", "parent_name": "Feeder",
            "parent_online": False, "last_seen": 0, "link_with": 3,
            "relay": "full", "control_blocked": None,
            "entities": [ent("filter_percent", 97), ent("reset_filter", None, "button", "Reset Filter")]}
    c = accessory_card(view)
    assert c["via"] == "Via Feeder (Bluetooth)" and c["status"]["text"] == "Offline"
    assert c["parent"] == 3 and [a["key"] for a in c["actions"]] == ["reset_filter"]
    # Behind a parent that cannot pass a write on, the button would only fail.
    c = accessory_card({**view, "relay": "readings_only", "control_blocked": "why"})
    assert c["actions"] == [] and c["via"] == "Via Feeder (Bluetooth) · readings only"


async def test_cards_endpoint_serves_a_litter_box_with_scoop():
    from tests.test_panel import _mk_client, _panel
    from localpaw.devices.registry import DeviceRegistry

    reg = DeviceRegistry()
    d = reg.get_or_create(petkit_id=1, device_type="t4", serial_number="SN")
    d.state["boxFull"] = 1
    app, _reg, _hub = _panel(reg=reg)
    c = await _mk_client(app)
    try:
        body = await (await c.get("/api/cards")).json()
    finally:
        await c.close()
    assert len(body) == 1
    card = body[0]
    assert card["category"] == "litter" and card["kind"] == "device"
    assert card["alerts"][0]["text"] == "Waste bin full"
    assert card["actions"][0]["label"] == "Scoop"


def test_index_keeps_every_old_section_and_has_the_four_places():
    from pathlib import Path
    html = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "templates"
            / "index.html").read_text()
    for tab in ("devices", "pets", "activity", "settings"):
        assert f'data-tab="{tab}"' in html
    for view in ("devices", "timeline", "pets", "provision", "log", "capture", "patchers", "setup"):
        assert f'id="tab-{view}"' in html, f"section tab-{view} must stay reachable"
    assert 'id="devCards"' in html and 'id="devDrawer"' in html and 'id="addDlg"' in html


def test_every_drawer_tab_is_fed_by_markers_and_has_its_handlers():
    from pathlib import Path
    js_dir = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
    devices = (js_dir / "devices.js").read_text()
    nav = (js_dir / "nav.js").read_text()
    for tab in ("overview", "settings", "advanced"):
        assert f"<!--tab:{tab}-->" in devices, f"no card is tagged for the {tab} tab"
    assert "onAction('drawer-tab'" in devices
    # the Timeline tab embeds the real timeline (timeline.js) in a slot; there is no hand-off button
    assert 'class="tl-slot"' in devices and "mountTimeline(slot" in devices
    assert "show-device-activity" not in devices and "show-device-activity" not in nav
    # every danger-zone control stays reachable: the Advanced tab holds the diag/danger/raw cards
    assert devices.index("<!--tab:advanced-->", devices.index('data-sec="rawstate"')) > 0


def _wizard_js() -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
            / "wizard.js").read_text()


def test_wizard_offers_brands_first_and_tuya_is_still_coming():
    js = _wizard_js()
    assert "{ id: 'petkit', name: 'PetKit' }" in js
    # Petlibro is on offer, labelled experimental, since the dedicated broker exists (ADR-0013)
    assert "id: 'petlibro', name: 'Petlibro', tag: 'Experimental'" in js
    assert "id: 'tuya', name: 'Tuya', disabled:" in js
    # the first step is the brand, the second the method, then the method's own steps
    assert "brandStep,\n  ...(W.brand ? [methodStep] : [])" in js


def test_wizard_does_not_call_any_other_device_connected():
    # Every other device heartbeats every few seconds, so "any newer heartbeat" reported success
    # for the wrong device. A known device only counts if it was offline or quiet at the start.
    js = _wizard_js()
    assert "wasQuiet" in js and "was && wasQuiet(was)" in js


def test_wizard_never_keeps_the_wifi_password_after_it_closes():
    js = _wizard_js()
    assert "W = fresh(); // the Wi-Fi password goes with it" in js
    assert "console." not in js


def test_provisioning_engine_reports_through_a_reporter_not_the_page():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
          / "provision.js").read_text()
    assert "function plog(line) {\n  REP.log(line);" in js
    for stage in ("identify", "credentials", "join", "finish", "choose", "connect"):
        assert f"pstage('{stage}')" in js, stage
    assert "document.getElementById('p-log')" in js  # only inside the page's own reporter


def test_the_accessory_form_lives_in_the_wizard_not_on_the_device_page():
    from pathlib import Path
    js_dir = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
    devices = (js_dir / "devices.js").read_text()
    wizard = (js_dir / "wizard.js").read_text()
    # gone from the device page: the three ways in and their handlers
    for gone in ("ble-pair", "ble-cloud-import", "'ble-relay'", "Add by hand", "importFromCloudBlock",
                 "relayElsewhereBlock"):
        assert gone not in devices, f"{gone} should have moved to the wizard"
    # what stays: the linked list, unpair, and one button into the wizard
    assert "ble-unpair" in devices and 'data-action="wiz-relay-from"' in devices
    # in the wizard: import, move and by hand, each reaching the same endpoints as before
    for want in ("wiz-import", "wiz-move", "wiz-pair", "wiz-relay-from", "'ble/import'",
                 "'/relay'", "postJson('ble',", "link_with: Number(d.parent)"):
        assert want in wizard, f"wizard is missing {want}"
    assert "relayAddStep" not in wizard  # the "go and do it on the device page" step is gone


def test_bluetooth_setup_is_switched_off_on_the_choice_when_the_browser_cannot_do_it():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
          / "wizard.js").read_text()
    # the reason is shown on the 'How' step, and a forced click is refused too
    assert "unavailable()" in js and "'Needs HTTPS'" in js and "'Chrome / Edge only'" in js
    assert "!(W.method.unavailable && W.method.unavailable())" in js
    assert 'class="card notice wiz-why"' in js
    # the 'Get ready' step keeps its own warning for anyone who lands there anyway
    assert "provisionWarning(hasBt, window.isSecureContext)" in js


def test_actions_say_why_they_are_disabled():
    from localpaw.web.api.cards import OFFLINE_REASON, with_disabled_reason

    acts = [{"key": "feed", "label": "Feed", "destructive": False, "prompt": None}]
    off = with_disabled_reason(acts, OFFLINE_REASON)
    assert off[0]["disabled_reason"] == OFFLINE_REASON and off[0]["key"] == "feed"
    assert with_disabled_reason(acts, None)[0]["disabled_reason"] is None
    assert "disabled_reason" not in acts[0]  # the input is not mutated
