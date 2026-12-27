// A Petlibro device's Timeline tab (LPW-221): one local day of what it did, newest first.
//
// It does not use the shared timeline (`timeline.js`), which is built for PetKit visits with media and reads the event
// store. A Petlibro device has no events there: their meaning is not verified on hardware (LPW-159). What it has is the
// drinks LocalPaw saw and the dispenses a feeder reported, kept in LocalPaw's own small logs. They are listed AS THE
// DEVICE REPORTED THEM, filed when LocalPaw heard them. Nothing here is a count or a total.
import { outlineIcon } from './icons.js';
import { api, esc } from './core.js';
import { onAction, onChange } from './delegate.js';
import { fmtClock } from './prefs.js';

const REFRESH_MS = 30000;
// serial -> { date, data, error, at }. `date` is what was asked for ('' means today in the add-on's zone).
const STATE = new Map();
const CARDS = new Map();

function slotOf(serial) {
  return document.querySelector(
    '.plpanel[data-id="' + CSS.escape(String(serial)) + '"] .pl-timeline',
  );
}
function repaint(c) {
  const slot = slotOf(c.id);
  if (slot) slot.innerHTML = innerHtml(c);
}

// Midnight-safe day arithmetic on a YYYY-MM-DD, in UTC so the browser's own zone and daylight saving cannot move it.
function shifted(date, n) {
  const [y, m, d] = date.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

function eventHtml(e) {
  const when = esc(fmtClock(e.ts, { seconds: true }));
  if (e.kind === 'drink') {
    const who = e.pet
      ? esc(e.pet)
      : e.tag
        ? `<span class="mut">Not assigned</span> <code>${esc(e.tag)}</code>`
        : '<span class="mut">No tag at the bowl</span>';
    const parts = [`${esc(Math.round(e.ml * 10) / 10)} mL`];
    if (e.seconds) parts.push(`${esc(Math.round(e.seconds))} s`);
    return `<li class="pltl-row"><span class="pltl-t">${when}</span><span class="pltl-k">Drink</span><span>${who} · ${parts.join(' · ')}</span></li>`;
  }
  const got =
    e.portions == null
      ? 'portions unknown'
      : `${esc(e.portions)} portion${e.portions === 1 ? '' : 's'}`;
  const asked =
    e.requested != null && e.requested !== e.portions ? ` of ${esc(e.requested)} asked` : '';
  const how = [e.source, e.result].filter(Boolean).map(esc).join(' · ');
  return `<li class="pltl-row"><span class="pltl-t">${when}</span><span class="pltl-k">Feed</span><span>${got}${asked}${how ? ` · ${how}` : ''}</span></li>`;
}

function innerHtml(c) {
  CARDS.set(String(c.id), c);
  const st = STATE.get(String(c.id));
  const id = esc(c.id);
  const day = (st && st.data && st.data.date) || '';
  const bar = `<div class="tl-bar"><div class="tl-nav">
      <button type="button" class="tl-ib" data-action="plt-shift" data-serial="${id}" data-n="-1" aria-label="Previous day" ${day ? '' : 'disabled'}>${outlineIcon('chevron-left')}</button>
      <input type="date" class="tl-datein" value="${esc(day)}" data-change="plt-date" data-serial="${id}" aria-label="Date">
      <button type="button" class="tl-ib" data-action="plt-shift" data-serial="${id}" data-n="1" aria-label="Next day" ${day ? '' : 'disabled'}>${outlineIcon('chevron-right')}</button></div>
      <button type="button" class="act ghost" data-action="plt-today" data-serial="${id}">Today</button></div>`;
  if (!st || (!st.data && !st.error)) return `${bar}<p class="sub">Loading…</p>`;
  if (st.error) return `${bar}<p class="sub">The timeline is unavailable: ${esc(st.error)}</p>`;
  const events = st.data.events || [];
  return `${bar}${
    events.length
      ? `<ul class="pltl">${events.map(eventHtml).join('')}</ul>`
      : '<p class="sub">Nothing was reported on this day.</p>'
  }<p class="sub" style="margin-top:12px">${esc(st.data.note || '')} Times are in the add-on's zone (${esc(st.data.timezone || 'unknown')}).</p>`;
}

async function load(c, date, force = false) {
  const key = String(c.id);
  const old = STATE.get(key);
  const want = date === undefined ? (old ? old.date : '') : date;
  if (!force && old && old.date === want && Date.now() - old.at < REFRESH_MS) return;
  STATE.set(key, { ...(old || {}), date: want, at: Date.now() });
  const r = await api(
    'petlibro/timeline?serial=' +
      encodeURIComponent(key) +
      (want ? '&date=' + encodeURIComponent(want) : ''),
  );
  const cur = STATE.get(key);
  if (!cur || cur.date !== want) return; // the owner moved to another day while this was in flight
  STATE.set(key, {
    ...cur,
    at: Date.now(),
    error: r && r.error ? r.error : '',
    data: r && !r.error ? r : cur.data,
  });
  repaint(c);
}

const withCard = (serial, fn) => {
  const c = CARDS.get(String(serial));
  if (c) fn(c);
};
onChange('plt-date', el => withCard(el.dataset.serial, c => el.value && load(c, el.value, true)));
onAction('plt-today', el => withCard(el.dataset.serial, c => load(c, '', true)));
onAction('plt-shift', el =>
  withCard(el.dataset.serial, c => {
    const st = STATE.get(String(c.id));
    const day = st && st.data && st.data.date;
    if (day) load(c, shifted(day, Number(el.dataset.n)), true);
  }),
);

const timelineHtml = c => `<div class="pl-timeline">${innerHtml(c)}</div>`;
export { timelineHtml, load as loadTimeline };
