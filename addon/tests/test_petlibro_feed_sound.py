"""Custom feed sounds (LPW-218; the upload and push flow follows Petlibro Local's, `reported`)."""
import json
import os

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from localpaw.http.handlers.petlibro_audio import handle_petlibro_audio
from localpaw.manufacturers.petlibro import audio, families, feeder, protocol
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime

RFID = "AF06ABC1234BD0001"
READINGS = {"volume": 40, "indicator_on": True, "buttons_locked": False}


def test_names_are_lowercase_words_and_nothing_else():
    for good in ("bell", "come_to_eat", "a-1", "x" * 40):
        assert audio.valid_name(good)
    for bad in ("", "Bell", "a b", "../x", "a/b", "x" * 41, ".hidden", None, 3):
        assert not audio.valid_name(bad)
    with pytest.raises(audio.AudioError):
        audio.file_path("/data", "../../devices")


def test_the_address_a_feeder_fetches_is_plain_http_on_the_device_api():
    assert audio.base_of("http://192.168.0.10/6/") == "http://192.168.0.10"
    assert audio.base_of("http://192.168.0.10:8080/6/") == "http://192.168.0.10:8080"
    assert audio.base_of("") == "" and audio.base_of("not a url") == ""
    url = audio.url_for("http://192.168.0.10", "bell")
    assert url == "http://192.168.0.10/petlibro-audio/bell.aac"
    assert audio.name_of(url) == "bell"
    assert audio.name_of("https://example.com/other.aac") == "" and audio.name_of("") == ""
    with pytest.raises(audio.AudioError):
        audio.url_for("", "bell")


def test_a_one_rfid_gets_two_fields_and_a_granary_its_bundle():
    url = "http://h/petlibro-audio/bell.aac"
    one = json.loads(feeder.set_feed_sound(url, "m", {"_model": "PLAF301"}))
    assert (one["audioUrl"], one["enableAudio"]) == (url, True) and "volume" not in one
    granary = json.loads(feeder.set_feed_sound(url, "m", {**READINGS, "_model": "PLAF103"}))
    assert (granary["audioUrl"], granary["enableAudio"], granary["volume"]) == (url, True, 40)
    assert granary["lightSwitch"] is True and granary["disableHardwareButton"] is False
    off = json.loads(feeder.set_feed_sound("", "m", {"_model": "PLAF301"}))
    assert (off["audioUrl"], off["enableAudio"]) == ("", False)


def test_only_a_plain_http_address_is_ever_sent():
    for bad in ("https://h/x.aac", "ftp://h/x", "x" * 300, 5, ["a"]):
        with pytest.raises(protocol.Refused):
            feeder.set_feed_sound(bad, "m", {"_model": "PLAF301"})


def test_only_the_feeders_that_play_it_have_it():
    assert "feed_sound" in feeder.CONTROLS_OF["PLAF301"] and "feed_sound" in feeder.CONTROLS_OF["PLAF103"]
    unsupported = families.family_of("PLAF108").unsupported["PLAF108"]
    assert "feed_sound" in unsupported
    sent = families.FEEDER.controls["feed_sound"].remember("feed_sound", "http://h/petlibro-audio/a.aac")
    assert sent == {"audio_url": "http://h/petlibro-audio/a.aac", "enable_audio": True}
    assert families.FEEDER.controls["feed_sound"].remember("feed_sound", "") == {"audio_url": "", "enable_audio": False}


async def test_an_upload_is_refused_before_ffmpeg_sees_it(tmp_path):
    for data in (b"", b"#EXTM3U\nhttp://x/y", b"ffconcat version 1.0", b"x" * (audio.MAX_BYTES + 1)):
        with pytest.raises(audio.AudioError):
            await audio.save(str(tmp_path), "bell", data)
    with pytest.raises(audio.AudioError):
        await audio.save(str(tmp_path), "../bell", b"data")
    assert audio.listing(str(tmp_path)) == []


async def test_an_upload_is_converted_stored_listed_and_removed(tmp_path, monkeypatch):
    calls = []

    async def fake_ffmpeg(args, *, timeout, what, stdin_data=None):
        calls.append(args)
        with open(args[-1], "wb") as out:
            out.write(b"ADTS")
        return 0, b"", b""

    monkeypatch.setattr(audio, "have_ffmpeg", lambda: True)
    monkeypatch.setattr(audio, "run_ffmpeg", fake_ffmpeg)
    got = await audio.save(str(tmp_path), "bell", b"RIFF....")
    assert got == {"name": "bell", "bytes": 4}
    args = calls[0]
    assert args[args.index("-protocol_whitelist") + 1] == "file", "the upload cannot make ffmpeg follow a URL"
    assert args[args.index("-ar") + 1] == "44100" and args[args.index("-ac") + 1] == "2"
    assert audio.listing(str(tmp_path)) == [{"name": "bell", "bytes": 4}]
    assert os.listdir(audio.directory(str(tmp_path))) == ["bell.aac"], "no temp files left behind"
    assert audio.delete(str(tmp_path), "bell") is True and audio.delete(str(tmp_path), "bell") is False


async def test_a_file_ffmpeg_cannot_read_is_refused_and_leaves_nothing(tmp_path, monkeypatch):
    async def failing(args, *, timeout, what, stdin_data=None):
        return 1, b"", b"invalid data"

    monkeypatch.setattr(audio, "have_ffmpeg", lambda: True)
    monkeypatch.setattr(audio, "run_ffmpeg", failing)
    with pytest.raises(audio.AudioError):
        await audio.save(str(tmp_path), "bell", b"not audio")
    assert audio.listing(str(tmp_path)) == []


async def test_the_device_api_serves_only_a_stored_sound(tmp_path):
    os.makedirs(audio.directory(str(tmp_path)))
    with open(os.path.join(audio.directory(str(tmp_path)), "bell.aac"), "wb") as out:
        out.write(b"ADTS")
    with open(os.path.join(str(tmp_path), "devices.json"), "w") as out:
        out.write("secret")
    app = web.Application()
    app["config"] = {"data_dir": str(tmp_path)}
    app.router.add_route("GET", "/petlibro-audio/{filename}", handle_petlibro_audio)
    async with TestClient(TestServer(app)) as client:
        ok = await client.get("/petlibro-audio/bell.aac")
        assert ok.status == 200 and await ok.read() == b"ADTS" and ok.content_type == "audio/aac"
        assert (await client.get("/petlibro-audio/missing.aac")).status == 404
        assert (await client.get("/petlibro-audio/bell.mp3")).status == 400
        assert (await client.get("/petlibro-audio/..%2Fdevices.json")).status in (400, 404)
        assert (await client.get("/petlibro-audio/devices.json")).status == 400


async def test_pushing_a_sound_is_rejected_when_there_is_none_or_no_address(tmp_path):
    runtime = PetlibroRuntime(str(tmp_path), 18830, True)
    assert (await runtime.push_sound(RFID, "bell"))["state"] == "rejected"  # nothing stored
    os.makedirs(audio.directory(str(tmp_path)))
    with open(os.path.join(audio.directory(str(tmp_path)), "bell.aac"), "wb") as out:
        out.write(b"ADTS")
    got = await runtime.push_sound(RFID, "bell")
    assert got["state"] == "rejected" and "api_url" in got["detail"], "no address to serve from"
    assert (await runtime.push_sound(RFID, "../x"))["state"] == "rejected"
    assert runtime.sounds() == {"sounds": [{"name": "bell", "bytes": 4}], "serving": False}
    runtime.audio_base = "http://192.168.0.10"
    assert runtime.sounds()["serving"] is True
