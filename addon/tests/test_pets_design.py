"""The Pets page and the pet drawer follow the concept (LPW-182, design review LPW-176).

A card per pet with the photo beside the name, the quick facts under it and the last device it used; a page header
like the Devices page's; a drawer with Profile, Links, Recognition photos and Unrecognised tabs.
"""
import json
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from localpaw.ai.pets import PetRegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

STATIC = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static"
HTML = (Path(__file__).resolve().parents[1] / "localpaw" / "web" / "templates" / "index.html").read_text()
PETS = (STATIC / "js" / "pets.js").read_text()
CSS = (STATIC / "styles.css").read_text()


def _fn(name: str) -> str:
    start = PETS.index(f"function {name}(")
    return PETS[start:PETS.index("\n}\n", start)]


def test_the_page_header_is_the_concepts_with_here_in_italic_blue():
    assert '<p class="eyebrow">Pets</p>' in PETS
    assert 'Who lives <span class="serif-i">here</span>' in PETS
    assert "Profiles help LocalPaw match visits and meals to the right pet." in PETS
    assert "Add pet\n" in PETS or "Add pet</button>" in PETS  # the header button, as in the concept
    # the placeholder card stays (owner's decision), after the pets
    assert PETS.index("pets.map(petTile)") < PETS.index("Add a pet</b>")


def test_a_card_has_the_photo_beside_the_name_facts_and_the_last_device_used():
    tile = _fn("petTile")
    assert tile.index("pc-top") < tile.index("dfacts") < tile.index("pc-dev")
    assert "avatarHtml(p)" in tile and "Last weight" in tile and "Age" in tile
    assert "Last used" in tile and "lv.device_name" in tile and "No visits recorded yet" in tile
    # the photo, or the first letter as the concept shows
    assert "initialOf" in _fn("avatarHtml") and "avatar_url" in _fn("avatarHtml")
    assert "flex-direction: column" in CSS[CSS.index(".pcard {"):CSS.index(".pcard:hover")]


def test_the_drawer_has_the_concepts_four_tabs_and_every_card_is_a_collapsible_block():
    body = _fn("petBody")
    for label in ("'Profile'", "'Links'", "'Recognition photos'", "'Unrecognised'"):
        assert label in body
    assert body.index("'Profile'") < body.index("'Links'") < body.index("'Recognition photos'") < body.index("'Unrecognised'")
    for tab in ("profileTab", "linksTab", "photosTab", "unrecTab"):
        assert "block(" in _fn(tab) or tab == "unrecTab"
    assert "class=\"card" not in "".join(_fn(t) for t in ("profileTab", "linksTab", "photosTab"))
    # a pet opens on Profile every time
    assert PETS.count("TAB = 'profile';") >= 2
    shell = HTML[HTML.index('id="petDrawer"'):HTML.index("</aside>", HTML.index('id="petDrawer"'))]
    assert 'class="drawer-h"' in shell and "dr-close" in shell and "petDrIcon" in shell


def test_recognition_photos_is_disabled_with_the_reason_when_no_device_can_recognise_a_pet():
    body = _fn("petBody")
    assert "aria-disabled=\"true\"" in body and "need a camera device that recognises pets" in body
    assert "title=" in body[body.index("aria-disabled"):]
    # and never reachable by state either
    assert "if (TAB === 'photos' && !hasCam) TAB = 'profile'" in body
    assert ".dtabs button.dis" in CSS


def test_the_profile_tab_ends_with_delete_on_the_left_and_save_on_the_right():
    tab = _fn("profileTab")
    assert tab.index("Delete pet") < tab.index("Save changes")
    assert 'data-action="pet-delete"' in tab and 'data-action="pet-save"' in tab and "act danger" in tab
    assert "Weight history" in tab and "Planned" in tab and "not real readings" in tab
    assert 'data-change="pet-neutered"' in tab and 'class="sw"' in tab
    assert "justify-content" not in CSS[CSS.index(".pet-actions {"):CSS.index("}", CSS.index(".pet-actions {"))]


def test_links_stays_enabled_with_what_works_and_marks_the_rest_as_coming():
    tab = _fn("linksTab")
    assert "PetKit identity" in tab and "Other services" in tab
    assert 'data-action="pet-unlink-petkit"' in tab and 'data-action="pet-link-add"' in tab
    assert 'data-action="pet-unlink-service"' in tab and "Coming soon" in tab


def test_unrecognised_attaches_an_unmatched_identity_to_a_pet_and_counts_on_the_tab():
    tab = _fn("unrecTab")
    assert "bind-pet-ref" in tab and "Attach" in tab and "Nothing to attach" in tab
    assert "CACHE.unbound.length" in _fn("petBody") and "class=\"count\"" in _fn("petBody")
    assert "unboundCard" not in PETS, "the page no longer carries a second copy of the same list"


async def test_the_pets_list_names_the_device_of_the_last_visit(event_store, pet_registry: PetRegistry):
    pet = await pet_registry.create("Mochi")
    other = await pet_registry.create("Luna")
    reg = DeviceRegistry()
    reg.get_or_create(petkit_id=5, device_type="t5", serial_number="SN5").name = "Hallway litter box"
    await event_store.upsert_event({"device_id": 5, "event_type": "pet_out", "event_kind": "toilet_visit",
                                    "pet_id": pet["id"], "ts": 200.0, "content_json": "{}"})
    cfg = {"api_url": "http://x/6/", "capture": False, "capture_dir": "/nope"}
    app = create_panel_app(reg, None, EventHub(), cfg, event_store)
    app["pet_registry"] = pet_registry
    app["event_store"] = event_store
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        r = await client.get("/api/pets")
        pets = {p["name"]: p for p in (await r.json())["pets"]}
    finally:
        await client.close()
    assert pets["Mochi"]["last_visit"] == {"ts": 200.0, "device_id": 5, "device_name": "Hallway litter box"}
    assert pets["Luna"]["last_visit"] is None
    assert other["id"] != pet["id"]
    json.dumps(pets)  # everything in the answer is plain JSON
