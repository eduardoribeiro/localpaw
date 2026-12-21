import { api, esc, toast } from './core.js';
import { onAction, onChange } from './delegate.js';
import { loadFeeding } from './feeding-history.js';
import { fmtClock, fmtWhen, getPrefs } from './prefs.js';

// A page of rows is 50; the table loads the next one when it is scrolled near its end (the concept's
// "iscroll"), so there is no Previous / Next.
const PAGE_SIZE = 50;
let initialized = false;
let offset = 0;
let nextOffset = null;
let activeQuery = null;
let requestNumber = 0;
let loading = false;
let rows = []; // what has been loaded for the current query, for Download
const NAMES = {}; // device id -> name, for the Device column and the hint

const $ = id => document.getElementById(id);
const pad = n => String(n).padStart(2, '0');
const localDate = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
// "12-21 09:41" like the concept: the year is in the filters, the seconds in the title.
const shortWhen = ts => {
  if (ts == null) return 'Unknown';
  const d = new Date(ts * 1000);
  // The design's compact 24-hour stamp, unless the household chose 12-hour.
  const clock =
    getPrefs().time_format === '12' ? fmtClock(ts) : `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${clock}`;
};
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
// "Today, Fri 11 Dec" / "Wed 9 Dec" for a day, "Dec 2026" for a month; anything else as it came.
function period(s) {
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(String(s));
  if (!m) return String(s);
  if (!m[3]) return `${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - d.getTime()) / 86400000);
  const base = `${WEEKDAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
  return days === 0 ? `Today, ${base}` : days === 1 ? `Yesterday, ${base}` : base;
}

// The page's device picker is the device filter (the concept has no second one here).
const pickedDevice = () => ($('actDevice') ? $('actDevice').value : '');
function updateHint() {
  const id = pickedDevice();
  $('deviceHistoryHint').textContent =
    `Device: use the picker at the top right. Currently ${id ? NAMES[id] || '#' + id : 'all devices'}.`;
}

// Petlibro devices have no row in /api/devices; the ones with kept history come with the cards, under their
// local history id (LPW-16). They join the page's picker, so the History page can show them.
function addPetlibroToPicker(petlibro) {
  const sel = $('actDevice');
  if (!sel || !sel.querySelectorAll) return;
  sel.querySelectorAll('optgroup[data-pl]').forEach(g => g.remove());
  if (!petlibro.length) return;
  const keep = sel.value;
  sel.insertAdjacentHTML(
    'beforeend',
    `<optgroup label="Petlibro" data-pl="1">${petlibro
      .map(
        c => `<option value="${esc(c.petlibro.history_id)}">${esc(c.name)} (${esc(c.id)})</option>`,
      )
      .join('')}</optgroup>`,
  );
  sel.value = keep;
}

async function initialize() {
  const result = $('deviceHistoryResult');
  if (!initialized) {
    const devices = await api('devices');
    if (!Array.isArray(devices)) {
      result.textContent = 'Could not load devices: ' + (devices.error || 'unknown error');
      return;
    }
    const cards = await api('cards');
    const petlibro = (Array.isArray(cards) ? cards : []).filter(
      c => c.kind === 'petlibro' && (c.petlibro || {}).history_id,
    );
    devices.forEach(d => (NAMES[String(d.id)] = d.name));
    petlibro.forEach(c => (NAMES[String(c.petlibro.history_id)] = c.name));
    initialize.petlibro = petlibro;
    const today = new Date();
    $('deviceHistoryEnd').value = localDate(today);
    $('deviceHistoryStart').value = localDate(new Date(today.getFullYear(), today.getMonth(), 1));
    const box = $('deviceHistoryResult');
    // A scroll event does not bubble, so listen in the capture phase to hear the table inside the box.
    if (box.addEventListener)
      box.addEventListener('scroll', maybeLoadMore, { capture: true, passive: true });
    initialized = true;
    addPetlibroToPicker(petlibro);
    updateHint();
    await startSearch();
    return;
  }
  // Coming back to the page: the picker may have been rebuilt by the Timeline in between.
  addPetlibroToPicker(initialize.petlibro || []);
  updateHint();
}

// The Type picker offers what exists for the chosen device and dates, not a fixed list; a type that no
// longer exists after a filter change falls back to "All types".
async function refreshTypes() {
  const sel = $('deviceHistoryType');
  const params = new URLSearchParams();
  for (const [key, value] of [
    ['device', pickedDevice()],
    ['start', $('deviceHistoryStart').value],
    ['end', $('deviceHistoryEnd').value],
  ]) {
    if (value) params.set(key, value);
  }
  const answer = await api(`history/${$('deviceHistoryKind').value}/types?` + params);
  const types = Array.isArray(answer.types) ? answer.types : [];
  const keep = sel.value;
  sel.innerHTML =
    '<option value="">All types</option>' +
    types.map(t => `<option value="${esc(t.value)}">${esc(t.label)}</option>`).join('');
  sel.value = types.some(t => t.value === keep) ? keep : '';
}

async function startSearch() {
  await refreshTypes();
  activeQuery = {
    kind: $('deviceHistoryKind').value,
    device: pickedDevice(),
    start: $('deviceHistoryStart').value,
    end: $('deviceHistoryEnd').value,
    type: $('deviceHistoryType').value,
    group: $('deviceHistoryGroup').value,
  };
  offset = 0;
  nextOffset = null;
  rows = [];
  $('deviceHistoryTitle').textContent = activeQuery.kind === 'readings' ? 'Readings' : 'Events';
  updateHint();
  await Promise.all([loadSummary(), loadPage(true), loadFeeding()]);
}

async function loadSummary() {
  const summary = $('deviceHistorySummary');
  const q = activeQuery;
  const show = q.kind === 'events' && q.device && q.start && q.end;
  if (!show) {
    summary.innerHTML =
      '<p class="hs-note">Activity totals are available for one device and a date range in Events.</p>';
    return;
  }
  const totals = await api(
    'history-summary?' +
      new URLSearchParams({ device: q.device, start: q.start, end: q.end, group: q.group }),
  );
  if (q !== activeQuery) return;
  if (totals.error) {
    summary.innerHTML = `<p class="hs-note">Summary unavailable: ${esc(totals.error)}</p>`;
  } else if (!totals.periods.length) {
    summary.innerHTML =
      '<p class="hs-note">No qualifying HTTP visit or cleaning reports in this period; coverage is unknown.</p>';
  } else {
    summary.innerHTML = `<p class="hs-note">Observed numeric HTTP reports, all event types. MQTT reports are not included in totals.</p>
      <div class="hs-tw"><table class="hs-tbl"><thead><tr><th>Period</th><th>Toilet visits</th><th>Cleaning completions</th><th>Using receipt time</th></tr></thead><tbody>${totals.periods
        .map(
          p =>
            `<tr><td>${esc(period(p.period))}</td><td>${esc(p.observed_toilet_visits)}</td><td>${esc(p.observed_cleaning_completions)}</td><td>${esc(p.receipt_time_episodes)}</td></tr>`,
        )
        .join('')}</tbody></table></div>`;
  }
}

function rowHtml(item, isEvent) {
  const ts = isEvent ? item.received_at : item.observed_at;
  const type = isEvent
    ? `${item.label || 'Event'} (${item.event_type || 'unknown'})`
    : item.reading_type;
  const value = isEvent ? '—' : `${item.value} ${item.unit || ''}`.trim();
  const prov = isEvent ? 'Report' : item.provenance;
  const device =
    NAMES[String(item.device_id)] || `${item.device_type || 'Device'} #${item.device_id}`;
  const badge = /receipt/i.test(prov || '')
    ? `<span class="hs-badge" data-k="stale">${esc(prov)}</span>`
    : esc(prov);
  return `<tr><td class="hs-nowrap" title="${esc(fmtWhen(ts))}">${esc(shortWhen(ts))}</td><td>${esc(device)}</td><td>${esc(type)}</td><td class="hs-nowrap">${esc(value)}</td><td>${badge}</td><td>${esc(item.source || 'Unknown')}</td></tr>`;
}

function showCount() {
  const el = $('deviceHistoryCount');
  const dl = $('deviceHistoryDownload');
  el.textContent = rows.length
    ? `${rows.length}${nextOffset != null ? '+' : ''} result${rows.length === 1 && nextOffset == null ? '' : 's'}`
    : '';
  dl.hidden = !rows.length;
}

async function loadPage(first) {
  // A new search always goes ahead; only "load more" waits for the page already on its way.
  if (!activeQuery || (loading && !first)) return;
  loading = true;
  const serial = ++requestNumber;
  const q = activeQuery;
  const result = $('deviceHistoryResult');
  if (first) result.textContent = 'Loading history…';
  const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
  for (const key of ['device', 'start', 'end', 'type']) if (q[key]) query.set(key, q[key]);
  const data = await api('history/' + q.kind + '?' + query);
  if (serial !== requestNumber || q !== activeQuery) return; // a newer search took over
  loading = false;
  if (data.error) {
    result.textContent = data.error;
    return;
  }
  nextOffset = data.next_offset;
  const isEvent = q.kind === 'events';
  if (first && !data.items.length) {
    result.innerHTML =
      '<div class="hs-empty"><b>No results</b><p>No records for these filters. Missing history is not proof of no activity.</p></div>';
    showCount();
    return;
  }
  rows.push(...data.items.map(i => ({ item: i, isEvent })));
  const html = data.items.map(i => rowHtml(i, isEvent)).join('');
  if (first) {
    result.innerHTML = `<div class="hs-tw hs-iscroll"><table class="hs-tbl"><thead><tr><th>Time</th><th>Device</th><th>Type</th><th>Value</th><th>Provenance</th><th>Source</th></tr></thead><tbody>${html}</tbody></table></div>`;
  } else {
    const body = result.querySelector && result.querySelector('tbody');
    if (body) body.insertAdjacentHTML('beforeend', html);
  }
  showCount();
  // A short first page that does not fill the box has no scrollbar to trigger the next one.
  maybeLoadMore();
}

// The scrolling box is the table's wrapper; the Events block's own container only holds it.
function maybeLoadMore() {
  if (nextOffset == null || loading) return;
  const box =
    $('deviceHistoryResult').querySelector && $('deviceHistoryResult').querySelector('.hs-iscroll');
  if (!box) return;
  if (box.scrollHeight - box.scrollTop - box.clientHeight < 120) {
    offset = nextOffset;
    loadPage(false);
  }
}

function download() {
  if (!rows.length) return;
  const q = activeQuery;
  const items = rows.map(({ item, isEvent }) => ({
    time: (isEvent ? item.received_at : item.observed_at) ?? null,
    device_id: item.device_id,
    device: NAMES[String(item.device_id)] || null,
    type: isEvent ? item.label || item.event_type : item.reading_type,
    value: isEvent ? null : item.value,
    unit: isEvent ? null : item.unit || null,
    provenance: isEvent ? 'report' : item.provenance,
    source: item.source || null,
  }));
  const text = JSON.stringify(
    {
      source: 'device reports and receipts, as received',
      kind: q.kind,
      coverage: 'unknown',
      items,
    },
    null,
    2,
  );
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `localpaw-${q.kind}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`Saved ${rows.length} loaded ${rows.length === 1 ? 'row' : 'rows'}`);
}

onChange('hs-filter', () => startSearch());
onAction('device-history-download', download);

/** The page's device picker changed: History follows it when it has been opened. */
function setHistoryDevice() {
  if (initialized) startSearch();
}

export { initialize as initDeviceHistory, setHistoryDevice };
