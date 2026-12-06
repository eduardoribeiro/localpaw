"""The pet profile: validation, the profile photo, and the API that carries them."""
import datetime
import json
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.ai.pets import (
    MAX_AVATAR_BYTES, PetRegistry, ProfileError, clean_links, clean_profile, image_kind,
)
from localpaw.devices.ble.registry import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

JPEG = b"\xff\xd8\xff\xe0" + b"A" * 80
PNG = b"\x89PNG\r\n\x1a\n" + b"B" * 80
WEBP = b"RIFF\x10\x00\x00\x00WEBP" + b"C" * 40
TODAY = datetime.date(2026, 12, 6)


# --- validation -------------------------------------------------------------------------------------

def test_a_partial_profile_returns_only_what_it_names():
    assert clean_profile({"species": "Cat"}, TODAY) == {"species": "cat"}
    assert clean_profile({}, TODAY) == {}


def test_an_empty_string_clears_a_field():
    assert clean_profile({"breed": "", "notes": "  ", "birthday": "", "sex": ""}, TODAY) == {
        "breed": None, "notes": None, "birthday": None, "sex": None}


@pytest.mark.parametrize("body", [
    {"species": "dragon"}, {"sex": "robot"}, {"breed": "x" * 81}, {"notes": "x" * 2001},
    {"birthday": "not a date"}, {"birthday": "2030-01-01"}, {"birthday": "1950-01-01"},
    {"weight": "heavy"}, {"weight": 0}, {"weight": 250},
])
def test_bad_values_are_refused_with_a_message(body):
    with pytest.raises(ProfileError) as e:
        clean_profile(body, TODAY)
    assert str(e.value)


def test_good_values_are_normalised():
    got = clean_profile({"sex": "Female", "birthday": "2021-04-30", "neutered": "true",
                         "weight": "4.256", "breed": " Siamese "}, TODAY)
    assert got == {"sex": "female", "birthday": "2021-04-30", "neutered": 1, "weight": 4.26,
                   "breed": "Siamese"}


def test_links_are_validated_deduplicated_and_never_petkit():
    got = clean_links([{"manufacturer": "Petlibro", "ref": "abc"},
                       {"manufacturer": "petlibro", "ref": "abc", "label": "dup"},
                       {"manufacturer": "tuya", "ref": "x1", "label": "Feeder group"}])
    assert got == [{"manufacturer": "petlibro", "ref": "abc", "label": ""},
                   {"manufacturer": "tuya", "ref": "x1", "label": "Feeder group"}]
    for bad in ([{"manufacturer": "PetKit", "ref": "1"}], [{"manufacturer": "has space", "ref": "1"}],
                [{"manufacturer": "tuya", "ref": ""}], "nope", [{"manufacturer": "tuya"}] * 21):
        with pytest.raises(ProfileError):
            clean_links(bad)


def test_image_kind_goes_by_the_bytes():
    assert (image_kind(JPEG), image_kind(PNG), image_kind(WEBP)) == ("jpg", "png", "webp")
    assert image_kind(b"GIF89a....") is None and image_kind(b"") is None


# --- the registry ----------------------------------------------------------------------------------

async def test_profile_fields_roundtrip_through_the_store(pet_registry: PetRegistry):
    pet = await pet_registry.create("Mimi", **clean_profile(
        {"species": "cat", "breed": "Siamese", "birthday": "2021-04-30",
         "links": [{"manufacturer": "petlibro", "ref": "p1"}]}, TODAY))
    got = await pet_registry.get(pet["id"])
    assert (got["species"], got["breed"], got["birthday"]) == ("cat", "Siamese", "2021-04-30")
    assert json.loads(got["links_json"]) == [{"manufacturer": "petlibro", "ref": "p1", "label": ""}]


async def test_the_avatar_is_stored_beside_faces_never_in_it(pet_registry: PetRegistry, tmp_path: Path):
    pet = await pet_registry.create("Mimi")
    updated = await pet_registry.set_avatar(pet["id"], PNG)
    path = Path(pet_registry.avatar_file(updated))
    assert path.parent == tmp_path / "avatars" and path.suffix == ".png"
    assert not any((tmp_path / "faces").iterdir()), "a profile photo must never reach the folder devices read"


async def test_replacing_the_avatar_leaves_one_file_and_clearing_removes_it(
        pet_registry: PetRegistry, tmp_path: Path):
    pet = await pet_registry.create("Mimi")
    await pet_registry.set_avatar(pet["id"], PNG)
    await pet_registry.set_avatar(pet["id"], JPEG)
    assert [p.name for p in (tmp_path / "avatars").iterdir()] == [f"pet_{pet['id']}.jpg"]
    await pet_registry.clear_avatar(pet["id"])
    assert not list((tmp_path / "avatars").iterdir())
    assert (await pet_registry.get(pet["id"]))["avatar_path"] is None


