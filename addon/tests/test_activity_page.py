"""The Activity page: one place with Timeline, Logs and History, and one device dropdown."""
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static" / "js"
HTML = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "templates" / "index.html"


def _js(name: str) -> str:
    return (JS / name).read_text()


def test_activity_has_three_views_and_a_device_dropdown_on_the_right():
    html = HTML.read_text()
    bar = html[html.index('id="subActivity"'):html.index('id="tab-devices"')]
    for view in ("timeline", "log", "history"):
        assert f'data-view="{view}"' in bar
    assert 'id="actDevice"' in bar and 'data-change="act-device"' in bar
    assert bar.index('class="grow"') < bar.index('id="actDevice"'), "the dropdown sits to the right"
    # the history cards moved out of the timeline section into their own page
    timeline = html[html.index('id="tab-timeline"'):html.index('id="tab-history"')]
    assert "deviceHistory" not in timeline and "feedingHistory" not in timeline
    history = html[html.index('id="tab-history"'):html.index('id="tab-pets"')]
    assert 'id="deviceHistory"' in history and 'id="feedingHistory"' in history


def test_the_device_dropdown_narrows_both_the_timeline_and_the_logs():
    timeline, log, nav = _js("timeline.js"), _js("log.js"), _js("nav.js")
    assert "onChange('act-device'" in timeline
    assert "setLogDevice(el.value)" in timeline and "tlSetDevice(el.value)" in timeline
    # a row that arrives after the filter was set is hidden too, and the download honours it
    assert 'data-dev="${' in log and "logRowShown(e)" in log
    assert "!(hideHb && isHeartbeat(e)) && logRowShown(e)" in log
    # History keeps its own pickers, so the dropdown is hidden there
    assert "classList.toggle('hidden', v === 'history')" in nav


def test_the_timeline_page_is_the_home_assistant_layout():
    js = _js("timeline.js")
    for part in ("tl-kicker", "tl-date", "tl-sum", "tl-nav", 'id="tlSearch"', "tl-scrub",
                 'data-action="tl-today"', 'data-action="tl-cal"', 'data-action="tl-jump"'):
        assert part in js, part
    # the kicker uses the browser's locale for both words, so it is never half in one language
    assert "Intl.RelativeTimeFormat" in js
    # a card knows its hour, for the scale to jump to
    assert 'data-hour="${hourOf(s)}"' in js
    # search narrows the cards on screen without a new request
    assert "function applySearch()" in js and "onInput('tl-search'" in js


def test_a_devices_timeline_tab_is_the_activity_timeline_filtered_to_it():
    devices, timeline = _js("devices.js"), _js("timeline.js")
    # mounted into the drawer, and handed back (with the Activity filter restored) on every way out
    assert "function mountTimeline(slot, deviceId)" in timeline
    assert "function unmountTimeline()" in timeline and "TL_DEVICE = EMBED.prevDevice" in timeline
    assert devices.count("unmountTimeline()") >= 2  # before a repaint replaces its slot, and on closing
    # the panel's periodic repaint must not tear a mounted timeline down
    assert "DRAWER_TAB === 'timeline' && body.querySelector('#timelineView')" in devices
    # live refreshes keep reaching it while it is in the drawer
    assert "!EMBED && (!tab || tab.classList.contains('hidden'))" in timeline
