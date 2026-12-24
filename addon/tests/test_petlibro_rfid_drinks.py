"""The RFID fountain (PLWF305): a drink reported by older firmware, and which tag was at the bowl (LPW-103)."""
import json
from datetime import timezone

from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro import protocol, water_cap
from localpaw.manufacturers.petlibro.service import Service

RFID_FOUNTAIN = "WF02ABC1234BD0001"
PLAIN_FOUNTAIN = "WF01ABC1234BD0001"
GOOD = {"cmd": "WEIGHT_CHANGE_EVENT", "msgId": "w1", "fluctuatingWeight": 42, "fluctuatingSeconds": 31,
        "rfids": [{"rfid": "E200A", "count": 3}, {"rfid": "E200B", "count": 9}]}


def event(serial, model, **kw):
    return protocol.topic(model, serial, "event", "post"), json.dumps(kw).encode()


def test_a_weight_change_event_is_a_drink_with_its_tags_and_nothing_else_is():
    assert water_cap.from_weight_change(GOOD) == {
        "fluctuatingWeight": 42, "fluctuatingSeconds": 31,
        "rfids": [{"rfid": "E200A", "count": 3}, {"rfid": "E200B", "count": 9}]}
    for bad in (None, "x", {}, {"fluctuatingWeight": "42"}, {"fluctuatingWeight": True}, {"fluctuatingWeight": 0},
                {"fluctuatingWeight": -4}, {"fluctuatingWeight": 801}):
        assert water_cap.from_weight_change(bad) is None, bad
    odd = water_cap.from_weight_change({"fluctuatingWeight": 20, "fluctuatingSeconds": "soon",
                                        "rfids": [{"rfid": ""}, {"rfid": None}, "E1", {"rfid": 77, "count": "x"}]})
    assert odd == {"fluctuatingWeight": 20, "fluctuatingSeconds": None, "rfids": [{"rfid": "77", "count": 1}]}


def test_the_tag_scanned_most_is_the_likelier_drinker():
    assert water_cap.best_tag(water_cap.from_weight_change(GOOD)) == "E200B"
    assert water_cap.best_tag({"rfids": []}) is None and water_cap.best_tag({}) is None


async def test_a_weight_change_event_files_the_drink_and_remembers_the_tag():
    svc = Service(timezone.utc)
    seen = []
    svc.on_drink = lambda serial, d: seen.append((serial, d["fluctuatingWeight"], d["fluctuatingSeconds"]))
    assert await svc.handle(*event(RFID_FOUNTAIN, "PLWF305", **GOOD)) == [], "nothing needs answering"
    assert seen == [(RFID_FOUNTAIN, 42, 31)]
    assert svc.devices[RFID_FOUNTAIN].readings["last_drink_tag"] == "E200B"
    await svc.handle(*event(RFID_FOUNTAIN, "PLWF305", cmd="WEIGHT_CHANGE_EVENT", msgId="w2", fluctuatingWeight=10,
                            fluctuatingSeconds=5))
    assert len(seen) == 2 and svc.devices[RFID_FOUNTAIN].readings["last_drink_tag"] == "E200B", \
        "a drink with no tag does not forget the last one"


async def test_a_weight_change_event_that_is_not_a_drink_is_ignored_and_a_failure_stays_inside():
    svc = Service(timezone.utc)
    seen = []
    svc.on_drink = lambda *a: seen.append(a)
    await svc.handle(*event(RFID_FOUNTAIN, "PLWF305", cmd="WEIGHT_CHANGE_EVENT", msgId="w", fluctuatingWeight="x"))
    assert seen == []
    svc.on_drink = lambda *a: 1 / 0
    await svc.handle(*event(RFID_FOUNTAIN, "PLWF305", **GOOD))      # must not raise
    assert svc.devices[RFID_FOUNTAIN].readings["last_drink_tag"] == "E200B"


async def test_a_feeder_sending_the_same_word_is_not_a_fountain_drink():
    svc = Service(timezone.utc)
    seen = []
    svc.on_drink = lambda *a: seen.append(a)
    await svc.handle(*event("AF06ABC1234BD0001", "PLAF301", **GOOD))
    assert seen == [] and "last_drink_tag" not in svc.devices["AF06ABC1234BD0001"].readings


async def test_a_water_cap_burst_with_a_tag_also_sets_the_last_tag():
    svc = Service(timezone.utc)
    topic = protocol.topic("PLWF305", RFID_FOUNTAIN, "event", "post")

    def burst(start, weights, tagged=0):
        return [{"weight": w, "weightPercent": 80, "ts": (start + i) * 1000, "rfid": "E200C" if i < tagged else ""}
                for i, w in enumerate(weights)]
    for content in (burst(0, [2000] * 40), burst(40, [1990, 1985, 1982] + [1980] * 40, tagged=3)):
        await svc.handle(topic, json.dumps({"cmd": "WATER_CAP_EVENT", "msgId": "m", "content": content}).encode())
    assert svc.devices[RFID_FOUNTAIN].readings.get("last_drink_tag") == "E200C"


def test_the_tag_is_a_home_assistant_sensor_only_where_a_tag_was_seen():
    base = {"serial": RFID_FOUNTAIN, "model": "PLWF305", "online": True, "rssi": None, "software": "",
            "hardware": ""}
    doc = plha.state_document({**base, "readings": {"water_grams": 1, "last_drink_tag": "E200B"}})
    assert doc["last_drink_tag"] == "E200B"
    assert "last_drink_tag" not in plha.state_document({**base, "readings": {"water_grams": 1}})
    assert "last_drink_tag" in plha.entities_for("PLWF305")
