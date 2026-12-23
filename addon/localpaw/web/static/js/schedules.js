import { icon, outlineIcon } from './icons.js';
import { api, esc, toast } from './core.js';
import { onAction, onChange, onSection } from './delegate.js';
import { help } from './help.js';
import { DEV_DETAIL, devPanel, ENTITY_SECTION, scheduleDetail, block } from './devices.js';
import { setEntity } from './commands.js';
import { settingRow } from './entities.js';

onAction('save-schedule', el => {
  const box = el.closest('.sched');
  const ta = box && box.querySelector('.sched-json');
  if (!ta) return;
  try {
    JSON.parse(ta.value);
  } catch (e) {
    return toast('Invalid JSON — not sent');
  }
  setEntity(Number(el.dataset.id), el.dataset.key, ta.value);
});

// --- schedules --------------------------------------------------------------
// PetKit has one scheduling model and four shapes of it, and all but one count
// MINUTES SINCE LOCAL MIDNIGHT with Sunday as weekday 1. The exception is a
// feeder meal's `t`, which counts SECONDS since local midnight — the cloud's
// `n_46560` fires at 12:56:00 (D4SH capture, 2026-08-12). See events/codes.py,
// which is where those facts are written down.
//
// A range whose end is below its start crosses midnight and is correct; a
// one-minute range is something the app itself produced. So nothing here
// sorts, merges or "tidies" a schedule — it only refuses minutes outside a day.

// Working copies, so a background repaint (every ~10s) cannot throw away rows
// somebody just added. The panel-body guard only covers a focused element, and
// adding a row moves focus off it.
const SCHEDULE_EDITS = new Map();
const schedKey = (id, target) => id + ':' + target;

// 1440 is the end of the day, and no <input type="time"> can hold it — 24:00 is
// not a valid time. It only ever appears as `[0, 1440]`, which is PetKit's own
// "entire day", so a row is either ALL DAY or a pair of clocks. That is also the
// vocabulary the app uses, and it saves explaining why one end of a range has a
// checkbox nailed to it.
const DAY_END = 1440;
const isAllDay = pair => pair[0] === 0 && pair[1] === DAY_END;

// The same sentence for every empty schedule. "Not set" on its own reads as a
// gap somebody forgot to fill; the second half is the part that matters — this
// app sets nothing for you, and unset means unrestricted, not broken.
const SCHED_EMPTY =
  '<p class="sub">Not set — nothing here restricts the device. Add a period to change that.</p>';
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

const minToClock = m => {
  const n = Number(m);
  if (!Number.isFinite(n) || n < 0 || n > DAY_END) return '';
  return `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(Math.floor(n) % 60).padStart(2, '0')}`;
};
const clockToMin = s => {
  const parts = String(s).split(':');
  if (parts.length < 2) return null;
  const h = Number(parts[0]),
    m = Number(parts[1]);
  if (!Number.isInteger(h) || !Number.isInteger(m) || h < 0 || h > 23 || m < 0 || m > 59)
    return null;
  return h * 60 + m;
};
// Feeder meals only: `t` is seconds since midnight on the wire.
const secToClock = s => minToClock(Math.floor(Number(s) / 60));
const clockToSec = s => {
  const m = clockToMin(s);
  return m === null ? null : m * 60;
};

function schedValue(id, t) {
  const k = schedKey(id, t.target);
  if (SCHEDULE_EDITS.has(k)) return SCHEDULE_EDITS.get(k);
  return JSON.parse(JSON.stringify(t.value ?? (t.kind === 'feed' ? { schedule: [] } : [])));
}

function schedEdit(id, target, fn, repaint = true) {
  const d = DEV_DETAIL.get(Number(id));
  const t = (d.schedules || []).find(s => s.target === target);
  if (!t) return;
  const value = schedValue(Number(id), t);
  const next = fn(value);
  SCHEDULE_EDITS.set(schedKey(Number(id), target), next === undefined ? value : next);
  SCHED_SENT.delete(schedKey(Number(id), target));
  if (repaint) repaintSchedule(Number(id), target);
}

