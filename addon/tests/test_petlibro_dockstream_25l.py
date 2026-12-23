"""The 2.5 L Dockstream (PLWF105, serial WF01...) under its own model code (LPW-195)."""
import json
from datetime import timezone

import pytest

from localpaw.manufacturers.petlibro import dockstream, families, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.service import Service

WF01 = "WF01ABC1234BD0001"
WF04 = "WF04010302AB61323F2F"


def test_a_wf01_serial_may_speak_either_model_and_no_other_serial_may_borrow_it():
    assert protocol.models_for_serial(WF01) == ("PLWF106", "PLWF105")
    assert protocol.models_for_serial(WF04) == ("PLWF116",)
    assert protocol.models_for_serial("ZZ99") == () and protocol.models_for_serial("") == ()
    assert protocol.model_for_serial(WF01) == "PLWF106", "the primary code is unchanged"
    assert families.family_of("PLWF105").name == "fountain"


def test_the_acl_allows_its_own_serial_under_either_code_only():
    ok = Policy(None).topic_allowed
    for model in ("PLWF106", "PLWF105"):
        assert ok(WF01, f"dl/{model}/{WF01}/device/heart/post", "publish")
        assert ok(WF01, f"dl/{model}/{WF01}/device/#", "subscribe")
    assert not ok(WF01, f"dl/PLWF116/{WF01}/device/heart/post", "publish")
    assert not ok(WF04, f"dl/PLWF105/{WF04}/device/heart/post", "publish"), "another prefix cannot claim it"
    assert not ok(WF01, f"dl/PLWF105/{WF04}/device/heart/post", "publish"), "still only its own serial"


async def test_a_plwf105_report_is_handled_and_answered_under_the_model_it_used():
    svc = Service(timezone.utc)
    topic = protocol.topic("PLWF105", WF01, "event", "post")
    replies = await svc.handle(topic, json.dumps({"cmd": "DEVICE_START_EVENT", "msgId": "s"}).encode())
    assert replies and all(t.startswith(f"dl/PLWF105/{WF01}/") for t, _ in replies)
    assert svc.devices[WF01].model == "PLWF105"
    await svc.handle(topic, json.dumps({"cmd": "ATTR_PUSH_EVENT", "currentWeight": 1500, "lowWater": 500}).encode())
    assert svc.devices[WF01].readings["water_grams"] == 1500.0


def test_low_water_takes_the_empty_container_off_a_plwf105_and_leaves_the_dockstream_2_alone():
    # Scale 1050 g = container (about 600) + 450 g water, below the 500 level; the raw number would say fine.
    assert dockstream.low_water({"water_grams": 1050, "low_water_below_g": 500, "_model": "PLWF105"}) is True
    assert dockstream.low_water({"water_grams": 1300, "low_water_below_g": 500, "_model": "PLWF105"}) is False
    assert dockstream.low_water({"water_grams": 1050, "low_water_below_g": 1100, "_model": "PLWF106"}) is True
    assert dockstream.low_water({"water_grams": 1050, "low_water_below_g": 500}) is False
    assert dockstream.low_water({"water_grams": 100, "_model": "PLWF105"}) is None


async def test_the_service_derives_low_water_with_the_devices_own_model():
    svc = Service(timezone.utc)
    topic = protocol.topic("PLWF105", WF01, "event", "post")
    await svc.handle(topic, json.dumps({"cmd": "ATTR_PUSH_EVENT", "currentWeight": 1050, "lowWater": 500}).encode())
    assert svc.devices[WF01].readings["low_water"] is True


def test_a_plwf105_has_no_pump_entity_and_the_others_still_do():
    assert "pump_on" not in plha.entities_for("PLWF105") and "light_on" in plha.entities_for("PLWF105")
    assert "pump_on" in plha.entities_for("PLWF106") and "pump_on" in plha.entities_for("PLWF116")
    assert plha.NAMES["PLWF105"] == "Dockstream (2.5 L)"


async def test_a_pump_command_to_a_plwf105_is_refused_and_a_light_command_is_not():
    svc = Service(timezone.utc)
    sent = []

    async def publish(topic, body):
        sent.append(topic)
    svc.attach_publisher(publish)
    await svc.handle(protocol.topic("PLWF105", WF01, "event", "post"), json.dumps({"cmd": "ATTR_PUSH_EVENT",
                                                                                       "lightSwitch": 0}).encode())
    pump = await svc.command(WF01, "pump", True)
    assert pump.state.value == "rejected" and "no 'pump' control" in pump.detail and not sent
    light = await svc.command(WF01, "light", True)
    assert light.state.value == "sent" and sent == [f"dl/PLWF105/{WF01}/device/service/sub"]
