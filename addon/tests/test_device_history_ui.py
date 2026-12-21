"""Exercise the History page's filters, infinite scroll and escaping against a stubbed API."""
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = (Path(__file__).resolve().parents[1] /
          "localpaw/web/static/js/device-history.js")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_history_filters_load_more_on_scroll_and_escape_device_data(tmp_path):
    harness = tmp_path / "history.mjs"
    harness.write_text("""
const listeners = {};
const elements = {};
const box = {scrollHeight: 1000, scrollTop: 0, clientHeight: 400};
let appended = '';
const tbody = {insertAdjacentHTML: (where, html) => { appended += html; }};
let scrollHandler = null;
function el(id) {
  return elements[id] ||= {value: '', innerHTML: '', textContent: '', disabled: false, hidden: false,
    addEventListener: (name, fn) => { if (name === 'scroll') scrollHandler = fn; },
    querySelector: sel => sel === 'tbody' ? tbody : sel === '.hs-iscroll' ? box : null};
}
el('deviceHistoryKind').value = 'events';
el('deviceHistoryGroup').value = 'day';
el('actDevice').value = '';
globalThis.document = {
  addEventListener: (name, handler) => { listeners[name] = handler; },
  getElementById: el,
};
globalThis.location = {pathname: '/'};
const requests = [];
globalThis.fetch = async url => {
  requests.push(url);
  const parsed = new URL(url, 'http://example.test');
  let result;
  if (parsed.pathname.endsWith('/devices')) result = [{id: 1, name: '<cat>'}];
  else if (parsed.pathname.endsWith('/cards')) result = [];
  else if (parsed.pathname.endsWith('/types')) result = {types: [{value: '10', label: '<Toilet visit> (10)'}, {value: 'litter.level', label: 'litter.level'}]};
  else if (parsed.pathname.endsWith('/feeding-history')) result = {periods: []};
  else if (parsed.pathname.endsWith('/history-summary')) result = {periods: [{
    period: '2026-11-30', observed_toilet_visits: 1, observed_cleaning_completions: 2,
    receipt_time_episodes: 1}]};
  else if (parsed.pathname.endsWith('/history/readings')) result = {items: [{
    observed_at: 1800000000, device_id: 1, device_type: 't5', reading_type: 'litter.level',
    value: 40, unit: '%', provenance: 'reported', source: 'mqtt'}], next_offset: null};
  else result = {items: [{received_at: 1800000000, device_id: 1,
    device_type: 't5', event_type: '10', label: '<visit>', source: 'http'}],
    next_offset: parsed.searchParams.get('offset') === '0' ? 50 : null};
  return {ok: true, json: async () => result};
};
const mod = await import(MODULE_URL);
const flush = async () => { for (let i=0; i<8; i++) await new Promise(setImmediate); };
function trigger(name, key, value) {
  listeners[name]({target: {closest: () => ({dataset: {[key]: value}})}});
}
await mod.initDeviceHistory();
await flush();
if (!el('deviceHistoryResult').innerHTML.includes('&lt;cat&gt;')) throw Error('device not escaped');
if (!el('deviceHistoryResult').innerHTML.includes('&lt;visit&gt;')) throw Error('event not escaped');
if (el('deviceHistoryCount').textContent !== '1+ results') throw Error('count: ' + el('deviceHistoryCount').textContent);
if (requests.some(r => r.includes('offset=50'))) throw Error('loaded more before scrolling');
// scrolling near the end of the table loads the next page and appends to it
box.scrollTop = 900;
scrollHandler();
await flush();
if (!requests.some(r => r.includes('offset=50'))) throw Error('did not load more');
if (!appended.includes('&lt;visit&gt;')) throw Error('next page not appended');
if (el('deviceHistoryCount').textContent !== '2 results') throw Error('count: ' + el('deviceHistoryCount').textContent);
// the page's device picker is the device filter
el('actDevice').value = '1';
mod.setHistoryDevice();
await flush();
if (!requests.some(r => r.includes('history-summary') && r.includes('device=1'))) throw Error('summary not asked');
if (!el('deviceHistorySummary').innerHTML.includes('Nov')) throw Error('summary not shown');
if (!el('deviceHistoryHint').textContent.includes('<cat>')) throw Error('hint does not name the device');
// the Type picker is filled from the API, escaped
if (!el('deviceHistoryType').innerHTML.includes('&lt;Toilet visit&gt; (10)')) throw Error('types not offered');
// Show, Type and the dates apply as they change, with no button
el('deviceHistoryKind').value = 'readings';
el('deviceHistoryType').value = 'litter.level';  // chosen from the picker
trigger('change', 'change', 'hs-filter');
await flush();
if (!requests.some(r => r.includes('history/readings') && r.includes('type=litter.level') && r.includes('device=1')))
  throw Error('filters not sent');
if (!el('deviceHistoryResult').innerHTML.includes('40 %')) throw Error('reading not shown');
if (el('deviceHistoryTitle').textContent !== 'Readings') throw Error('title not switched');
console.log('HISTORY_OK');
""".replace("MODULE_URL", repr(MODULE.as_uri())))
    result = subprocess.run(["node", str(harness)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "HISTORY_OK" in result.stdout