// A value typed into a text or number field: store the edit and reveal Save
// WITHOUT repainting. Re-rendering the card would replace the very <input> being
// typed in, and an <input type="time"> commits `01:00` the instant its hour
// segment reads `1` (the minute is already `00`), firing `change` mid-entry --
// so a repaint there steals focus before the second digit and the meal lands an
// hour early. The dirty class and toolbar are added in place instead; the next
// full repaint renders the identical thing from SCHEDULE_EDITS.
function schedEditLive(el, fn) {
  schedEdit(el.dataset.id, el.dataset.target, fn, false);
  const sched = el.closest('.sched');
  if (sched) markDirty(sched);
}

// What the footer says and which of its buttons are live. Changed in place, because a text field being typed
// in cannot be repainted under the cursor.
function markDirty(sched) {
  sched.classList.add('dirty');
  for (const b of sched.querySelectorAll(
    '[data-action="sched-save"], [data-action="sched-revert"]',
  ))
    b.disabled = false;
  const st = sched.querySelector('.sched-status');
  if (st) st.innerHTML = STATUS.dirty;
}

// Where a schedule stands. There is no way to read a schedule back from the device, so "in sync" is never
// claimed: what can be said is that there are changes here, or that the last Save was sent and how.
const STATUS = {
  dirty:
    '<span class="badge" data-k="attention"><span class="dot" aria-hidden="true"></span>Unsaved changes</span>',
  queued:
    '<span class="badge" data-k="pending"><span class="dot" aria-hidden="true"></span>Saved, waiting for the device</span>',
  sent: '<span class="badge" data-k="pending"><span class="dot" aria-hidden="true"></span>Sent to the device</span>',
  fetched: at =>
    `<span class="badge" data-k="ok"><span class="dot" aria-hidden="true"></span>The device fetched it at ${at}</span>`,
};
// A feeding schedule is polled (`dev_feed_get`), so for it "waiting" can end: the device asked for it after the last
// save. Anything else cannot be read back, and stays at what Save said.
function fetchedAt(t) {
  if (!t.saved_at || !t.served_at || t.served_at < t.saved_at) return '';
  return new Date(t.served_at * 1000).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  });
}
// The last Save of each schedule this session, until the next edit.
const SCHED_SENT = new Map();

function repaintSchedule(id, target) {
  const d = DEV_DETAIL.get(Number(id));
  const panel = devPanel(Number(id));
  const t = d && (d.schedules || []).find(s => s.target === target);
  const el =
    panel &&
    [...panel.querySelectorAll('.sched-block')].find(
      b => b.dataset.target === target && b.dataset.id === String(id),
    );
  if (el && t) el.outerHTML = renderTarget(d, t);
}

// Everything routed to this card: the raw-JSON `text` entities and now the
// `time` ones too. `renderSchedules` splits them by component.
const scheduleEntities = d =>
  (d.entities || []).filter(e => ENTITY_SECTION[e.component] === 'schedules');

// One [from, to] row: either the whole day, or two clocks. `All day` is a real
// state and not a formatting trick — `[0, 1440]` is the only place 1440 ever
// appears, in every payload PetKit sends.
function rangeRow(id, target, pair, idx, path) {
  const [from, to] = pair;
  const allDay = isAllDay(pair);
  const dat = ` data-id="${esc(id)}" data-target="${esc(target)}" data-idx="${esc(idx)}" data-path="${esc(path ?? '')}"`;
  const times = allDay
    ? '<span class="sched-allday">All day</span>'
    : `<input type="time" value="${esc(minToClock(from))}" data-change="sched-from"${dat}>
       <span class="sched-arrow">→</span>
       <input type="time" value="${esc(minToClock(to))}" data-change="sched-to"${dat}>
       ${to < from ? '<span class="mut sched-note">next day</span>' : ''}`;
  return `<div class="sched-row">
    <span class="sched-vals">${times}</span>
    <span class="sched-acts">
      <button class="link" data-action="sched-toggle-allday"${dat}>${allDay ? 'Pick times' : 'All day'}</button>
      <button class="link danger" data-action="sched-drop-range"${dat} title="Remove this period" aria-label="Remove this period">${icon('close')}</button>
    </span>
  </div>`;
}

function weekdayBar(id, target, repeats, idx) {
  const on = new Set(
    String(repeats || '')
      .split(',')
      .map(Number),
  );
  const dat = ` data-id="${esc(id)}" data-target="${esc(target)}" data-idx="${esc(idx)}"`;
  return `<div class="sched-days">${WEEKDAYS.map(
    (name, i) =>
      `<label class="${on.has(i + 1) ? 'on' : ''}"><input type="checkbox" ${on.has(i + 1) ? 'checked' : ''} data-change="sched-day" data-day="${i + 1}"${dat}><span>${esc(name)}</span></label>`,
  ).join('')}</div>`;
}

