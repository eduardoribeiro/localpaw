import { icon, outlineIcon } from './icons.js';
import { BASE, api, esc, deviceLabeler } from './core.js';
import { onAction, onChange, onInput } from './delegate.js';
import { mediaThumbs, observeLazyVideos, _has } from './media.js';
import { setLogDevice, setLogDevices } from './log.js';
import { setHistoryDevice } from './device-history.js';

// ---------------- Timeline ----------------
// How many cards a day shows before "Show N more", and how many each press adds.
const PAGE = 10,
  STEP = 20;
let TL_DATE = null,
  TL_DEVICE = '',
  TL_SEARCH = '',
  TL_SHOWN = PAGE,
  TL_FOPEN = false;
// The Filters menu is multi-select: a card has to match one entry of EACH group that has any.
const TL_KINDS = new Set(),
  TL_PETS = new Set(),
  TL_DEVS = new Set();
// The last answer, so searching and "Show more" repaint without asking the server again.
let TL_LAST = null;
// Open state lives at module scope on purpose. A card whose data changed is rebuilt from markup (see
// `reconcile`), so anything held on its elements is lost — but a global survives, and the markup is
// built from it. An event's content never changes after ingest, so its Debug body is cached for the
// session and a live refresh costs no requests and shows no flicker. A card whose data did NOT
// change is reused untouched.
const TL_DBG_OPEN = new Set();
const TL_STEPS_OPEN = new Set();
const TL_DBG_CACHE = new Map();
// The server cuts a timeline day at LOCAL midnight, so "today" here must mean
// the same thing. toISOString() is UTC, so east of Greenwich it named
// tomorrow's date late in the evening and yesterday's just after midnight —
// the date picker and the data it fetched disagreed about which day it was.
function todayLocal() {
  const d = new Date();
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// --- rendering without tearing the view down -------------------------------
//
// loadTimeline runs 400ms after EVERY websocket event and media frame, so on
// an install with several talkative devices it runs continuously. Replacing
// #timelineView wholesale meant a playing <video> restarted, an open
// <details> collapsed the instant it was opened, and a <select> held open by
// the pointer closed underneath it — reported from a four-device install and
// invisible on a quiet one, where the same code runs a handful of times a day.
//
// Two rules keep it usable, and the second matters as much as the first:
// reconcile the cards by id and REUSE the node when its markup is unchanged,
// and never write to the DOM unless the value actually differs. Reassigning a
// count to the number it already held is what closes an open dropdown.

/** Assign only on change — see the note above about writing to a live DOM. */
function setText(el, text) {
  if (el && el.textContent !== text) el.textContent = text;
}
function setFlag(el, cls, on) {
  if (el && el.classList.contains(cls) !== on) el.classList.toggle(cls, on);
}

//: Last markup rendered per card id, so an unchanged card can be left alone.
//: Keyed the same way `reconcile` keys the DOM, and pruned with it.
const TL_CARD_HTML = new Map();

/** Move any still-valid <video> from the old card into its replacement.
 *
 * A card that changed at all is rebuilt from HTML, which would restart a video
 * that is playing and whose source did not change — the preview loops, so the
 * restart is visible as a blink. Matching on `data-src` (what `media.js`
 * renders and `observeLazyVideos` loads from) keeps the element itself,
 * playback position included.
 */
function adoptVideos(oldCard, fresh) {
  const mine = new Map();
  oldCard.querySelectorAll('video.lazyvid[data-src]').forEach(v => mine.set(v.dataset.src, v));
  fresh.querySelectorAll('video.lazyvid[data-src]').forEach(v => {
    const kept = mine.get(v.dataset.src);
    if (kept) v.replaceWith(kept);
  });
}

/** Make `container`'s children match `items`, reusing every unchanged node.
 *
 * `appendChild` MOVES an existing node rather than copying it, so walking the
 * new order and appending each node both orders the list and preserves the
 * nodes that were kept.
 */
function reconcile(container, items) {
  const existing = new Map();
  for (const el of Array.from(container.children)) {
    const k = el.dataset && el.dataset.tlkey;
    if (k) existing.set(k, el);
    else el.remove();
  }
  for (const { key, html } of items) {
    let node = existing.get(key);
    if (node && TL_CARD_HTML.get(key) === html) {
      existing.delete(key);
    } else {
      const tmp = document.createElement('div');
      tmp.innerHTML = html;
      const fresh = tmp.firstElementChild;
      if (!fresh) continue;
      fresh.dataset.tlkey = key;
      if (node) {
        adoptVideos(node, fresh);
        existing.delete(key);
        node.remove();
      }
      node = fresh;
      TL_CARD_HTML.set(key, html);
    }
    container.appendChild(node);
  }
  for (const [k, el] of existing) {
    el.remove();
    TL_CARD_HTML.delete(k);
  }
}

// One entry per bucket `sessions.filter_counts` fills. Feeding, drinking and cleaning used to have no
// chip, so a feeder's and a fountain's cards belonged to no filter at all — visible under "All" and
// unreachable from anywhere else.
const TL_KIND_LIST = [
  ['toileting', 'Toileting'],
  ['feeding', 'Feeding'],
  ['drinking', 'Drinking'],
  ['cleaning', 'Cleaning'],
  ['pet', 'Pet appeared'],
  ['health_alert', 'Health alert'],
  ['fault', 'Fault'],
];
const KIND_LABEL = Object.fromEntries(TL_KIND_LIST);
// Names for the chips under the bar; refreshed with every answer.
let PET_NAMES = new Map(),
  DEV_NAMES = new Map();
const FSETS = { kind: TL_KINDS, pet: TL_PETS, dev: TL_DEVS };
const filterCount = () => TL_KINDS.size + TL_PETS.size + TL_DEVS.size;

// The device a card belongs to reads the same in the Activity bar's picker and in the menu: its name, and
// "#id" too only when two devices share a name (see `deviceLabeler`).
let devLabel = d => d.name;

function menuItem(g, v, label) {
  return `<button type="button" role="menuitemcheckbox" class="fm-item" aria-checked="false" data-action="tl-fchk" data-g="${g}" data-v="${esc(v)}"><span class="fm-box">${outlineIcon('check')}</span><span>${esc(label)}</span></button>`;
}
function menuSection(label, g, rows) {
  if (!rows.length) return '';
  return `<div class="fm-sec" role="group" aria-label="${label}"><div class="fm-h eyebrow">${label}</div>${rows.map(([v, l]) => menuItem(g, v, l)).join('')}</div>`;
}

// The date bar, the search and the Filters menu. Rebuilt only when the SET of options changes (a pet
// added, a device added); everything that moves — the date, the count, which boxes are ticked — is
// patched in place by `patchControls`, because replacing the menu would close it under the pointer.
function controlsHtml(pets, devs, showDevices) {
  const kindSection = menuSection('Kind', 'kind', TL_KIND_LIST);
  const petSection = menuSection(
    'Pet',
    'pet',
    pets.map(p => [String(p.id), p.name]),
  );
  const deviceSection = showDevices
    ? menuSection(
        'Device',
        'dev',
        devs.map(d => [String(d.id), devLabel(d)]),
      )
    : '';
  return `<div class="tl-controls" data-tlkey="controls">
    <div class="tl-bar">
      <div class="tl-nav">
        <button type="button" class="tl-ib" data-action="tl-shift" data-n="-1" aria-label="Previous day">${outlineIcon('chevron-left')}</button>
        <input type="date" id="tlDate" class="tl-datein" data-change="tl-date" aria-label="Date">
        <button type="button" class="tl-ib" id="tlNext" data-action="tl-shift" data-n="1" aria-label="Next day">${outlineIcon('chevron-right')}</button>
      </div>
      <b class="tl-day" id="tlDay"></b><span class="mut tl-count" id="tlCount" role="status"></span>
      <span class="grow"></span>
      <input type="search" id="tlSearch" class="tl-search" data-input="tl-search" placeholder="Search activity" aria-label="Search activity" autocomplete="off">
      <div class="fmenu-wrap">
        <button type="button" class="tl-fbtn" id="tlFbtn" data-action="tl-ftoggle" aria-haspopup="menu" aria-expanded="false" aria-controls="tlFmenu">${outlineIcon('filter')}<span>Filters</span><span class="tl-fn" id="tlFn" hidden></span>${outlineIcon('chevron-down')}</button>
        <div id="tlFmenu" class="fmenu" role="menu" aria-label="Filter the timeline" hidden>
          ${kindSection}${petSection}${deviceSection}
          <div class="fm-foot"><button type="button" class="tl-clear" id="tlFclear" data-action="tl-clear">Clear all</button></div>
        </div>
      </div>
    </div>
    <div class="tl-chips" id="tlChips" role="group" aria-label="Active filters" hidden></div>
  </div>`;
}

// "Today, Fri 11 Dec": the relative word and the weekday both come from the browser's locale, so the
// label is never half in one language.
function dayLabel() {
  const day = new Date(TL_DATE + 'T12:00:00');
  const diff = Math.round((new Date(todayLocal() + 'T12:00:00') - day) / 86400000);
  const rel = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });
  const word = diff === 0 || diff === 1 ? rel.format(-diff, 'day') : '';
  const text = day.toLocaleDateString(undefined, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
  });
  return word ? `${word.charAt(0).toUpperCase()}${word.slice(1)}, ${text}` : text;
}

