"""Petlibro devices as Home Assistant entities: read-only, only for readings the device sent."""
import json

from localpaw.manufacturers.petlibro import ha as plha

SERIAL = "WF04010302AB61323F2F"


def dev(**kw):
    base = {"serial": SERIAL, "model": "PLWF116", "enrolled": True, "online": True, "rssi": -60,
            "software": "0.3.61", "hardware": "1.0.0",
            "readings": {"water_grams": 2746, "water_percent": 80, "battery_percent": 100, "pump_on": True,
                         "light_on": True, "low_water": False, "low_water_below_g": 750,
                         "filter_due_ms": 1798664225717}}
    base.update(kw)
    return base


class FakePublisher:
    def __init__(self, connected=True):
        self.connected = connected
        self.sent: list[tuple[str, str]] = []

    async def publish_raw(self, topic, payload, *, retain=True):
        if not self.connected:
            return False
        self.sent.append((topic, payload))
        return True

    def topics(self):
        return [t for t, _ in self.sent]


def test_state_document_has_only_what_the_device_sent_and_a_utc_filter_date():
    doc = plha.state_document(dev())
    assert doc["water_grams"] == 2746 and doc["pump_on"] is True and doc["rssi"] == -60
    assert doc["filter_due"].endswith("+00:00") and "low_water_below_g" not in doc
    assert plha.state_document(dev(readings={}, rssi=None)) == {}
    assert "battery_percent" not in plha.state_document(dev(readings={"water_grams": 1}))


async def test_each_entity_is_announced_once_with_stable_ids_and_state_follows():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    configs = {t: json.loads(p) for t, p in pub.sent if t.endswith("/config")}
    assert f"homeassistant/sensor/petlibro_{SERIAL}_water_grams/config" in configs
    assert f"homeassistant/binary_sensor/petlibro_{SERIAL}_pump_on/config" in configs
    pump = configs[f"homeassistant/binary_sensor/petlibro_{SERIAL}_pump_on/config"]
    assert pump["unique_id"] == f"petlibro_{SERIAL}_pump_on" and pump["device"]["identifiers"] == [f"petlibro_{SERIAL}"]
    assert pump["state_topic"] == f"localpaw/petlibro/{SERIAL}/state" and "command_topic" not in pump
    n = len(pub.sent)
    await ha.sync([dev()])
    assert len(pub.sent) == n, "nothing changed, nothing published"
    assert json.loads(dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/state"])["water_grams"] == 2746
    assert dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/availability"] == "online"


async def test_no_entity_for_a_reading_that_was_never_sent_and_none_for_an_unseen_device():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev(readings={"water_grams": 10}, rssi=None)])
    assert [t for t in pub.topics() if t.endswith("/config")] == [f"homeassistant/sensor/petlibro_{SERIAL}_water_grams/config"]
    pub2 = FakePublisher()
    await plha.PetlibroHA(pub2).sync([dev(readings={}, rssi=None)])
    assert pub2.sent == []


async def test_a_device_that_goes_quiet_is_announced_offline_and_a_new_reading_adds_its_entity():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev(readings={"water_grams": 10})])
    await ha.sync([dev(readings={"water_grams": 10}, online=False)])
    assert dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/availability"] == "offline"
    await ha.sync([dev(readings={"water_grams": 10, "battery_percent": 90})])
    assert f"homeassistant/sensor/petlibro_{SERIAL}_battery_percent/config" in pub.topics()


async def test_reset_replays_everything_and_a_down_broker_publishes_nothing_and_never_raises():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    first = len(pub.sent)
    ha.reset()
    await ha.sync([dev()])
    assert len(pub.sent) == 2 * first
    down = FakePublisher(connected=False)
    await plha.PetlibroHA(down).sync([dev()])
    assert down.sent == []

    class Boom(FakePublisher):
        async def publish_raw(self, *a, **k):
            raise RuntimeError("broker gone")
    await plha.PetlibroHA(Boom()).sync([dev()])


async def test_a_device_that_is_not_enrolled_is_not_published():
    pub = FakePublisher()
    await plha.PetlibroHA(pub).sync([dev(enrolled=False)])
    assert pub.sent == []
