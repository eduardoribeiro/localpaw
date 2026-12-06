"""The Pets page: profiles first, links to other services, recognition only where it exists."""
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
HTML = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "templates" / "index.html"


def _pets() -> str:
    return (JS / "pets.js").read_text()


def test_the_page_is_a_card_grid_with_a_profile_drawer():
    html, js = HTML.read_text(), _pets()
    assert 'id="petDrawer"' in html and 'id="petDrBody"' in html and 'id="petScrim"' in html
    for action in ("pet-new", "pet-open", "pet-save", "pet-delete", "pet-close",
                   "pet-photo-choose", "pet-photo-remove", "pet-link-petkit", "pet-unlink-petkit",
                   "pet-link-add", "pet-unlink-service"):
        assert f"onAction('{action}'" in js, action


def test_pets_do_not_need_a_camera_device():
    js = _pets()
    # the old page showed no pets at all unless a device did recognition; now they always show
    assert "pets.map(petTile)" in js
    assert "${recognising ? petsSection" not in js
    # recognition is one more thing a pet can have, and only appears with a device that does it
    assert "CACHE.aiDevices.length ? mugshotsSection(p)" in js
    assert "Everything else on this page works without one." in js


def test_a_draft_survives_the_reloads_a_photo_or_link_causes():
    js = _pets()
    assert "let DRAFT = {};" in js and "DRAFT[el.dataset.field] = el.value" in js
    assert "const draftOr = (p, k) => (DRAFT[k] !== undefined" in js
    # and the drawer is never redrawn under the cursor
    assert "never redraw under the cursor" in js


def test_the_profile_photo_is_shrunk_in_the_browser_and_posted_as_raw_bytes():
    js = _pets()
    assert "640 / Math.max(bmp.width, bmp.height)" in js and "'image/jpeg', 0.88" in js
    assert "api('pets/' + SELECTED + '/avatar', { method: 'POST', body: blob })" in js


def test_recognition_keeps_its_features():
    js = _pets()
    for kept in ("data-action=\"crop-open\"", "data-action=\"delete-face\"", "bind-pet-ref",
                 "pets-cloud-import", "deviceAiCard", "unboundCard"):
        assert kept in js, kept
