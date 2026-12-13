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


def test_the_timeline_page_is_the_concepts_layout():
    js = _js("timeline.js")
    # the date bar: previous, a date input, next, the day label and the count, then search and Filters
    for part in ('data-action="tl-shift"', 'id="tlDate"', 'id="tlDay"', 'id="tlCount"',
                 'id="tlSearch"', 'id="tlFbtn"', 'id="tlFmenu"', 'id="tlChips"'):
        assert part in js, part
    # the old pill row, the big date heading and the hour scale are gone
    for gone in ("tl-kicker", "tl-scrub", 'data-action="tl-jump"', "visibleFilters", "tl-filterbar"):
        assert gone not in js, gone
    # the day label uses the browser's locale for both words, so it is never half in one language
    assert "Intl.RelativeTimeFormat" in js
    # the Filters menu is multi-select: Kind, Pet and Device, each a set
    assert "const TL_KINDS = new Set()" in js and "TL_PETS" in js and "TL_DEVS" in js
    for section in ("kindSection = menuSection(", "petSection = menuSection(", "deviceSection = showDevices"):
        assert section in js, section
    # search narrows from the answer already in hand, and the day is cut into pages with "Show N more"
    assert "onInput('tl-search'" in js and 'data-action="tl-more"' in js
    # every activity folds its Debug open, and the open state survives a repaint
    assert 'data-action="tl-dbg"' in js and "TL_DBG_OPEN" in js


def test_the_activity_head_is_a_page_header_above_the_tabs():
    html = HTML.read_text()
    bar = html[html.index('id="subActivity"'):html.index('id="tab-devices"')]
    assert bar.index("page-h") < bar.index("acttabs"), "the header sits above the tabs"
    assert 'class="eyebrow">Activity' in bar and "What <span" in bar and "from every device" in bar


def test_a_devices_timeline_tab_is_the_activity_timeline_filtered_to_it():
    devices, timeline = _js("devices.js"), _js("timeline.js")
    # mounted into the drawer, and handed back (with the Activity filter restored) on every way out
    assert "function mountTimeline(slot, deviceId)" in timeline
    assert "function unmountTimeline()" in timeline and "TL_DEVICE = EMBED.prevDevice" in timeline
    assert devices.count("unmountTimeline()") >= 2  # before a repaint replaces its slot, and on closing
    # the panel's periodic repaint must not tear a mounted timeline down
    assert "tabOf(id) === 'timeline' && body.querySelector('#timelineView')" in devices
    # live refreshes keep reaching it while it is in the drawer
    assert "!EMBED && (!tab || tab.classList.contains('hidden'))" in timeline