function renderRangesEditor(id, t, value) {
  const rows = value.length
    ? value.map((pair, i) => rangeRow(id, t.target, pair, i)).join('')
    : SCHED_EMPTY;
  return `${rows}
    <button class="link" data-action="sched-add-range" data-id="${esc(id)}" data-target="${esc(t.target)}">+ Add period</button>`;
}

function renderWeeklyEditor(id, t, value) {
  const dat = ` data-id="${esc(id)}" data-target="${esc(t.target)}"`;
  const add = `<button class="link"${dat} data-action="sched-add-weekly">+ Add entry</button>`;
  if (!value.length) return `${SCHED_EMPTY}${add}`;
  return `${value
    .map(
      (entry, i) => `<div class="sched-entry">
      <div class="sched-row">
        <span class="sched-vals">
          <label class="sw-inline"><input type="checkbox" ${entry.enable ? 'checked' : ''} data-change="sched-enable"${dat} data-idx="${esc(i)}"><span>Enabled</span></label>
          ${weekdayBar(id, t.target, entry.rpt, i)}
        </span>
        <span class="sched-acts">
          <button class="link danger"${dat} data-idx="${esc(i)}" data-action="sched-drop-weekly" title="Remove this entry" aria-label="Remove this entry">${icon('close')}</button>
        </span>
      </div>
      ${(entry.time || []).map((pair, j) => rangeRow(id, t.target, pair, j, String(i))).join('')}
      <button class="link"${dat} data-path="${esc(i)}" data-action="sched-add-range">+ Add period</button>
    </div>`,
    )
    .join('')}
    ${add}`;
}

// A feeder's meals. Groups of them share weekdays, which is what `re` is on the
// group and `it` is the meals inside it. The amount key is per model, read out
// of a `ctrl` (see events/codes.py::FEED_SCHEDULE_ITEM_KEYS): a Dual-Hopper meal
// is `{id, t, a1, a2}`, one portion per hopper (`t.dual`); a D4H/D4H2 is
// `{id, t, a}` (`t.amount_key === 'a'`); other single hoppers keep `a1`. Sending the wrong key runs the feed and dispenses
// nothing (`err_code 8`), so the control is bound to whichever the model reads.
function stepper(dat, path, mi, field, value, label) {
  const at = `${dat} data-path="${esc(path)}" data-idx="${esc(mi)}" data-field="${field}"`;
  return `<span class="stepper" role="group" aria-label="${esc(label)}">
    <button type="button" aria-label="Fewer" data-action="sched-step" data-dir="-1"${at}>−</button>
    <input type="number" class="sched-portion" min="0" max="255" step="1" value="${esc(value)}" aria-label="${esc(label)}" data-change="sched-meal-${field}"${at}>
    <button type="button" aria-label="More" data-action="sched-step" data-dir="1"${at}>+</button></span>`;
}

function renderFeedEditor(id, t, value) {
  const groups = Array.isArray(value.schedule) ? value.schedule : [];
  const dat = ` data-id="${esc(id)}" data-target="${esc(t.target)}"`;
  if (!groups.length)
    return `<p class="sub">No meals set. The feeder dispenses only when you press Feed.</p>`;
  const perGroupAdd = groups.length > 1;
  return groups
    .map((group, gi) => {
      const meals = group.it || [];
      const rows = meals
        .map((meal, mi) => {
          const key = t.amount_key === 'a' ? 'a' : 'a1';
          const unit = t.dual
            ? 'portions, hopper 1 and 2'
            : t.amount_key === 'a'
              ? 'amount'
              : 'portions';
          return `<div class="meal-row">
        <input type="time" class="meal-time" value="${esc(secToClock(meal.t))}" aria-label="Meal ${esc(mi + 1)} time" data-change="sched-meal-time"${dat} data-path="${esc(gi)}" data-idx="${esc(mi)}">
        <div class="meal-amt">${stepper(dat, gi, mi, key, t.amount_key === 'a' ? (meal.a ?? meal.a1 ?? 0) : (meal.a1 ?? 0), t.dual ? 'Hopper 1' : 'Portions')}${
          t.dual ? stepper(dat, gi, mi, 'a2', meal.a2 ?? 0, 'Hopper 2') : ''
        }<span class="xs mut">${unit}</span></div>
        <button type="button" class="act icon-btn" data-action="sched-drop-meal"${dat} data-path="${esc(gi)}" data-idx="${esc(mi)}" title="Remove this meal" aria-label="Remove meal ${esc(mi + 1)}">${outlineIcon('trash')}</button>
      </div>`;
        })
        .join('');
      return `<div class="sched-group">
      <div class="group-head"><span class="group-label">Days</span>${weekdayBar(id, t.target, group.re, gi)}
        <button type="button" class="act icon-btn" data-action="sched-drop-feed-group"${dat} data-idx="${esc(gi)}" title="Remove these days and their meals" aria-label="Remove these days">${outlineIcon('trash')}</button></div>
      ${rows || '<p class="sub">No meals on these days.</p>'}
      ${perGroupAdd ? `<button type="button" class="act" data-action="sched-add-meal"${dat} data-path="${esc(gi)}">${icon('plus')}Add meal</button>` : ''}
    </div>`;
    })
    .join('');
}