function chipsHtml() {
  const chips = [];
  const one = (g, v, label) =>
    chips.push(
      `<button type="button" class="tl-chip" aria-pressed="true" data-action="tl-fchk" data-g="${g}" data-v="${esc(v)}" aria-label="Remove filter ${esc(label)}">${esc(label)}${outlineIcon('close')}</button>`,
    );
  TL_KINDS.forEach(v => one('kind', v, KIND_LABEL[v] || v));
  TL_PETS.forEach(v => one('pet', v, PET_NAMES.get(v) || v));
  TL_DEVS.forEach(v => one('dev', v, DEV_NAMES.get(v) || v));
  return chips.length
    ? chips.join('') +
        '<button type="button" class="tl-clear" data-action="tl-clear">Clear all</button>'
    : '';
}

/** Bring the controls up to date without replacing any of them. */
function patchControls(card, count) {
  const date = card.querySelector('#tlDate');
  if (date && date.value !== TL_DATE) date.value = TL_DATE;
  if (date) date.max = todayLocal();
  const next = card.querySelector('#tlNext');
  const isToday = TL_DATE >= todayLocal();
  if (next && next.disabled !== isToday) next.disabled = isToday;
  setText(card.querySelector('#tlDay'), dayLabel());
  setText(card.querySelector('#tlCount'), `${count} event${count === 1 ? '' : 's'}`);
  const search = card.querySelector('#tlSearch');
  if (search && search.value !== TL_SEARCH && document.activeElement !== search)
    search.value = TL_SEARCH;
  const n = filterCount();
  const badge = card.querySelector('#tlFn');
  if (badge) {
    setText(badge, String(n));
    if (badge.hidden === !!n) badge.hidden = !n;
  }
  const clear = card.querySelector('#tlFclear');
  if (clear && clear.disabled !== !n) clear.disabled = !n;
  card.querySelectorAll('[role="menuitemcheckbox"]').forEach(b => {
    const on = FSETS[b.dataset.g].has(b.dataset.v) ? 'true' : 'false';
    if (b.getAttribute('aria-checked') !== on) b.setAttribute('aria-checked', on);
  });
  const chips = card.querySelector('#tlChips');
  const html = chipsHtml();
  if (chips && chips.dataset.shape !== html) {
    chips.innerHTML = html;
    chips.dataset.shape = html;
  }
  if (chips && chips.hidden === !!html) chips.hidden = !html;
  const btn = card.querySelector('#tlFbtn'),
    menu = card.querySelector('#tlFmenu');
  if (btn && btn.getAttribute('aria-expanded') !== String(TL_FOPEN))
    btn.setAttribute('aria-expanded', String(TL_FOPEN));
  if (menu && menu.hidden === TL_FOPEN) menu.hidden = !TL_FOPEN;
}

