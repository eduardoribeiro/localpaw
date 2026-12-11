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


def test_the_drawer_has_pump_and_light_switches_that_follow_what_the_fountain_reports():
    d = js("devices.js")
    assert "plControls" in d and "role=\"switch\"" in d and "data-action=\"petlibro-control\"" in d
    assert "PL_CONTROLS" in d and "reading: 'pump_on'" in d and "reading: 'light_on'" in d
    assert "typeof readings[k.reading] === 'boolean'" in d, "a switch only for a reading the device has sent"
    assert "c.category !== 'fountain'" in d, "feeders get no fountain switches"
    assert "offline || busy ? ' disabled'" in d, "nothing is sent to an offline device or while one is in flight"


def test_a_command_goes_through_the_api_and_its_receipt_is_followed_and_shown():
    d = js("devices.js")
    assert "api('petlibro/command'" in d and "api('commands/' + encodeURIComponent(r.request_id))" in d
    assert "PL_RECEIPTS" in d, "kept outside the drawer, which is redrawn on every refresh"
    for state in ("sent", "acknowledged", "confirmed", "failed", "rejected", "unknown"):
        assert f"{state}:" in d, state
    assert "r.state === 'rejected' || r.state === 'failed' || r.state === 'unknown' ? r.detail" in d, \
        "the reason is shown when a switch did not move"


def test_stopping_the_pump_asks_first_and_turning_it_on_does_not():
    d = js("devices.js")
    assert "control === 'pump' &&" in d and "!on &&" in d and "Stop the pump?" in d


def test_settings_has_a_petlibro_proxy_card_that_warns_before_it_sends_anything():
    s = js("setup.js")
    assert "petlibro/proxy" in s and "Petlibro cloud proxy" in s
    assert "A feeder never receives anything" in s
    assert "window.confirm(" in s and "serial number, readings, Wi-Fi signal" in s, "turning it on asks first"
    assert "pl.enabled" in s, "the card does not exist when Petlibro is off"


def test_the_proxy_card_shows_sessions_blocked_rules_and_what_the_cloud_said():
    s = js("setup.js")
    for part in ("plSession", "plBlocked", "plLearned", "would be blocked", "the only thing kept on disk"):
        assert part in s
    assert "esc(x.body)" in s, "cloud text is escaped, never injected as markup"


def test_each_mode_that_sends_something_asks_first_and_the_card_says_what_was_delivered():
    s = js("setup.js")
    assert "PL_MODE_WARNING" in s and "observe:" in s and "relay:" in s
    assert "delivered to the device" in s and "x.why" in s
    assert "body: JSON.stringify({ mode })" in s


def test_a_petlibro_drawer_lists_its_kept_readings_from_the_shared_history():
    d = js("devices.js")
    assert "history/readings?limit=20&device=" in d and "history_id" in d
    assert "class=\"pl-history\"" in d, "the section is repainted in place, not with the whole body"
    assert "Date.now() - old.at < 60000" in d, "at most one fetch a minute per device"
    assert "Missing history is not proof the device was idle" in d


def test_the_history_page_offers_petlibro_devices_under_their_history_id():
    h = js("device-history.js")
    assert "c.kind === 'petlibro'" in h and "c.petlibro.history_id" in h
