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


def test_the_drawer_is_built_from_the_entities_the_server_lists_and_never_sends_to_an_offline_device():
    d = js("devices.js")
    assert "(c.petlibro || {}).entities" in d, "the same table Home Assistant is announced from (LPW-210)"
    assert "plControlsBlock" in d and "onChange('petlibro-entity-switch'" in d
    assert "e.writable" in d, "a sensor is never given a control"
    assert "const dis = c.online ? '' : ' disabled'" in d and "disabled: !c.online" in d
    assert "PL_CONTROLS" not in d, "no private list of controls to drift from Home Assistant"


def test_a_command_goes_through_the_api_and_its_receipt_is_followed_by_the_shared_receipts():
    d = js("devices.js")
    assert "api('petlibro/entity'" in d and "watchReceipt(serial, key, r)" in d
    assert "api('petlibro/command'" in d, "Feed now keeps its own path"
    e = js("entities.js")
    assert "api('commands/' + encodeURIComponent(mine))" in e
    for state in ("sent", "acknowledged", "confirmed", "failed", "rejected", "unknown"):
        assert f"{state}:" in e, state
    assert "el.checked = !on" in d, "a switch that was refused goes back"


def test_stopping_the_pump_asks_first_and_turning_it_on_does_not():
    d = js("devices.js")
    assert "key === 'pump_on' &&" in d and "!on &&" in d and "Stop the pump?" in d


def test_settings_has_a_petlibro_proxy_card_that_warns_before_it_sends_anything():
    s, p = js("setup.js"), js("proxy-settings.js")
    assert "petlibro/proxy" in s and "Petlibro cloud proxy" in p
    assert "A feeder never receives anything" in s
    assert "confirmDialog(" in s and "serial number, readings, Wi-Fi signal" in s, "turning it on asks first"
    assert "window.confirm(" not in s
    assert "pl.enabled" in p, "the card does not exist when Petlibro is off"


def test_the_proxy_card_shows_sessions_blocked_rules_and_what_the_cloud_said():
    p = js("proxy-settings.js")
    for part in ("session", "blocked", "learned", "Would be blocked", "The only thing kept on disk"):
        assert part in p
    assert "esc(x.body)" in p, "cloud text is escaped, never injected as markup"


def test_each_mode_that_sends_something_asks_first_and_the_card_says_what_was_delivered():
    s, p = js("setup.js"), js("proxy-settings.js")
    assert "PL_MODE_WARNING" in s and "observe:" in s and "relay:" in s
    assert "Delivered to the device" in p and "x.why" in p
    assert "body: JSON.stringify({ mode })" in s


def test_both_brands_proxy_cards_share_one_switch_and_the_same_rows():
    p, s = js("proxy-settings.js"), js("setup.js")
    assert "data-action=\"proxy-brand\"" in p and "onAction('proxy-brand'" in s
    assert "const both = !!pl.enabled" in p, "the brand switch only exists when Petlibro is on"
    assert "Forward to PetKit" in s and "pk-mode" in s, "turning PetKit forwarding on asks first"


def test_a_petlibro_drawer_lists_its_kept_readings_from_the_shared_history():
    d = js("devices.js")
    assert "history/readings?limit=20&device=" in d and "history_id" in d
    assert "class=\"pl-history\"" in d, "the section is repainted in place, not with the whole body"
    assert "Date.now() - old.at < 60000" in d, "at most one fetch a minute per device"
    assert "Missing history is not proof the device was idle" in d


def test_the_history_page_offers_petlibro_devices_under_their_history_id():
    h = js("device-history.js")
    assert "c.kind === 'petlibro'" in h and "c.petlibro.history_id" in h


def test_a_fountain_with_a_tag_shows_who_drank_from_the_pets_endpoint_at_most_once_a_minute():
    d = js("devices.js")
    assert "api('petlibro/pets')" in d and "'Who drank'" in d and "plHasTags(c)" in d
    assert "Date.now() - PL_PETS.at < 60000" in d, "the body repaints on every refresh"
    assert "esc(t.pet.name)" in d and "esc(t.tag)" in d, "names and tags are escaped, never injected"


def test_the_feeding_plan_editor_keeps_a_draft_and_saving_never_changes_what_the_feeder_does():
    p, d = js("petlibro-plan.js"), js("devices.js")
    assert "import { canPlan, planHtml, loadPlan } from './petlibro-plan.js'" in d and "'Feeding plan'" in d
    assert "api('petlibro/plan?serial='" in p and "method: 'PUT'" in p and "api('petlibro/plan/send'" in p
    assert "st.draft" in p, "an edit lives in a draft, so the periodic repaint cannot wipe a half-typed row"
    assert "not on the feeder until you send it" in p, "saving says it does not change the feeder"
    assert "Send this plan to the feeder? It replaces the plan the feeder holds now" in p, "sending asks first"
    assert "dirty || !plan.stored ? ' disabled'" in p, "an unsaved or empty plan cannot be sent"
    assert "const busy = c.online ? '' : ' disabled'" in p, "nothing is sent to an offline feeder"


def test_the_plan_editor_checks_a_meal_before_asking_and_escapes_what_it_shows():
    p = js("petlibro-plan.js")
    assert "Meal ${i + 1} needs a time." in p and "needs at least one day" in p
    assert "esc(m.at)" in p and "esc(plan.timezone" in p and "esc(note)" in p
    assert "MAX_MEALS = 24" in p
    assert "limitOf(c)" in p, "the portions a meal may carry are the model's own range"
    assert "api('petlibro/schedules'" in p and "skip: true, meal:" in p, "a single meal's next run can be skipped"


def test_the_petlibro_drawer_has_its_own_timeline_tab_that_says_it_is_as_reported():
    t, d = js("petlibro-timeline.js"), js("devices.js")
    assert "'petlibro/timeline?serial='" in t
    assert "plTimelineHtml(c)" in d and "timelineBody ?? timelineTab(id)" in d, "the shared timeline is not mounted"
    assert "AS THE\n// DEVICE REPORTED THEM" in t or "Nothing here is a count" in t
    assert "esc(e.pet)" in t and "esc(e.tag)" in t and ".map(esc)" in t, "names, tags and sources are escaped"
    assert "Date.UTC" in t, "day arithmetic does not depend on the browser's zone"
