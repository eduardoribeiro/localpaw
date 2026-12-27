// The feeding plan editor for a Petlibro feeder (LPW-222).
//
// The plan is the owner's: meals at a LOCAL time on some local weekdays, each a number of portions. It is kept by
// LocalPaw and is NOT on the feeder until Send to feeder, which replaces whatever plan the feeder holds. Saving and
// sending are two buttons on purpose: the first changes nothing the feeder will do, the second changes what it feeds.
//
// Edits are a draft held here, so the panel's periodic repaint cannot wipe a row half typed. A draft is only ever
// replaced by Save or Discard.
import { api, esc, toast } from './core.js';
import { onAction, onChange } from './delegate.js';
import { fmtWhen } from './prefs.js';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MAX_MEALS = 24;
const REFRESH_MS = 60000;
// serial -> { at, plan, draft, error }. `plan` is what the server holds; `draft` is the edited copy, or null.
const PLANS = new Map();

const stateOf = c => PLANS.get(String(c.id));
const limitOf = c => ((c.petlibro || {}).feed_limit || 0) | 0;
const gramsOf = c => Number(((c.petlibro || {}).settings || {}).grams_per_portion) || 0;
const mealsOf = st => (st.draft ? st.draft : st.plan ? st.plan.meals : []);
const canPlan = c => c.category === 'feeder' && limitOf(c) >= 1;

function slotOf(serial) {
  return document.querySelector('.plpanel[data-id="' + CSS.escape(String(serial)) + '"] .pl-plan');
}
function repaint(c) {
  const slot = slotOf(c.id);
  if (slot) slot.innerHTML = planHtml(c);
}
// The card of a serial, for the handlers (they only have the serial in the DOM).
const CARDS = new Map();

function mealRow(c, m, i, saved) {
  const id = esc(c.id);
  const limit = limitOf(c);
  const grams = gramsOf(c);
  const on = new Set(m.days);
  const options = Array.from({ length: limit }, (_, k) => k + 1)
    .map(n => `<option value="${n}"${n === m.portions ? ' selected' : ''}>${n}</option>`)
    .join('');
  const days = DAYS.map(
    (name, d) =>
      `<label class="${on.has(d) ? 'on' : ''}"><input type="checkbox" ${on.has(d) ? 'checked' : ''} data-change="pl-meal-day" data-serial="${id}" data-i="${i}" data-day="${d}"><span>${name}</span></label>`,
  ).join('');
  const skipping = m.skip_end_ms && m.skip_end_ms > Date.now();
  return `<div class="setrow pl-meal">
    <div class="od-fill">
      <div class="t"><label class="sw" title="${m.enabled ? 'On' : 'Off'}"><input type="checkbox" ${m.enabled ? 'checked' : ''} data-change="pl-meal-enabled" data-serial="${id}" data-i="${i}" aria-label="Meal ${i + 1} on"><span class="sl"></span></label>
        <input type="time" value="${esc(m.at)}" required data-change="pl-meal-time" data-serial="${id}" data-i="${i}" aria-label="Meal ${i + 1} time"></div>
      <div class="sched-days">${days}</div>
      ${skipping ? '<div class="h"><span class="mut">The next run is skipped.</span></div>' : ''}
    </div>
    <div class="ctl"><select data-change="pl-meal-portions" data-serial="${id}" data-i="${i}" aria-label="Meal ${i + 1} portions">${options}</select>
      ${grams ? `<span class="mut">≈ ${esc(Math.round(m.portions * grams))} g</span>` : '<span class="mut">portions</span>'}
      ${saved && m.enabled && !skipping ? `<button type="button" class="act ghost" data-action="pl-meal-skip" data-serial="${id}" data-i="${i}">Skip next</button>` : ''}
      <button type="button" class="act ghost" data-action="pl-meal-remove" data-serial="${id}" data-i="${i}">Remove</button></div></div>`;
}

function planHtml(c) {
  CARDS.set(String(c.id), c);
  const st = stateOf(c);
  if (!st) return '<p class="sub">Loading…</p>';
  if (st.error) return `<p class="sub">The plan is unavailable: ${esc(st.error)}</p>`;
  const meals = mealsOf(st);
  const plan = st.plan || {};
  const dirty = !!st.draft;
  const saved = !dirty && plan.stored;
  const next = plan.next_meal_at
    ? `Next meal ${esc(fmtWhen(plan.next_meal_at))} · ${esc(plan.next_meal_portions)} portion${plan.next_meal_portions === 1 ? '' : 's'}.`
    : plan.paused
      ? 'The schedules are paused.'
      : '';
  const note = dirty
    ? 'You have changes that are not saved yet. Saving keeps them here; the feeder is changed only by Send to feeder.'
    : plan.note || '';
  const rows = meals.map((m, i) => mealRow(c, m, i, saved)).join('');
  const id = esc(c.id);
  const busy = c.online ? '' : ' disabled';
  return `<p class="sub">Times are local to ${esc(plan.timezone || 'the add-on’s time zone')}. ${next}</p>
    ${rows || '<p class="sub">No meals yet.</p>'}
    <p class="sub">${esc(note)}</p>
    <div class="actrow">
      <button type="button" class="act" data-action="pl-meal-add" data-serial="${id}"${meals.length >= MAX_MEALS ? ' disabled' : ''}>Add meal</button>
      <button type="button" class="act primary" data-action="pl-plan-save" data-serial="${id}"${dirty ? '' : ' disabled'}>Save</button>
      ${dirty ? `<button type="button" class="act ghost" data-action="pl-plan-discard" data-serial="${id}">Discard changes</button>` : ''}
      <button type="button" class="act" data-action="pl-plan-send" data-serial="${id}"${busy}${dirty || !plan.stored ? ' disabled' : ''} title="${c.online ? 'Replaces the plan the feeder holds' : 'The feeder is not connected'}">Send to feeder</button>
      <span class="cmd-out mut"></span></div>`;
}

