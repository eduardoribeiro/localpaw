"""The Bluetooth proxy in the panel: the wizard path and the accessory's Connection card."""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
ROOT = Path(__file__).resolve().parents[1]


def _wizard() -> str:
    return (JS / "wizard.js").read_text()


def test_the_proxy_method_has_find_secret_test_and_done_steps_and_is_gated_by_the_proxy():
    js = _wizard()
    assert "steps: [proxyFindStep, proxySecretStep, proxyTestStep, proxyDoneStep]" in js
    # switched off, with the reason, until a proxy is configured and reachable
    assert "if (!PROXY.configured)" in js and "if (!PROXY.connected)" in js
    assert "refreshProxy()" in js and "refreshPetlibro()" in js
    assert "disabled: 'Coming'" not in js


def test_nothing_is_saved_until_the_test_passed_and_a_known_accessory_is_switched_not_duplicated():
    js = _wizard()
    # the Add button only exists once the test answered
    assert "if (p === 'ok')" in js and "action: 'wiz-proxy-finish'" in js
    assert "'ble/proxy/probe'" in js
    # an accessory LocalPaw already knows is switched, using its stored secret (which never reaches the panel)
    assert "{ petkit_id: d.known_id }" in js
    assert "'/transport'" in js and re.search(r"/transport'[^)]*transport: 'direct'", js, re.S)
    # a result belongs to the address, model and secret it was run with
    assert "['secret', 'mac', 'ble_type'].includes(el.dataset.field)) W.d.test = null" in js


def test_the_accessory_page_has_a_connection_card_to_switch_transport():
    dev = (JS / "devices.js").read_text()
    assert "function connectionBlock(a)" in dev and "onAction('ble-set-transport'" in dev
    assert "direct ? 'Reached through' : 'Relayed by'" in dev
    assert "Use the Bluetooth proxy" in dev


def test_the_new_dependency_is_declared_everywhere_it_must_be():
    assert "aioesphomeapi" in (ROOT / "requirements.txt").read_text()
    assert "aioesphomeapi" in (ROOT / "pyproject.toml").read_text()
    # uv.lock is git-ignored (a local convenience), so it is deliberately not checked here


def test_the_library_is_only_imported_when_a_proxy_is_configured():
    # a missing or broken aioesphomeapi must cost this feature and nothing else
    for path in (ROOT / "localpaw").rglob("*.py"):
        top = [line for line in path.read_text().splitlines() if re.match(r"(from|import) aioesphomeapi", line)]
        assert not top, f"{path.name} imports aioesphomeapi at module level"