// `type` 0 is a cleaning and 1 a deodorizing, and BOTH live in one array — so
// each section edits its own entries and the save merges the whole array back.
// A section that rewrote only its own rows would delete the other job.
const POINT_SECTIONS = [
  { type: 0, name: 'Scheduled cleaning' },
  { type: 1, name: 'Periodic deodorizing' },
];

function renderPointsEditor(id, t, value) {
  const known = new Set(POINT_SECTIONS.map(s => s.type));
  const sections = POINT_SECTIONS.concat(
    value.some(e => !known.has(e.type)) ? [{ type: null, name: 'Other' }] : [],
  );
  return sections
    .map(section => {
      const rows = value
        .map((entry, i) => ({ entry, i }))
        .filter(({ entry }) =>
          section.type === null ? !known.has(entry.type) : entry.type === section.type,
        );
      const dat = ` data-id="${esc(id)}" data-target="${esc(t.target)}"`;
      return `<div class="sched-entry"><div class="sched-sub">${esc(section.name)}</div>
      ${
        rows.length
          ? rows
              .map(
                ({ entry, i }) => `<div class="sched-row">
        <span class="sched-vals">
          <input type="time" value="${esc(minToClock(entry.time))}" data-change="sched-point-time"${dat} data-idx="${esc(i)}">
          ${weekdayBar(id, t.target, entry.repeats, i)}
          ${section.type === null ? `<span class="mut sched-note">type ${esc(entry.type)}</span>` : ''}
        </span>
        <span class="sched-acts">
          <button class="link danger" data-action="sched-drop-point"${dat} data-idx="${esc(i)}" title="Remove this time" aria-label="Remove this time">${icon('close')}</button>
        </span>
      </div>`,
              )
              .join('')
          : '<p class="sub">No times set.</p>'
      }
      ${section.type === null ? '' : `<button class="link" data-action="sched-add-point"${dat} data-type="${esc(section.type)}">+ Add time</button>`}
    </div>`;
    })
    .join('');
}

function invalidScheduleControl(input, message) {
  // Live edits intentionally do not repaint: doing so destroys a time field
  // halfway through typing. That also means an invalid visual value can be
  // newer than SCHEDULE_EDITS, whose last valid value is what Save would send
  // without this guard. Keep the current field in place, make the reason
  // visible to assistive/native validation UI, then put the caret back there.
  input.setCustomValidity(message);
  if (input.reportValidity) input.reportValidity();
  input.focus();
  toast(message);
  return false;
}

function validateScheduleControls(saveButton) {
  const schedule = saveButton.closest('.sched');
  if (!schedule) return true;
  const controls = schedule.querySelectorAll('input[type="time"], input.sched-portion');
  for (const input of controls) {
    let message = '';
    if (input.type === 'time') {
      if (!input.value || clockToMin(input.value) === null) message = 'Enter a valid schedule time';
    } else {
      const portions = Number(input.value);
      if (
        input.value.trim() === '' ||
        !Number.isInteger(portions) ||
        portions < 0 ||
        portions > 255
      )
        message = 'Portions must be a whole number from 0 to 255';
    }
    if (message) return invalidScheduleControl(input, message);
    input.setCustomValidity('');
  }
  return true;
}