async function loadPlan(c, force = false) {
  const key = String(c.id);
  const old = PLANS.get(key);
  if (!canPlan(c) || (old && !force && Date.now() - old.at < REFRESH_MS)) return;
  PLANS.set(key, { ...(old || { draft: null }), at: Date.now() });
  const r = await api('petlibro/plan?serial=' + encodeURIComponent(key));
  const cur = PLANS.get(key) || { draft: null };
  PLANS.set(key, {
    ...cur,
    at: Date.now(),
    error: r && r.error ? r.error : '',
    plan: r && !r.error ? r : cur.plan,
  });
  repaint(c);
}

// A meal the server will accept: the draft is checked here too so the owner is told before a request, but the server
// is still the authority.
function problem(meals) {
  for (const [i, m] of meals.entries()) {
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(m.at || '')) return `Meal ${i + 1} needs a time.`;
    if (!m.days.length) return `Meal ${i + 1} needs at least one day.`;
  }
  return '';
}

// `edit(meals)` changes a copy; the copy becomes the draft.
function edit(serial, fn) {
  const c = CARDS.get(String(serial));
  const st = PLANS.get(String(serial));
  if (!c || !st) return;
  const meals = mealsOf(st).map(m => ({ ...m, days: [...m.days] }));
  fn(meals);
  st.draft = meals;
  repaint(c);
}
const at = el => Number(el.dataset.i);

onChange('pl-meal-enabled', el =>
  edit(el.dataset.serial, m => {
    m[at(el)].enabled = el.checked;
  }),
);
onChange('pl-meal-time', el =>
  edit(el.dataset.serial, m => {
    m[at(el)].at = el.value;
  }),
);
onChange('pl-meal-portions', el =>
  edit(el.dataset.serial, m => {
    m[at(el)].portions = Number(el.value);
  }),
);
onChange('pl-meal-day', el =>
  edit(el.dataset.serial, m => {
    const days = new Set(m[at(el)].days);
    if (el.checked) days.add(Number(el.dataset.day));
    else days.delete(Number(el.dataset.day));
    m[at(el)].days = [...days].sort((a, b) => a - b);
  }),
);
onAction('pl-meal-remove', el =>
  edit(el.dataset.serial, m => {
    m.splice(at(el), 1);
  }),
);
onAction('pl-meal-add', el =>
  edit(el.dataset.serial, m => {
    // A new meal starts at the last one's time on every day, one portion: nothing is fed until it is sent.
    const last = m[m.length - 1];
    m.push({
      at: last ? last.at : '08:00',
      days: [0, 1, 2, 3, 4, 5, 6],
      portions: 1,
      enabled: true,
    });
  }),
);
onAction('pl-plan-discard', el => {
  const st = PLANS.get(el.dataset.serial);
  const c = CARDS.get(el.dataset.serial);
  if (st && c) {
    st.draft = null;
    repaint(c);
  }
});

async function put(serial, meals) {
  return api('petlibro/plan', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      serial,
      // A skipped run (`skip_end_ms`) rides along, so saving an edit to another meal does not undo a skip.
      meals: meals.map(({ at: time, days, portions, enabled, skip_end_ms }) => ({
        at: time,
        days,
        portions,
        enabled,
        ...(skip_end_ms ? { skip_end_ms } : {}),
      })),
    }),
  });
}
onAction('pl-plan-save', async el => {
  const serial = el.dataset.serial;
  const st = PLANS.get(serial);
  const c = CARDS.get(serial);
  if (!st || !c || !st.draft) return;
  const why = problem(st.draft);
  if (why) return toast(why);
  const r = await put(serial, st.draft);
  if (!r || r.error) return toast('Error: ' + ((r && r.error) || 'no answer from LocalPaw'));
  st.plan = r;
  st.draft = null;
  st.at = Date.now();
  toast('Saved here. It is not on the feeder until you send it.');
  repaint(c);
});
onAction('pl-plan-send', async el => {
  const serial = el.dataset.serial;
  const c = CARDS.get(serial);
  if (!c) return;
  if (
    !confirm(
      'Send this plan to the feeder? It replaces the plan the feeder holds now, and its meals run from then on.',
    )
  )
    return;
  const r = await api('petlibro/plan/send', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial }),
  });
  if (!r || r.error || r.state === 'rejected') {
    return toast('Error: ' + ((r && (r.error || r.detail)) || 'no answer from LocalPaw'));
  }
  toast('Sent to the feeder (' + (r.state || 'sent') + ')');
  setTimeout(() => loadPlan(c, true), 4000); // the feeder's answer turns "stored here" into "on the feeder"
});
onAction('pl-meal-skip', async el => {
  const serial = el.dataset.serial;
  const c = CARDS.get(serial);
  const r = await api('petlibro/schedules', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial, skip: true, meal: at(el) }),
  });
  if (!r || r.error || r.state === 'rejected') {
    return toast('Error: ' + ((r && (r.error || r.detail)) || 'no answer from LocalPaw'));
  }
  toast('The next run of that meal is skipped');
  if (c) loadPlan(c, true);
});

export { canPlan, planHtml, loadPlan };