// ---- the Filters menu ----------------------------------------------------------------------------
function setFopen(open, focus) {
  if (TL_FOPEN === open) return;
  TL_FOPEN = open;
  const btn = document.getElementById('tlFbtn'),
    menu = document.getElementById('tlFmenu');
  if (btn) btn.setAttribute('aria-expanded', String(open));
  if (menu) menu.hidden = !open;
  if (open) {
    const first = menu && menu.querySelector('[role="menuitemcheckbox"]');
    if (first) first.focus();
  } else if (focus && btn) btn.focus();
}
onAction('tl-ftoggle', () => setFopen(!TL_FOPEN, true));
onAction('tl-fchk', el => {
  const set = FSETS[el.dataset.g];
  if (!set) return;
  const v = el.dataset.v;
  if (set.has(v)) set.delete(v);
  else set.add(v);
  TL_SHOWN = PAGE;
  loadTimeline();
});
onAction('tl-clear', () => {
  TL_KINDS.clear();
  TL_PETS.clear();
  TL_DEVS.clear();
  TL_SHOWN = PAGE;
  loadTimeline();
});
document.addEventListener('click', e => {
  if (TL_FOPEN && !e.target.closest('.fmenu-wrap')) setFopen(false, false);
});
document.addEventListener('keydown', e => {
  if (!TL_FOPEN) return;
  if (e.key === 'Escape') {
    e.preventDefault();
    setFopen(false, true);
    return;
  }
  const items = Array.from(document.querySelectorAll('#tlFmenu [role="menuitemcheckbox"]'));
  const i = items.indexOf(document.activeElement);
  if (i < 0) return;
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    items[(i + 1) % items.length].focus();
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    items[(i - 1 + items.length) % items.length].focus();
  } else if (e.key === 'Tab') setFopen(false, false);
});

