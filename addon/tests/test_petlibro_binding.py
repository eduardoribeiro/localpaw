"""LPW-238: a device's BINDING registration on system/post is answered (Petlibro Local v2026.12.7, PR #55)."""
import json
import logging
from datetime import timezone

from localpaw.manufacturers.petlibro import protocol
from localpaw.manufacturers.petlibro.service import Service

FOUNTAIN = "WF02ABC1234BD0001"
FEEDER = "AF05ABC1234BD0001"


def topic(model, serial, channel="system", direction="post"):
    return protocol.topic(model, serial, channel, direction)


def binding(**kw):
    return json.dumps({"cmd": "BINDING", "msgId": "b1", "memberId": 424242, "type": 2, "mac": "aa:bb",
                       "hardwareVersion": "1.0.0", "softwareVersion": "1.0.21", **kw}).encode()


async def test_a_binding_is_answered_on_system_sub_with_the_same_msg_id():
    svc = Service(timezone.utc, None)
    out = await svc.handle(topic("PLWF305", FOUNTAIN), binding(pid="PLWF305"))
    assert [t for t, _ in out] == [topic("PLWF305", FOUNTAIN, direction="sub")]
    assert json.loads(out[0][1])["cmd"] == "BINDING" and json.loads(out[0][1])["msgId"] == "b1"
    assert json.loads(out[0][1])["code"] == 0


async def test_the_versions_it_reports_are_kept_and_the_device_is_online():
    seen = []

    async def on_update(st):
        seen.append((st.software, st.hardware))
    svc = Service(timezone.utc, on_update)
    await svc.handle(topic("PLWF305", FOUNTAIN), binding())
    st = svc.devices[FOUNTAIN]
    assert (st.software, st.hardware) == ("1.0.21", "1.0.0") and st.online and seen == [("1.0.21", "1.0.0")]
    await svc.handle(topic("PLWF305", FOUNTAIN), binding())  # nothing changed: no second update
    assert len(seen) == 1


async def test_a_binding_that_already_carries_a_code_is_itself_an_answer_and_is_not_answered():
    svc = Service(timezone.utc, None)
    assert await svc.handle(topic("PLWF305", FOUNTAIN), binding(code=0)) == []


async def test_a_cloud_echo_is_never_answered():
    svc = Service(timezone.utc, None)
    assert await svc.handle(topic("PLWF305", FOUNTAIN), binding(linkId="x")) == []


async def test_a_binding_on_another_channel_or_the_wrong_model_is_not_answered():
    svc = Service(timezone.utc, None)
    assert await svc.handle(topic("PLWF305", FOUNTAIN, "event"), binding()) == []
    assert await svc.handle(topic("PLWF106", FOUNTAIN), binding()) == []  # a serial that is not that model's


async def test_a_luma_litter_box_is_told_nothing():
    assert "PLLB001" in protocol.LITTERBOX_MODELS
    svc = Service(timezone.utc, None)
    serial = "LB01ABC1234BD0001"
    protocol.register_model(serial[:4], "PLLB001")
    out = await svc.handle(topic("PLLB001", serial), binding())
    assert out == []


async def test_the_account_number_is_not_logged(caplog):
    caplog.set_level(logging.DEBUG)
    svc = Service(timezone.utc, None)
    await svc.handle(topic("PLWF305", FOUNTAIN), binding())
    assert "424242" not in caplog.text
    assert protocol.redact({"memberId": 424242})["memberId"] == "***"
