"""The Settings page's Storage health block (LPW-189): `GET /api/storage`."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from localpaw.web.api.settings import api_storage


def _request(cfg):
    return SimpleNamespace(app={"cfg": cfg})


async def _call(cfg):
    resp = await api_storage(_request(cfg))
    return json.loads(resp.body)


@pytest.mark.asyncio
async def test_it_counts_media_and_database_and_finds_the_oldest_file(tmp_path):
    media = tmp_path / "media"
    (media / "sub").mkdir(parents=True)
    (media / "a.bin").write_bytes(b"x" * 100)
    (media / "sub" / "b.bin").write_bytes(b"y" * 50)
    (tmp_path / "petkit.db").write_bytes(b"z" * 10)
    out = await _call({"media_root": str(media), "data_dir": str(tmp_path)})
    assert out["media_bytes"] == 150
    assert out["db_bytes"] == 10
    assert out["oldest_media"] is not None
    assert out["total"] > 0 and out["free"] >= 0


@pytest.mark.asyncio
async def test_a_fresh_install_reports_zero_instead_of_failing(tmp_path):
    out = await _call({"media_root": str(tmp_path / "nope"), "data_dir": str(tmp_path / "also-nope")})
    assert out["media_bytes"] == 0
    assert out["db_bytes"] == 0
    assert out["oldest_media"] is None


def test_the_settings_page_has_the_design_header_and_menu_icons():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "localpaw/web/templates/index.html").read_text()
    assert 'class="eyebrow">Settings<' in html
    for icon in ("wifi", "database", "terminal", "shield", "chip", "bluetooth"):
        assert f'data-oicon="{icon}"' in html