// ---- the Timeline can also live inside a device's drawer (its Timeline tab) --------------------
// The same page, filtered to that device. There is only one of it, so mounting moves it there and
// unmounting moves it home and puts the Activity page's own device filter and Filters selection back.
let EMBED = null;
function mountTimeline(slot, deviceId) {
  const v = document.getElementById('timelineView');
  if (!v || !slot) return;
  if (!EMBED)
    EMBED = {
      prevDevice: TL_DEVICE,
      kinds: [...TL_KINDS],
      pets: [...TL_PETS],
      devs: [...TL_DEVS],
      search: TL_SEARCH,
    };
  TL_DEVICE = String(deviceId);
  TL_KINDS.clear();
  TL_PETS.clear();
  TL_DEVS.clear();
  TL_SEARCH = '';
  TL_SHOWN = PAGE;
  v.classList.add('tl-embedded');
  slot.appendChild(v);
  loadTimeline();
}
function unmountTimeline() {
  if (!EMBED) return;
  const v = document.getElementById('timelineView');
  const home = document.getElementById('tab-timeline');
  TL_DEVICE = EMBED.prevDevice;
  TL_KINDS.clear();
  EMBED.kinds.forEach(k => TL_KINDS.add(k));
  TL_PETS.clear();
  EMBED.pets.forEach(k => TL_PETS.add(k));
  TL_DEVS.clear();
  EMBED.devs.forEach(k => TL_DEVS.add(k));
  TL_SEARCH = EMBED.search;
  EMBED = null;
  TL_SHOWN = PAGE;
  if (v && home) {
    v.classList.remove('tl-embedded');
    home.appendChild(v);
  }
}

function syncDeviceSelect(ds) {
  devLabel = deviceLabeler(ds);
  const sel = document.getElementById('actDevice');
  if (!sel) return;
  const opts =
    '<option value="">All devices</option>' +
    ds.map(d => `<option value="${esc(d.id)}">${esc(devLabel(d))}</option>`).join('');
  if (sel.dataset.shape !== opts) {
    sel.innerHTML = opts;
    sel.dataset.shape = opts;
  }
  // The Activity bar's own filter is not touched while the drawer borrows the Timeline.
  if (!EMBED && sel.value !== TL_DEVICE) sel.value = TL_DEVICE;
}
onChange('act-device', el => {
  setLogDevice(el.value);
  tlSetDevice(el.value);
  setHistoryDevice();
});

// ---- search: narrows what is on the day, from the answer already in hand -----------------------
onInput('tl-search', el => {
  TL_SEARCH = el.value;
  TL_SHOWN = PAGE;
  paint();
});
onAction('tl-more', () => {
  TL_SHOWN += STEP;
  paint();
});

async function loadTimeline() {
  if (!TL_DATE) TL_DATE = todayLocal();
  const [ds, pd] = await Promise.all([api('devices'), api('pets').catch(() => ({}))]);
  const pets = pd.pets || [];
  PET_NAMES = new Map(pets.map(p => [String(p.id), p.name]));
  DEV_NAMES = new Map(ds.map(d => [String(d.id), devLabel(d)]));
  // A pet or device that has been deleted must not keep filtering the view to nothing.
  for (const v of [...TL_PETS]) if (!PET_NAMES.has(v)) TL_PETS.delete(v);
  for (const v of [...TL_DEVS]) if (!DEV_NAMES.has(v)) TL_DEVS.delete(v);
  const q = new URLSearchParams({ date: TL_DATE });
  if (TL_KINDS.size) q.set('filter', [...TL_KINDS].join(','));
  // The Activity bar's picker (or the drawer) scopes the whole page to one device; the menu's own
  // Device boxes only exist, and only count, while it is not.
  const devs = TL_DEVICE || [...TL_DEVS].join(',');
  if (devs) q.set('device', devs);
  if (TL_PETS.size) q.set('pet', [...TL_PETS].join(','));
  const data = await api('timeline?' + q.toString());
  TL_LAST = { data, pets, ds };
  paint();
}

