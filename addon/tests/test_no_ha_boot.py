"""LocalPaw boots and serves a device with no Home Assistant at all (A08).

`--no-ha` is a supported way to run (HA Container and HA Core have no add-on system, and
a user may simply not have a broker), so the real wiring and the real startup hook run here
with `--no-ha --no-mqtt`: nothing may need an HA publisher to start, register a device or
deliver it a command. It is the automated version of what was checked by hand once.
"""
import json
import socket

from aiohttp.test_utils import TestClient, TestServer

from localpaw.main.cli import _build_parser, build_config
from localpaw.main.lifecycle import cleanup_background, start_background
from localpaw.main.wiring import build_services
from localpaw.manufacturers.petkit.delivery import deliver

HDR = {"X-Device": "id=100&sn=SN100"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_it_starts_registers_a_device_and_delivers_a_command_without_ha(tmp_path):
    args = _build_parser().parse_args([
        "--no-ha", "--no-mqtt",
        "--config", str(tmp_path / "missing.json"),
        "--data-dir", str(tmp_path),
        "--api-url", "http://127.0.0.1:1/6/",
        "--web-port", str(_free_port()),
        "--bucket-port", str(_free_port()),
    ])
    config = build_config(args)
    services = build_services(config, args)
    assert services.ha_publisher is None and services.mqtt_bridge is None

    app = services.app
    app.on_startup.append(lambda a: start_background(services, a))
    app.on_cleanup.append(lambda a: cleanup_background(services, a))

    async with TestClient(TestServer(app)) as client:
        r = await client.post("/6/t5/dev_signup", headers=HDR)
        assert r.status == 200
        device = services.registry.get(100)
        assert device is not None

        # The queue path, not MQTT: a command asked for is the one the heartbeat hands over.
        await deliver(device, "start", {"method": "service", "params": {"start_action": 0}},
                      bridge=None)
        r = await client.get("/6/poll/t5/heartbeat", headers=HDR)
        assert r.status == 200
        (entry,) = (await r.json())["result"]
        assert json.loads(entry["content"])["payload"] == {"start_action": 0}
