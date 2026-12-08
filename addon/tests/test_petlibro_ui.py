"""The panel's Petlibro pieces are present and say what they must (the JS is not run here)."""
import pathlib

JS = pathlib.Path(__file__).resolve().parent.parent / "localpaw" / "web" / "static" / "js"


def js(name):
    return (JS / name).read_text()


def test_the_wizard_has_a_petlibro_method_with_the_redirect_the_serial_and_the_wait():
    w = js("wizard.js")
    assert "id: 'petlibro-local'" in w and "brand: 'petlibro'" in w
    assert "steps: [plRedirectStep, plSerialStep, plConnectStep, plDoneStep]" in w
    assert "--dport 1883 -j DNAT" in w, "the router rule is shown"
    assert "Remove the DNS override" in w, "same-network devices would otherwise bypass the router"
    assert "petlibro/enrol" in w and "petlibro_enabled" in w


def test_the_wizard_says_it_is_experimental_and_reading_only():
    w = js("wizard.js")
    assert "Experimental" in w and "checked on one Dockstream 2 Cordless" in w


def test_the_enrol_button_follows_the_serial_being_typed():
    w = js("wizard.js")
    assert "data-action=\"pl-start\"" in w or "action: 'pl-start'" in w
    assert "plGo.disabled = !plSerialOk" in w


def test_a_petlibro_card_has_its_own_key_and_a_drawer_panel_with_forget():
    c, d = js("cards.js"), js("devices.js")
    assert "c.kind === 'petlibro' ? 'p'" in c and "p\\w+" in c
    assert "plShell" in d and "petlibro/forget" in d and "Forget this device" in d
    assert "!ds.length && !plCards.length" in d, "a Petlibro-only install still shows its devices"