/** Draw the day from `TL_LAST`: no request, so searching and "Show more" are instant. */
function paint() {
  if (!TL_LAST) return;
  const { data, pets, ds } = TL_LAST;
  const v = document.getElementById('timelineView');
  if (!v) return;
  // No event store (a bare run, or it failed to open): say so instead of throwing on the missing counts.
  if (!data || data.error) {
    v.textContent = '';
    v.insertAdjacentHTML(
      'afterbegin',
      `<div class="empty"><div class="big">${icon('alert')}</div><b>The timeline is not available</b><p class="mut">${esc((data && data.error) || 'no answer')}</p></div>`,
    );
    return;
  }

  syncDeviceSelect(ds);
  setLogDevices(ds);
  // The page: the bar, then the whole day inside one card. Built once; every refresh patches inside it.
  let main = v.querySelector('.tl-main');
  if (!main) {
    v.textContent = '';
    TL_CARD_HTML.clear();
    v.insertAdjacentHTML(
      'afterbegin',
      '<div class="tl-main"><div class="tl-panel"><div id="tlList" class="tl" role="list"></div><div id="tlEmpty" class="tl-empty" hidden></div><div id="tlFoot" class="tl-foot" hidden></div></div></div>',
    );
    main = v.querySelector('.tl-main');
  }

  // What is on screen: the day, narrowed by the search, cut to the page.
  const q = TL_SEARCH.trim().toLowerCase();
  let rows = data.sessions.map(s => ({ s, ...cardParts(s) }));
  if (q) rows = rows.filter(r => r.hay.includes(q));
  const shown = rows.slice(0, TL_SHOWN);

  let controls = main.querySelector('[data-tlkey="controls"]');
  const showDevices = !TL_DEVICE && !EMBED;
  const shape = controlsHtml(pets, ds, showDevices);
  if (!controls || TL_CARD_HTML.get('controls') !== shape) {
    const tmp = document.createElement('div');
    tmp.innerHTML = shape;
    const fresh = tmp.firstElementChild;
    if (controls) controls.replaceWith(fresh);
    else main.prepend(fresh);
    controls = fresh;
    TL_CARD_HTML.set('controls', shape);
  }
  patchControls(controls, rows.length);

  const list = main.querySelector('#tlList');
  reconcile(
    list,
    shown.map(r => ({ key: 's' + r.s.id, html: r.html })),
  );

  const empty = main.querySelector('#tlEmpty');
  let emptyHtml = '';
  if (!rows.length) {
    if (filterCount() && data.total > 0 && !q) {
      emptyHtml = `<div class="tl-eic">${outlineIcon('filter')}</div><h3>No events for these filters</h3><p class="mut">${data.total} event${data.total === 1 ? '' : 's'} on this day ${data.total === 1 ? 'is' : 'are'} hidden by your filters.</p><button type="button" class="tl-morebtn" data-action="tl-clear">Clear filters</button>`;
    } else if (q && data.sessions.length) {
      emptyHtml =
        '<h3>Nothing matches your search</h3><p class="mut">Try other words, or clear the search.</p>';
    } else {
      emptyHtml = `<div class="tl-eic">${icon('activity')}</div><h3>No events for this day</h3><p class="mut">${EMBED ? 'This device has not reported anything on this day.' : 'Nothing was reported by your devices on this date. Try another day.'}</p>`;
    }
  }
  if (empty.dataset.shape !== emptyHtml) {
    empty.innerHTML = emptyHtml;
    empty.dataset.shape = emptyHtml;
  }
  if (empty.hidden === !!emptyHtml) empty.hidden = !emptyHtml;
  if (list.hidden === !shown.length) list.hidden = !shown.length;

  // "Show N more" closes the list the way the design does.
  const foot = main.querySelector('#tlFoot');
  const left = rows.length - shown.length;
  const footHtml =
    left > 0
      ? `<button type="button" class="tl-morebtn" data-action="tl-more">Show ${Math.min(left, STEP)} more</button>`
      : '';
  if (foot.dataset.shape !== footHtml) {
    foot.innerHTML = footHtml;
    foot.dataset.shape = footHtml;
  }
  if (foot.hidden === !!footHtml) foot.hidden = !footHtml;

  observeLazyVideos();
}
function tlShiftDay(n) {
  const d = new Date(TL_DATE + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  TL_DATE = d.toISOString().slice(0, 10);
  TL_SHOWN = PAGE;
  loadTimeline();
}
function tlSetDate(v) {
  if (!v) return;
  TL_DATE = v;
  TL_SHOWN = PAGE;
  loadTimeline();
}
function tlSetDevice(v) {
  TL_DEVICE = v;
  TL_DEVS.clear();
  TL_SHOWN = PAGE;
  const sel = document.getElementById('actDevice');
  if (sel && sel.value !== v) sel.value = v;
  setLogDevice(v);
  loadTimeline();
}
onAction('tl-shift', el => tlShiftDay(Number(el.dataset.n)));
onChange('tl-date', el => tlSetDate(el.value));
onAction('tl-dbg', el => toggleDebug(Number(el.dataset.id)));
onAction('tl-steps', el => {
  const id = Number(el.dataset.id);
  if (TL_STEPS_OPEN.has(id)) TL_STEPS_OPEN.delete(id);
  else TL_STEPS_OPEN.add(id);
  paint();
});

// Keyed by event_kind (NOT s.kind) — the chip is the thing the card is about.
const KIND_TAG = {
  toilet_visit: 'Toilet',
  pet: 'Appeared',
  motion: 'Motion',
  cleaning: 'Cleaning',
  error: 'Alert',
  feeding: 'Feeding',
  // A fountain's kinds. Without these the chip rendered the raw lowercase
  // string, so every W7H row was the one card on the page not in title case.
  drinking: 'Drinking',
  system: 'System',
};
// The time column is a time of day: "08:12", or "8:12 AM" where the viewer's locale says so. Seconds
// stay on the steps under a card and in Debug, where two reports a few seconds apart matter.
function hhmm(ts) {
  return ts
    ? new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
    : '';
}
function hhmmss(ts) {
  return ts ? new Date(ts * 1000).toLocaleTimeString() : '';
}

// The timeline's time column is a FIXED grid track, and `toLocaleTimeString()`
// follows the viewer's locale — so "13:23" and "1:23 PM" have to share one
// width. They don't: a 12-hour time is 3 characters longer and would run into
// the line. Widening unconditionally would waste room for everyone on a 24-hour
// locale, and forcing `hour12: false` would override a preference that is the
// viewer's to make. So the track is sized once, from what the locale resolves to.
(function sizeTimeColumn() {
  let twelve = false;
  try {
    twelve = !!new Intl.DateTimeFormat(undefined, { timeStyle: 'short' }).resolvedOptions().hour12;
  } catch (_) {
    // Older engine with no resolved `hour12`: 13:00 is unambiguous — a 12-hour locale renders it
    // with a suffix, a 24-hour one does not.
    twelve = /[AaPp]\.?[Mm]/.test(new Date(2020, 0, 1, 13, 0, 0).toLocaleTimeString());
  }
  if (twelve) {
    document.documentElement.style.setProperty('--tl-time-w', '88px');
    document.documentElement.style.setProperty('--tl-time-w-sm', '72px');
  }
})();

// A decoded field's grade is the honest part of this panel: it says whether we
// are reading a value we have confirmed, one we inferred from captures, one
// the firmware names but we have never seen, or one we are passing through
// without understanding it at all.
function dbgGrade(g) {
  return `<span class="tl-grade ${esc(g || 'unknown')}">${esc(g || 'unknown')}</span>`;
}

// A timestamp row is rendered HERE, from its raw epoch, so the whole page
// speaks one timezone: the reader's. The server's own formatting uses the
// container's zone, which on an install running UTC put "12:19:58 +0000" one
// row below a card headed "2:20:19 PM" — the same instant, described twice,
// two hours apart. Anything the server did not flag keeps its rendered text.
function fieldText(f) {
  if (!f.epoch) return f.text;
  const n = Number(f.raw);
  return Number.isFinite(n) && n > 0 ? new Date(n * 1000).toLocaleString() : f.text;
}

// One event's Debug body: the raw payload first, as the device sent it, then — folded — how LocalPaw
// read it. The graded "what this code means" table is the honest part: it says whether we are reading
// a value we have confirmed, one we inferred from captures, one the firmware names but we have never
// seen, or one we are passing through without understanding it at all.
function dbgBody(d) {
  if (!d) return '<p class="mut">loading…</p>';
  if (d.error) return `<p class="mut">${esc(d.error)}</p>`;
  const e = d.event || {},
    c = d.code;

  const decoded = (d.decoded || [])
    .map(
      f =>
        `<tr>
      <td>${esc(f.label)}</td><td><b>${esc(fieldText(f))}</b></td>
      <td class="mut"><code>${esc(JSON.stringify(f.raw))}</code></td>
      <td>${dbgGrade(f.grade)}</td></tr>` +
        (f.note
          ? `<tr class="tl-note"><td></td><td colspan="3" class="mut">${esc(f.note)}</td></tr>`
          : ''),
    )
    .join('');

  const meta = [
    ['Event id', e.id],
    ['Code', e.event_type],
    ['Kind', e.event_kind],
    ['Transport', e.source],
    ['Device', [e.device_id, e.device_type].filter(Boolean).join(' · ')],
    ['Received', e.ts ? new Date(e.ts * 1000).toLocaleString() : ''],
    ['Episode', e.related_event],
    ['Parent episode', e.parent_event],
    ['Dedup key', e.event_uid],
    // Reported vs resolved. A ref with no pet means the box is still matching
    // against faces cached from PetKit's cloud — bind it in the Pets tab.
    ['Reported pet id', e.pet_ref],
    ['Pet', e.pet_name || e.pet_id],
    ['Match score', e.score],
  ]
    .filter(([, v]) => v !== null && v !== undefined && v !== '')
    .map(([k, v]) => `<tr><td>${esc(k)}</td><td colspan="3"><code>${esc(v)}</code></td></tr>`)
    .join('');

  const codeBlock = c
    ? `<table class="tl-dbgt">
      <tr><td>Means</td><td colspan="2"><b>${esc(c.label)}</b></td><td>${dbgGrade(c.grade)}</td></tr>
      ${c.firmware ? `<tr><td>Firmware</td><td colspan="3"><code>${esc(c.firmware)}</code></td></tr>` : ''}
      ${c.note ? `<tr class="tl-note"><td></td><td colspan="3" class="mut">${esc(c.note)}</td></tr>` : ''}
    </table>`
    : '<p class="mut">This code is in no table yet — it will read as a bare "Event N".</p>';

  return `<div class="tl-dbgin">
    <pre class="raw">${esc(JSON.stringify(d.content || {}, null, 2))}</pre>
    <details class="adv"><summary>How LocalPaw read it</summary>
      <h4>What this code means</h4>${codeBlock}
      <h4>Decoded payload</h4>${
        decoded
          ? `<table class="tl-dbgt">${decoded}</table>`
          : '<p class="mut">The device sent no content.</p>'
      }
      <h4>Event record</h4><table class="tl-dbgt">${meta}</table>
    </details>
    <details class="adv"><summary>Raw state snapshot</summary><pre class="raw">${esc(JSON.stringify(d.state || {}, null, 2))}</pre></details>
  </div>`;
}

// Every stored event behind a card: its own, then each step under it.
function eventIds(s) {
  const ids = [s.id, ...(s.sub_events || []).map(e => e.id)].filter(i => i != null);
  return [...new Set(ids)];
}
// The open Debug panel of one card. A card with steps shows one body per event, each named.
function dbgPanel(s) {
  const ids = eventIds(s);
  const name = id => {
    if (id === s.id) return s.label || 'Event';
    const e = (s.sub_events || []).find(x => x.id === id) || {};
    return `${hhmmss(e.ts)} · ${e.label || e.event_type || 'Event'}`;
  };
  return ids
    .map(
      id =>
        `${ids.length > 1 ? `<h4 class="tl-dbgh">${esc(name(id))}</h4>` : ''}${dbgBody(TL_DBG_CACHE.get(id))}`,
    )
    .join('');
}
async function toggleDebug(id) {
  const s = TL_LAST && TL_LAST.data.sessions.find(x => x.id === id);
  if (!s) return;
  if (TL_DBG_OPEN.has(id)) TL_DBG_OPEN.delete(id);
  else TL_DBG_OPEN.add(id);
  paint(); // the card's markup now differs, so it alone is rebuilt — with "loading…" where uncached
  if (!TL_DBG_OPEN.has(id)) return;
  const need = eventIds(s).filter(i => !TL_DBG_CACHE.has(i));
  if (!need.length) return;
  await Promise.all(need.map(async i => TL_DBG_CACHE.set(i, await api('timeline/' + i))));
  // The view may have been repainted while the requests were in flight; paint() reads the cache, so a
  // panel toggled shut meanwhile simply stays shut.
  paint();
}

// What a card says, as text and as markup. The search runs over the text, so what you can search for
// is exactly what you can read.
//
// Title (bold): what happened, in a sentence. Details (muted, one line): the type of activity, the
// device, then the facts of the episode — time spent, weight, waste — and who the device recognised.
// Each fact reads "label <b>value</b>" and stays unbreakable: the line used to wrap between "2.07" and
// "kg", which reads as two different numbers at a glance.
function cardParts(s) {
  const tag = KIND_TAG[s.event_kind] || (s.event_kind || 'event').replace(/_/g, ' ');
  const facts = []; // [plain, html]
  if (s.kind === 'visit') {
    if (s.duration_sec != null)
      facts.push([
        `spent ${Math.round(s.duration_sec)}s`,
        `spent <b>${Math.round(s.duration_sec)}s</b>`,
      ]);
    if (s.weight != null) {
      const kg = (s.weight / 1000).toFixed(2);
      facts.push([`weighed ${kg} kg`, `weighed <b>${kg} kg</b>`]);
    }
  }
  for (const b of s.bits || []) {
    // "waste 42 g" / "litter 40%" / "yowled 12s" — bold from the first digit. A bit with no number
    // ("waste", "yowled") has nothing to bold and is printed as-is.
    const m = String(b).match(/^(\D+?)\s+(\d.*)$/);
    facts.push([String(b), m ? `${esc(m[1])} <b>${esc(m[2])}</b>` : esc(b)]);
  }
  const visit = s.kind === 'visit';
  const title = visit
    ? s.pet_name
      ? `${s.pet_name} used the litter box`
      : 'Litter box visit'
    : s.label || tag;
  const device = EMBED ? '' : s.device_name || '';
  // Who the device's NPU recognised. Absent when it recognised nobody, which is normal for a passing
  // glance. A visit's title already names them.
  const petName = s.pet_name && !visit ? s.pet_name : '';
  const petHtml = petName
    ? `<span class="tl-pet">${s.pet_photo_url ? `<img src="${BASE}${esc(s.pet_photo_url)}" alt="">` : ''}${esc(petName)}</span>`
    : '';
  const metaPlain = [tag, device, ...facts.map(f => f[0]), petName].filter(Boolean);
  const metaHtml = [
    esc(tag),
    esc(device),
    ...facts.map(f => `<span class="tl-nb">${f[1]}</span>`),
    petHtml,
  ]
    .filter(Boolean)
    .join(' · ');

  const subs = s.sub_events || [];
  const hay = [title, ...metaPlain, ...subs.map(e => e.label || e.event_type || '')]
    .join(' ')
    .toLowerCase();
  return { hay, html: sessionRow(s, title, metaHtml) };
}

// A step under a card: its own time (to the second) and label, and its media.
function stepRow(e) {
  return `<div class="tl-step"><span class="tl-st">${hhmmss(e.ts)}</span><div class="tl-sb"><span>${esc(e.label || e.event_type || '')}</span>${e.media && _has(e.media) ? `<div class="tl-media">${mediaThumbs(e.media)}</div>` : ''}</div></div>`;
}

function sessionRow(s, title, metaHtml) {
  // Amber asks for attention, red is a fault. A health alert (a yowling visit) is the first; the
  // device reporting an error is the second.
  const sev = s.severity === 'error' ? 'error' : s.severity === 'alert' ? 'alert' : '';
  const subs = s.sub_events || [];
  const primary = subs.filter(e => !e.detail),
    detail = subs.filter(e => e.detail);
  const stepsOpen = TL_STEPS_OPEN.has(s.id);
  const dbgOpen = TL_DBG_OPEN.has(s.id);
  const chev = outlineIcon('chevron-right', { cls: 'chev' });
  return `<div class="tl-row" role="listitem">
    <div class="tl-time" title="${esc(hhmmss(s.display_ts ?? s.ts))}">${esc(hhmm(s.display_ts ?? s.ts))}</div>
    <div class="tl-body"${sev ? ` data-k="${sev}"` : ''}>
      <div class="tl-t">${esc(title)}</div>
      <div class="tl-meta">${metaHtml}</div>
      ${s.media && _has(s.media) ? `<div class="tl-media">${mediaThumbs(s.media)}</div>` : ''}
      ${primary.length || detail.length ? `<div class="tl-steps">${primary.map(stepRow).join('')}${detail.length ? `<button type="button" class="tl-tog" data-action="tl-steps" data-id="${esc(s.id)}" aria-expanded="${stepsOpen}">${chev}${stepsOpen ? 'Hide' : 'Show'} ${detail.length} more step${detail.length > 1 ? 's' : ''}</button>${stepsOpen ? detail.map(stepRow).join('') : ''}` : ''}</div>` : ''}
      <button type="button" class="tl-tog" data-action="tl-dbg" data-id="${esc(s.id)}" aria-expanded="${dbgOpen}">${chev}Debug</button>
      ${dbgOpen ? `<div class="tl-dbgp">${dbgPanel(s)}</div>` : ''}
    </div>
  </div>`;
}

let _timelineT = null;
function scheduleTimeline() {
  const tab = document.getElementById('tab-timeline');
  if (!EMBED && (!tab || tab.classList.contains('hidden'))) return; // not looking at it — nothing to refresh
  clearTimeout(_timelineT);
  _timelineT = setTimeout(loadTimeline, 400);
}

export { loadTimeline, scheduleTimeline, tlSetDevice, mountTimeline, unmountTimeline };
