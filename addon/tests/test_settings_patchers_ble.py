"""Settings -> Patchers and Bluetooth set-up (LPW-189): they use the shared pieces and keep their safeguards."""

from __future__ import annotations

from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
TEMPLATE = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "templates" / "index.html"


def js(name: str) -> str:
    return (JS / name).read_text()


def test_a_patch_is_confirmed_in_the_panels_dialog_and_never_the_browsers():
    p = js("patchers.js")
    assert "window.confirm" not in p and "confirm(" not in p.replace("confirmDialog(", "")
    # Both directions ask, and both are red: one rewrites firmware, the other reboots the device.
    assert p.count("confirmDialog(") == 2 and p.count("danger: true") == 2


def test_the_patchers_page_leads_with_the_risk_banner_and_keeps_every_control():
    p = js("patchers.js")
    assert "settingsBanner('err'" in p and "<b>Risk.</b>" in p
    for kept in ("ssh-pubkey", "needs_pubkey", "needs_bytes", "pt.greyed", "pt.unavailable", "remove-patch", "plog_"):
        assert kept in p
    assert "esc(pt.name)" in p and ".map(esc)" in p, "device text is escaped"


def test_bluetooth_setup_opens_the_existing_wizard_on_its_bluetooth_method():
    w = js("wizard.js")
    assert "onAction('open-add-ble'" in w
    assert "m.id === 'ble-wifi'" in w
    # A browser that cannot do Web Bluetooth lands on the choice, where the reason is shown.
    assert "method.unavailable && method.unavailable()" in w
    html = TEMPLATE.read_text()
    assert 'data-action="open-add-ble"' in html
    # The inline form and its ids stay, so provision.js keeps working; it is a folded block.
    for ident in ("p-ssid", "p-pass", "p-server", "p-tz", "p-btn", "p-status", "p-log", "provWarn", "provForm"):
        assert f'id="{ident}"' in html
    assert "startCollapsed('ble:Provide from this page')" in js("nav.js")