// The footer every schedule ends with: what can be added, where it stands, and the two ways out. Save and
// Discard are always there and only live once something has changed, so the way to send a change to the
// device is never behind a disclosure.
function schedFoot(id, t, dirty, value) {
  const dat = ` data-id="${esc(id)}" data-target="${esc(t.target)}"`;
  let add = '';
  if (t.kind === 'feed') {
    const groups = Array.isArray(value.schedule) ? value.schedule : [];
    const one = groups.length === 1;
    add = `${one ? `<button type="button" class="act"${dat} data-path="0" data-action="sched-add-meal">${icon('plus')}Add meal</button>` : ''}<button type="button" class="act"${dat} data-action="sched-add-feed-group">${icon('plus')}Add days</button>`;
  } else if (t.kind === 'ranges')
    add = `<button type="button" class="act"${dat} data-action="sched-add-range">${icon('plus')}Add period</button>`;
  else if (t.kind === 'weekly')
    add = `<button type="button" class="act"${dat} data-action="sched-add-weekly">${icon('plus')}Add entry</button>`;
  const sent = SCHED_SENT.get(schedKey(id, t.target));
  const at = sent === 'queued' || !sent ? fetchedAt(t) : '';
  const status = dirty ? STATUS.dirty : at ? STATUS.fetched(at) : sent ? STATUS[sent] : '';
  return `<div class="sched-foot">${add}<span class="od-fill"></span><span class="sched-status" role="status">${status}</span>
    <button type="button" class="act"${dat} data-action="sched-revert"${dirty ? '' : ' disabled'}>Discard</button>
    <button type="button" class="act primary"${dat} data-action="sched-save"${dirty ? '' : ' disabled'}>Save to device</button></div>`;
}

function renderTarget(d, t) {
  const value = schedValue(d.id, t);
  const dirty = SCHEDULE_EDITS.has(schedKey(d.id, t.target));
  let body;
  if (t.kind === 'ranges') body = renderRangesEditor(d.id, t, value);
  else if (t.kind === 'weekly') body = renderWeeklyEditor(d.id, t, value);
  else if (t.kind === 'points') body = renderPointsEditor(d.id, t, value);
  else body = renderFeedEditor(d.id, t, value);
  return block(
    d.id,
    t.name,
    `<div class="sched${dirty ? ' dirty' : ''}" data-target="${esc(t.target)}">${body}${schedFoot(d.id, t, dirty, value)}</div>`,
    {
      sub: t.kind === 'feed' ? 'Times are in the device timezone.' : '',
      cls: 'sched-block',
      attr: `data-id="${esc(d.id)}" data-target="${esc(t.target)}"`,
    },
  );
}

function renderSchedules(d, sectionEntities) {
  const targets = d.schedules || [];
  const all = sectionEntities || [];
  const times = all.filter(e => e.component === 'time');
  if (!targets.length && !all.length) return '';
  // A `time` entity is one moment of the day and a schedule target is a list of ranges — the same question to
  // the person reading, different enough underneath that the units are spelled out.
  const timesBlock = times.length
    ? block(d.id, 'Times of day', times.map(e => settingRow(d.id, e)).join(''), {
        sub: 'Each is a single time of day. The periods in the schedules are ranges, a start and an end, which is why they look different.',
      })
    : '';
  return `${targets.map(t => renderTarget(d, t)).join('')}${timesBlock}`;
}

// The raw JSON is the way to edit a shape the editors do not know, so it stays — in Advanced, where the other
// raw things are, rather than between the cards a person actually uses.
function renderRawSchedules(d) {
  const texts = scheduleEntities(d).filter(e => e.component !== 'time');
  if (!texts.length) return '';
  return block(
    d.id,
    'Raw schedules',
    texts
      .map(
        e => `<div class="sched"><div class="sched-head"><span class="sched-name">${esc(e.name)}</span></div>
        <textarea class="sched-json" rows="4" data-id="${esc(d.id)}" data-key="${esc(e.key)}">${esc(typeof e.value === 'string' ? e.value : JSON.stringify(e.value ?? '', null, 2))}</textarea>
        <button class="act" data-action="save-schedule" data-id="${esc(d.id)}" data-key="${esc(e.key)}">Save ${esc(e.name)}</button></div>`,
      )
      .join(''),
    {
      sub: 'What the device is actually served. Nothing here rewrites a field it does not understand.',
    },
  );
}
onSection('raw-schedules', renderRawSchedules);

