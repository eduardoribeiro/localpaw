"""Portion calibration (ADR-0017 section 5, LPW-155): grams per portion for a PetKit or a Petlibro feeder."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from localpaw.manufacturers.petlibro.device_settings import DeviceSettings
from localpaw.web.api import calibration


def _req(tmp_path, body=None):
    async def _json():
        return body

    return SimpleNamespace(
        app={"cfg": {"data_dir": str(tmp_path)}, "petlibro": None},
        json=_json,
        can_read_body=True,
        content_type="application/json",
        method="PUT",
    )


@pytest.fixture
def feeder(monkeypatch):
    monkeypatch.setattr(
        calibration, "_petkit_feeders", lambda request: [{"id": 12345, "name": "Kitchen feeder"}]
    )


@pytest.mark.asyncio
async def test_a_petkit_feeder_is_uncalibrated_with_the_manufacturers_estimate(tmp_path, feeder):
    resp = await calibration.api_calibration_get(_req(tmp_path))
    (f,) = json.loads(resp.body)["feeders"]
    assert f["brand"] == "petkit" and f["id"] == "12345" and f["grams_per_portion"] is None
    assert (
        f["estimate"] == 10.0
    )  # PETKIT's own "about 10 g", offered as an estimate and never as a measurement


@pytest.mark.asyncio
async def test_a_measurement_is_stored_returned_and_can_be_cleared(tmp_path, feeder):
    body = {"brand": "petkit", "id": "12345", "grams_per_portion": 9.37}
    assert (await calibration.api_calibration_put(_req(tmp_path, body))).status == 200
    (f,) = json.loads((await calibration.api_calibration_get(_req(tmp_path))).body)["feeders"]
    assert f["grams_per_portion"] == 9.37
    assert json.loads((tmp_path / "portion_calibration.json").read_text()) == {"12345": 9.37}
    await calibration.api_calibration_put(_req(tmp_path, {**body, "grams_per_portion": None}))
    (f,) = json.loads((await calibration.api_calibration_get(_req(tmp_path))).body)["feeders"]
    assert f["grams_per_portion"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [0, -3, 0.1, 9999, "ten", True, [1]])
async def test_a_value_that_is_not_a_plausible_weight_is_refused_and_nothing_is_written(
    tmp_path, feeder, value
):
    resp = await calibration.api_calibration_put(
        _req(tmp_path, {"brand": "petkit", "id": "12345", "grams_per_portion": value})
    )
    assert resp.status == 400 and not (tmp_path / "portion_calibration.json").exists()


@pytest.mark.asyncio
async def test_only_a_feeder_that_exists_and_a_known_brand_can_be_calibrated(tmp_path, feeder):
    for body in (
        {"brand": "petkit", "id": "999", "grams_per_portion": 9},
        {"brand": "tuya", "id": "1", "grams_per_portion": 9},
        {"brand": "petlibro", "id": "PLAF1", "grams_per_portion": 9},
    ):
        assert (await calibration.api_calibration_put(_req(tmp_path, body))).status in (400, 409)
    assert not (tmp_path / "portion_calibration.json").exists()


@pytest.mark.asyncio
async def test_a_petlibro_feeder_is_saved_in_its_own_settings_so_its_cards_already_show_grams(
    tmp_path, feeder
):
    store = DeviceSettings(tmp_path / "pl.json")
    runtime = SimpleNamespace(
        enabled=True,
        device_settings=store,
        policy=SimpleNamespace(is_enrolled=lambda s: s == "PLAF1"),
    )
    req = _req(tmp_path, {"brand": "petlibro", "id": "plaf1", "grams_per_portion": 12.5})
    req.app["petlibro"] = runtime
    resp = await calibration.api_calibration_put(req)
    assert resp.status == 200 and store.get("PLAF1")["grams_per_portion"] == 12.5


def test_a_damaged_file_is_ignored(tmp_path):
    p = tmp_path / "portion_calibration.json"
    p.write_text("{nope")
    assert calibration.load_petkit(str(p)) == {}
    p.write_text(json.dumps({"1": 9, "2": "x", "3": 0, "4": True}))
    assert calibration.load_petkit(str(p)) == {"1": 9.0}
