"""Display preferences (ADR-0017, LPW-155): the store, the API, the converter and the panel's copy of it."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from localpaw.utils import units
from localpaw.web.api.preferences import DEFAULTS, api_preferences, load_preferences

JS = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"


def _req(tmp_path, method="GET", body=None):
    async def _json():
        return body

    return SimpleNamespace(
        app={"cfg": {"data_dir": str(tmp_path)}}, method=method, json=_json,
        can_read_body=True, content_type="application/json",
    )


async def _call(tmp_path, method="GET", body=None):
    resp = await api_preferences(_req(tmp_path, method, body))
    return resp.status, json.loads(resp.body)


@pytest.mark.asyncio
async def test_everything_is_automatic_until_somebody_chooses(tmp_path):
    status, out = await _call(tmp_path)
    assert status == 200 and out["preferences"] == DEFAULTS == {"units": "auto", "time_format": "auto", "language": "auto"}


@pytest.mark.asyncio
async def test_a_choice_is_stored_and_a_partial_update_keeps_the_rest(tmp_path):
    assert (await _call(tmp_path, "PUT", {"units": "imperial"}))[0] == 200
    assert (await _call(tmp_path, "PUT", {"time_format": "24"}))[0] == 200
    _, out = await _call(tmp_path)
    assert out["preferences"] == {"units": "imperial", "time_format": "24", "language": "auto"}
    assert json.loads((tmp_path / "preferences.json").read_text())["units"] == "imperial"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{"units": "stone"}, {"time_format": "13"}, {"language": "xx"}, {"colour": "blue"}])
async def test_a_value_outside_the_allowed_set_is_refused_and_nothing_is_written(tmp_path, body):
    status, out = await _call(tmp_path, "PUT", body)
    assert status == 400 and "error" in out
    assert not (tmp_path / "preferences.json").exists()


def test_a_damaged_or_out_of_date_file_falls_back_to_the_defaults(tmp_path):
    path = tmp_path / "preferences.json"
    path.write_text("{not json")
    assert load_preferences(str(path)) == DEFAULTS
    path.write_text(json.dumps({"units": "stone", "time_format": "12"}))
    assert load_preferences(str(path)) == {**DEFAULTS, "time_format": "12"}


def test_metric_changes_nothing_and_imperial_converts_each_unit():
    assert units.convert(250, "ml", "metric") == (250, "ml")
    v, u = units.convert(28.349523125, "g", "imperial")
    assert (round(v, 6), u) == (1.0, "oz")
    assert units.convert(1, "kg", "imperial")[1] == "lb" and round(units.convert(1, "kg", "imperial")[0], 3) == 2.205
    assert units.convert(29.5735295625, "ml", "imperial") == (pytest.approx(1.0), "fl oz")
    assert units.convert(100, "°C", "imperial") == (212.0, "°F")
    assert units.convert(7, "portion", "imperial") == (7, "portion"), "an unknown unit is left alone"


def test_the_panels_factors_are_the_same_numbers_as_the_servers():
    src = (JS / "prefs.js").read_text()
    for name in ("G_PER_OZ", "G_PER_LB", "ML_PER_FLOZ"):
        js_val = float(re.search(rf"export const {name} = ([0-9.]+);", src).group(1))
        assert js_val == getattr(units, name), name


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_panel_converts_and_formats_the_way_the_preference_says(tmp_path):
    harness = tmp_path / "h.mjs"
    harness.write_text(f"""
import {{ setPrefs, convertUnit, fmtQuantity, fmtClock, twelveHour }} from '{(JS / "prefs.js").as_uri()}';
const out = {{}};
setPrefs({{ units: 'metric' }});
out.metric = fmtQuantity(4.2, 'kg');
setPrefs({{ units: 'imperial' }});
out.imperial = fmtQuantity(4.2, 'kg');
out.water = fmtQuantity(250, 'ml', 0);
out.temp = fmtQuantity(21, '°C', 0);
out.keep = convertUnit(5, 'portion');
const ts = Date.UTC(2026, 11, 21, 18, 5, 9) / 1000;
setPrefs({{ time_format: '12' }}); out.t12 = twelveHour();
out.c12 = fmtClock(ts, {{ seconds: true }});
setPrefs({{ time_format: '24' }}); out.t24 = twelveHour();
out.c24 = fmtClock(ts, {{ seconds: true }});
console.log(JSON.stringify(out));
""")
    result = subprocess.run(["node", str(harness)], capture_output=True, text=True, timeout=30,
                            env={"TZ": "UTC", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["metric"] == "4.2 kg" and out["imperial"] == "9.3 lb"
    assert out["water"] == "8 fl oz" and out["temp"] == "70 °F"
    assert out["keep"] == {"value": 5, "unit": "portion"}
    assert out["t12"] is True and out["t24"] is False
    assert re.search(r"6:05:09\s?PM", out["c12"]) and out["c24"] == "18:05:09"