async def test_the_avatar_refuses_non_images_and_oversize_and_unknown_pets(pet_registry: PetRegistry):
    pet = await pet_registry.create("Mimi")
    assert await pet_registry.set_avatar(pet["id"], b"GIF89a....") is None
    assert await pet_registry.set_avatar(99999, JPEG) is None
    with pytest.raises(ProfileError):
        await pet_registry.set_avatar(pet["id"], JPEG + b"0" * MAX_AVATAR_BYTES)


async def test_a_tampered_avatar_path_is_not_followed(pet_registry: PetRegistry, event_store, tmp_path):
    pet = await pet_registry.create("Mimi")
    (tmp_path / "secret.txt").write_text("nope")
    await event_store.upsert_pet({"avatar_path": "../secret.txt"}, pet_id=pet["id"])
    assert pet_registry.avatar_file(await pet_registry.get(pet["id"])) is None


async def test_deleting_a_pet_removes_its_avatar(pet_registry: PetRegistry, tmp_path: Path):
    pet = await pet_registry.create("Mimi")
    await pet_registry.set_avatar(pet["id"], JPEG)
    await pet_registry.delete(pet["id"])
    assert not list((tmp_path / "avatars").iterdir())


# --- the API ------------------------------------------------------------------------------------------

@pytest.fixture
async def client(event_store, pet_registry):
    app = create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(),
                           {"api_url": "http://x/6/", "mqtt_tls": True, "mqtt_tls_port": 443,
                            "capture": False, "capture_dir": "/nope"},
                           None, event_store=event_store, pet_registry=pet_registry)
    c = TestClient(TestServer(app))
    await c.start_server()
    yield c
    await c.close()


async def test_creating_a_pet_with_a_profile(client):
    r = await client.post("/api/pets", json={"name": "Mimi", "species": "cat", "breed": "Siamese",
                                              "birthday": "2021-04-30", "weight": 4.2,
                                              "links": [{"manufacturer": "tuya", "ref": "g1"}]})
    pet = (await r.json())["pet"]
    assert (pet["species"], pet["breed"], pet["weight"]) == ("cat", "Siamese", 4.2)
    assert pet["links"] == [{"manufacturer": "tuya", "ref": "g1", "label": ""}]
    assert pet["avatar_url"] is None and pet["petkit_ids"] == []


async def test_a_bad_profile_is_a_400_with_the_reason_and_creates_nothing(client):
    r = await client.post("/api/pets", json={"name": "Mimi", "species": "dragon"})
    assert r.status == 400 and "species" in (await r.json())["error"]
    assert (await (await client.get("/api/pets")).json())["pets"] == []


async def test_updating_only_the_profile_does_not_touch_petkit_links_or_name(client):
    pet = (await (await client.post("/api/pets", json={"name": "Mimi"})).json())["pet"]
    r = await client.post(f"/api/pets/{pet['id']}", json={"notes": "Shy with strangers."})
    got = (await r.json())["pet"]
    assert got["notes"] == "Shy with strangers." and got["name"] == "Mimi"
    bad = await client.post(f"/api/pets/{pet['id']}", json={"birthday": "2999-01-01"})
    assert bad.status == 400


async def test_avatar_upload_serve_replace_and_delete(client):
    pet = (await (await client.post("/api/pets", json={"name": "Mimi"})).json())["pet"]
    url = f"/api/pets/{pet['id']}/avatar"
    assert (await client.get(url)).status == 404
    up = await client.post(url, data=PNG)
    body = (await up.json())["pet"]
    assert up.status == 200 and body["avatar_url"].startswith(f"api/pets/{pet['id']}/avatar?v=")
    got = await client.get(url)
    assert got.status == 200 and got.headers["Content-Type"] == "image/png"
    assert got.headers["X-Content-Type-Options"] == "nosniff"
    assert (await client.post(url, data=b"not an image")).status == 400
    assert (await client.post(url, data=b"")).status == 400
    assert (await client.delete(url)).status == 200
    assert (await client.get(url)).status == 404


async def test_the_avatar_is_the_card_photo_on_the_timeline(client, pet_registry):
    from localpaw.web.api._common import _pet_fields
    pet = (await (await client.post("/api/pets", json={"name": "Mimi"})).json())["pet"]
    await client.post(f"/api/pets/{pet['id']}/avatar", data=JPEG)
    listed = (await (await client.get("/api/pets")).json())["pets"]
    fields = _pet_fields({p["id"]: p for p in listed}, pet["id"])
    assert fields["pet_photo_url"].startswith(f"api/pets/{pet['id']}/avatar")


def test_neutered_must_be_a_yes_or_no():
    assert clean_profile({"neutered": "yes"}, TODAY) == {"neutered": 1}
    assert clean_profile({"neutered": False}, TODAY) == {"neutered": 0}
    assert clean_profile({"neutered": ""}, TODAY) == {"neutered": None}
    with pytest.raises(ProfileError):
        clean_profile({"neutered": "maybe"}, TODAY)