// The Schedules card is part of a device panel, and `devices.js` draws it —
// but this module reads that module's cached detail, so the render is offered
// by name instead of imported back (see `onSection` in delegate.js).
onSection('schedules', renderSchedules);

// A range lives either at the top level (`ranges`) or inside one weekly entry
// (`weekly`); `data-path` says which, and is the entry index when it is set.
const rangeListOf = (value, path) => (path === '' ? value : value[Number(path)].time);

onChange('sched-from', el =>
  schedEditLive(el, v => {
    const m = clockToMin(el.value);
    if (m !== null) rangeListOf(v, el.dataset.path)[Number(el.dataset.idx)][0] = m;
  }),
);
onChange('sched-to', el =>
  schedEditLive(el, v => {
    const m = clockToMin(el.value);
    if (m !== null) rangeListOf(v, el.dataset.path)[Number(el.dataset.idx)][1] = m;
  }),
);
onAction('sched-toggle-allday', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    const list = rangeListOf(v, el.dataset.path);
    const idx = Number(el.dataset.idx);
    // Leaving "all day" collapses to a zero-length window at midnight rather
    // than inventing an hour — the two clocks appear and you pick them. Going
    // the other way is the one value that means the whole day.
    list[idx] = isAllDay(list[idx]) ? [0, 0] : [0, DAY_END];
  }),
);
onAction('sched-drop-range', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    rangeListOf(v, el.dataset.path).splice(Number(el.dataset.idx), 1);
  }),
);
onAction('sched-add-range', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    // [0, 1440] — the whole day, which is what PetKit's own "entire day"
    // payload is, and the one starting point that changes nothing.
    rangeListOf(v, el.dataset.path ?? '').push([0, DAY_END]);
  }),
);
// A feeder's schedule is an object with the groups inside it; every other kind
// is the list itself.
const entryListOf = v => (Array.isArray(v) ? v : v.schedule);

onChange('sched-day', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    const entry = entryListOf(v)[Number(el.dataset.idx)];
    // The day set has three spellings and this bar renders all of them: a feeder
    // group's `re`, a weekly entry's `rpt`, a cleaning point's `repeats`. Write
    // back the one THIS entry actually carries — resolving `re` last put every
    // feeder click on a stray `repeats` the device never reads, so the weekdays
    // repainted straight back from the untouched `re`.
    const field = 're' in entry ? 're' : 'rpt' in entry ? 'rpt' : 'repeats';
    const days = new Set(
      String(entry[field] || '')
        .split(',')
        .map(Number)
        .filter(Boolean),
    );
    const day = Number(el.dataset.day);
    if (el.checked) days.add(day);
    else days.delete(day);
    entry[field] = [...days].sort((a, b) => a - b).join(',');
  }),
);
onChange('sched-enable', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    v[Number(el.dataset.idx)].enable = el.checked ? 1 : 0;
  }),
);
onAction('sched-add-weekly', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    v.push({ enable: 1, rpt: '1,2,3,4,5,6,7', time: [[0, DAY_END]] });
  }),
);
onAction('sched-drop-weekly', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    v.splice(Number(el.dataset.idx), 1);
  }),
);
onChange('sched-point-time', el =>
  schedEditLive(el, v => {
    const m = clockToMin(el.value);
    if (m !== null) v[Number(el.dataset.idx)].time = m;
  }),
);
onAction('sched-drop-point', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    v.splice(Number(el.dataset.idx), 1);
  }),
);
onAction('sched-add-point', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    // The cloud hands these ids out of one pool shared by both job types — the
    // T5 capture went 110969 then 110970 across a cleaning and a deodorizing
    // entry. With no cloud to ask, one above the highest we hold keeps that
    // property and cannot collide with an entry already on the device.
    const next = v.reduce((max, e) => Math.max(max, Number(e.id) || 0), 0) + 1;
    v.push({
      id: next,
      repeats: '1,2,3,4,5,6,7',
      time: 0,
      type: Number(el.dataset.type),
    });
  }),
);
// --- feeder meals -----------------------------------------------------------
const feedGroup = (v, path) => v.schedule[Number(path)];

