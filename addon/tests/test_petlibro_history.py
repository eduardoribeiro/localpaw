"""Petlibro readings in the shared history (LPW-16): synthetic reports, a real event store."""
import json

from sqlalchemy import select

from localpaw.events.models import HistoryReading
from localpaw.events.store import EventStore
from localpaw.manufacturers.petlibro import history, protocol
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime

SERIAL = "WF01ABC1234BD0001"
MODEL = "PLWF106"


def t(channel):
    return protocol.topic(MODEL, SERIAL, channel, "post")


def body(**kw):
    return json.dumps(kw).encode()


async def rows(store):
    async with store._read() as session:
        return list(await session.scalars(select(HistoryReading).order_by(HistoryReading.id)))


def test_only_numbers_a_report_carried_become_readings():
    state = {"water_grams": 1800.0, "battery_percent": 80, "pump_on": True, "filter_due_ms": 1}
    assert history.readings_from(state, {"water_grams", "pump_on", "filter_due_ms"}) == [
        ("water.level", 1800.0, "g", "reported")]
    assert history.readings_from(state, set()) == []  # stale merged state is never re-sampled
    assert history.readings_from({"water_grams": float("nan"), "battery_percent": True},
                                 {"water_grams", "battery_percent"}) == []


def test_ids_are_issued_once_kept_across_restarts_and_never_reach_petkit_ids(tmp_path):
    path = tmp_path / "ids.json"
    ids = history.IdStore(path)
    first, second = ids.id_for("A"), ids.id_for("B")
    assert first == history.ID_BASE and second == first + 1 and ids.id_for("A") == first
    assert ids.known("C") is None
    assert history.IdStore(path).id_for("B") == second
    assert history.IdStore(path).id_for("C") == second + 1


def test_a_damaged_or_foreign_id_file_is_ignored_not_trusted(tmp_path):
    path = tmp_path / "ids.json"
    path.write_text("{not json")
    assert history.IdStore(path).id_for("A") == history.ID_BASE
    path.write_text(json.dumps({"A": 5, "B": True, "C": history.ID_BASE + 7}))
    ids = history.IdStore(path)
    assert ids.known("A") is None and ids.known("B") is None and ids.known("C") == history.ID_BASE + 7


async def test_a_report_files_water_and_battery_under_the_petlibro_identity(tmp_path):
    store = EventStore(tmp_path / "h.db")
    runtime = PetlibroRuntime(str(tmp_path), 18830, True, "UTC", store=store)
    try:
        await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1800,
                                                      waterStopSwitch=0, electricQuantity=90))
        got = await rows(store)
        assert {(r.reading_type, r.value, r.unit, r.provenance) for r in got} == {
            ("water.level", 1800.0, "g", "reported"), ("device.battery", 90.0, "%", "reported")}
        assert {(r.manufacturer, r.native_id, r.device_id, r.device_type) for r in got} == {
            ("petlibro", SERIAL, history.ID_BASE, MODEL)}
        assert runtime.devices()[0]["history_id"] == history.ID_BASE
        # The same value again, and a report that carries only the light, add nothing.
        await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1800))
        await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", lightSwitch=1))
        assert len(await rows(store)) == 2
        await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1700))
        assert [r.value for r in await rows(store) if r.reading_type == "water.level"] == [1800.0, 1700.0]
    finally:
        await store.close()


async def test_the_readings_api_finds_a_petlibro_device_by_its_local_id(tmp_path):
    store = EventStore(tmp_path / "h.db")
    runtime = PetlibroRuntime(str(tmp_path), 18830, True, "UTC", store=store)
    try:
        await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1800))
        found = await store.query_history("readings", device_id=history.ID_BASE)
        assert [(r["reading_type"], r["manufacturer"]) for r in found] == [("water.level", "petlibro")]
        assert await store.query_history("readings", device_id=1) == []
    finally:
        await store.close()


async def test_a_failing_store_never_fails_the_device_message(tmp_path):
    class Broken:
        async def record_readings(self, *a, **k):
            raise RuntimeError("disk full")
    runtime = PetlibroRuntime(str(tmp_path), 18830, True, "UTC", store=Broken())
    out = await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1))
    assert out == [] and runtime.service.devices[SERIAL].readings["water_grams"] == 1.0


async def test_no_store_means_nothing_is_recorded(tmp_path):
    runtime = PetlibroRuntime(str(tmp_path), 18830, True, "UTC")
    await runtime.service.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=5))
    assert runtime.history_ids.known(SERIAL) is None