// Whether this feeder's meals carry a lone `a` (D4H) rather than `a1`/`a2`.
// The server decides it (defaults.schedule_targets, utils/const.py::
// DEVICE_TYPES_FEEDER_SCHEDULE_A).
const feedUsesA = (id, target) => {
  const d = DEV_DETAIL.get(Number(id));
  const t = ((d && d.schedules) || []).find(s => s.target === target);
  return !!(t && t.amount_key === 'a');
};

// A new single-hopper meal's default `a`. 10 is what the single-hopper path
// sends for a manual feed (ha/commands.py::SINGLE_HOPPER_AMOUNT) — the device's
// own unit, divided by a config constant, NOT portions; a D4H2 cloud schedule
// was captured dispensing at `a: 20`. The owner sets the real size.
const SINGLE_MEAL_AMOUNT = 10;

onAction('sched-add-feed-group', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    if (!Array.isArray(v.schedule)) v.schedule = [];
    v.schedule.push({ re: '1,2,3,4,5,6,7', it: [], itemJsonString: '[]' });
  }),
);
onAction('sched-drop-feed-group', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    v.schedule.splice(Number(el.dataset.idx), 1);
  }),
);
onAction('sched-add-meal', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    const group = feedGroup(v, el.dataset.path);
    if (!Array.isArray(group.it)) group.it = [];
    // Ids only have to be distinct within the schedule the device is handed;
    // one above the highest we hold keeps that true without a cloud to ask.
    const next =
      v.schedule.reduce(
        (max, g) => (g.it || []).reduce((m, meal) => Math.max(m, Number(meal.id) || 0), max),
        0,
      ) + 1;
    // The amount key must match the model, or the feed dispenses nothing.
    const amount = feedUsesA(el.dataset.id, el.dataset.target)
      ? { a: SINGLE_MEAL_AMOUNT }
      : { a1: 1, a2: 0 };
    group.it.push({ id: next, t: 0, ...amount });
  }),
);
onAction('sched-drop-meal', el =>
  schedEdit(el.dataset.id, el.dataset.target, v => {
    feedGroup(v, el.dataset.path).it.splice(Number(el.dataset.idx), 1);
  }),
);
onChange('sched-meal-time', el =>
  schedEditLive(el, v => {
    const s = clockToSec(el.value);
    if (s !== null) feedGroup(v, el.dataset.path).it[Number(el.dataset.idx)].t = s;
  }),
);
const mealAmount = (el, field) =>
  schedEditLive(el, v => {
    const n = Number(el.value);
    if (Number.isInteger(n) && n >= 0 && n <= 255)
      feedGroup(v, el.dataset.path).it[Number(el.dataset.idx)][field] = n;
  });
onChange('sched-meal-a1', el => mealAmount(el, 'a1'));
onChange('sched-meal-a2', el => mealAmount(el, 'a2'));
onChange('sched-meal-a', el => mealAmount(el, 'a'));

onAction('sched-revert', el => {
  SCHEDULE_EDITS.delete(schedKey(Number(el.dataset.id), el.dataset.target));
  repaintSchedule(Number(el.dataset.id), el.dataset.target);
  toast('Changes discarded');
});
// The − and + beside a portion count. The field is a real number input (so Save validates it like any other),
// and these only move it by one inside 0 to 255.
onAction('sched-step', el => {
  const box = el.parentElement.querySelector('input');
  const next = Math.max(0, Math.min(255, (Number(box.value) || 0) + Number(el.dataset.dir)));
  box.value = next;
  box.dispatchEvent(new Event('change', { bubbles: true }));
});
onAction('sched-save', async el => {
  const id = Number(el.dataset.id),
    target = el.dataset.target;
  const d = DEV_DETAIL.get(id);
  const t = (d.schedules || []).find(s => s.target === target);
  if (!t) return;
  if (!validateScheduleControls(el)) return;
  try {
    const res = await api(`devices/${id}/schedule`, {
      method: 'POST',
      body: JSON.stringify({ target, value: schedValue(id, t) }),
    });
    if (res && res.error) return toast(res.error);
    SCHEDULE_EDITS.delete(schedKey(id, target));
    const viaMqtt = res && res.delivered === 'mqtt';
    SCHED_SENT.set(schedKey(id, target), viaMqtt ? 'sent' : 'queued');
    toast(viaMqtt ? 'Sent to the device' : 'Saved. The device picks it up on its next poll');
    repaintSchedule(id, target);
    scheduleDetail(id);
  } catch (e) {
    toast('Save failed: ' + e.message);
  }
});

export { validateScheduleControls };
