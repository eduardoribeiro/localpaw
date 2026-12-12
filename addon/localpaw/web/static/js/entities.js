import { api, esc } from './core.js';
import { onInput } from './delegate.js';
import { fmtEntityValue } from './format.js';
import { help } from './help.js';

// A table of entities: name, value and where the value lives in the state. The drawer's State block shows
// the sensors as tiles and keeps this table behind its "All entities" disclosure, with `all` adding each
// entity's component.
function entityTable(d, rows, all = false) {
  return `<table class="stbl"><tbody>${rows
    .map(
      e => `<tr><td>${esc(e.name)}</td>
      <td>${fmtEntityValue(e)}</td>
      <td class="mut">${all ? `${esc(e.component)}<br>` : ''}<code>${esc(e.value_path || e.key)}</code></td></tr>`,
    )
    .join('')}</tbody></table>`;
}

// Both are Beta in PetKit's own app, and pH has a hardware prerequisite that is
// invisible from here — without the right litter the toggle is on and nothing
// is ever measured, which looks like a bug rather than a missing consumable.
//: Per-control explanations, keyed by entity key, rendered as a `?` beside the
//: label by `controlRow`. These used to be one paragraph sitting UNDER both
//: switches it described, with its bold words ("Yowling", "Urine pH") not even
//: matching the labels above it ("Yowling Detection", "Urine pH Detection") —
//: so the reader had to work out which sentence went with which toggle.
//:
//: Only add an entry where the label genuinely is not enough. A `?` on every
//: row is the same wall of text with extra clicks.
const ENTITY_HELP = {
  yowling_detection:
    "Listens for meowing while a cat is in the box and records when it heard some. PetKit frames repeated yowling as a possible sign of discomfort — it is a health signal, not a novelty. Beta in PetKit's app.",
  ph_detection:
    "Reads the colour of PetKit's own pH-indicator litter from the camera. With ordinary litter it measures nothing at all. Beta in PetKit's app.",
  vomit_detection:
    'Watches for vomiting. A detection result carries a `vomit_info` list, which stays empty while this is off.',
};

//: One line under a control's name, keyed by entity key — what it does, in the owner's words. Kept here
//: and not in the entity definitions because it is panel copy: Home Assistant never sees it. An entity
//: with no entry simply has no line; a guess would be worse than a gap, so only what the name and the
//: firmware notes settle is written.
const ENTITY_DESC = {
  auto_work: 'Cleans by itself after a visit.',
  child_lock: 'Locks the buttons on the device.',
  display: 'Turns the display on the device on or off.',
  disturb_mode: 'Keeps the device quiet during its do-not-disturb hours.',
  deep_clean: 'Runs a longer, more thorough cleaning cycle.',
  bury: 'Covers the waste with litter after a cleaning.',
  fixed_time_clear: 'Cleans at set times of day, chosen under Schedules.',
  auto_spray: 'Deodorizes after a visit.',
  fixed_time_spray: 'Deodorizes at set times of day, chosen under Schedules.',
  deep_spray: 'Runs a longer deodorizing cycle.',
  camera: 'Turns the camera on or off.',
  microphone: 'Turns the microphone on or off.',
  night_vision: 'Lets the camera see in the dark.',
  video_timestamp: 'Prints the time on recorded video.',
  time_display: 'Prints the time on recorded video.',
  voice_prompt: 'Plays spoken prompts on the device.',
  voice_disturb_mode: 'Mutes spoken prompts during do-not-disturb hours.',
  food_warn: 'Alerts when the food is running low.',
  indicator_light: 'The status light on the device.',
  feed_sound: 'Plays a sound when food is dispensed.',
  feed_picture: 'Takes a picture at each feed.',
  eat_video: 'Records a video while the pet eats.',
  clean_water_lack_light: 'Lights up when the clean water is low.',
  clean_water_empty_light: 'Lights up when the clean water is empty.',
  waste_water_full_light: 'Lights up when the waste water tank is full.',
  sand_type: 'The kind of litter in the box.',
  cleaning_delay: 'How long the device waits after a visit before it cleans.',
  cleaning_interval: 'How long to wait before cleaning again.',
  flow_mode: 'How the fountain moves the water.',
  voice_language: 'The language of the spoken prompts.',
  volume: 'How loud the device’s sounds are.',
  water_change_cycle: 'Days between draining and refilling.',
  flush_cycle: 'Days between draining and flushing.',
  water_change_time: 'The time of day it drains and refills.',
  flush_time: 'The time of day it drains and flushes.',
  // The media switches in the Media block, keyed by capability.
  fullVideo: 'Stops the device uploading the full recording.',
  eventImage: 'Stops the device uploading a snapshot for each event.',
  highLight: 'Stops the device uploading highlight clips.',
  dynamicVideo: 'Stops the device uploading motion clips.',
};

//: What a control says about the write it just made, keyed "<id>:<key>". This is the command receipt
//: (ADR-0008) and nothing else: `confirmed` is shown only when a report from the device showed the effect,
//: and a transport with no way to hear back stays at "Sent". The map outlives a repaint, so the line does
//: not vanish when the panel redraws; `watchReceipt` keeps it current.
const RECEIPTS = new Map();
const RECEIPT_TEXT = {
  requested: ['pending', 'Sending…'],
  queued: ['pending', 'Waiting for the device to ask for it'],
  sent: ['sent', 'Sent to the device'],
  acknowledged: ['sent', 'The device replied'],
  confirmed: ['ok', 'Confirmed by its report'],
  failed: ['fail', 'The device did not accept it'],
  rejected: ['fail', 'Refused before sending'],
  expired: ['fail', 'Dropped — it waited too long'],
  unknown: ['sent', 'Sent, no answer yet'],
};
const receiptKey = (id, key) => id + ':' + key;
function receiptHtml(id, key) {
  const r = RECEIPTS.get(receiptKey(id, key));
  const [kind, text] = (r && RECEIPT_TEXT[r.state]) || [];
  return `<span class="rcpt" data-rk="${esc(receiptKey(id, key))}"${kind ? ` data-s="${kind}"` : ' hidden'} role="status">${text ? esc(text) : ''}</span>`;
}
function paintReceipt(rk) {
  const r = RECEIPTS.get(rk);
  for (const el of document.querySelectorAll('.rcpt')) {
    if (el.dataset.rk !== rk) continue;
    const [kind, text] = (r && RECEIPT_TEXT[r.state]) || [];
    el.hidden = !text;
    if (kind) el.dataset.s = kind;
    else delete el.dataset.s;
    el.textContent = text || '';
  }
}
const RECEIPT_DONE = new Set(['confirmed', 'failed', 'rejected', 'expired']);
// Follow the receipt a write returned until it settles (or two minutes pass), repainting just its line.
// A confirmed one fades after a few seconds; a failed one stays until the next write, because that is the
// one worth noticing.
async function watchReceipt(id, key, response) {
  if (!response || !response.request_id) return;
  const rk = receiptKey(id, key);
  const mine = response.request_id;
  RECEIPTS.set(rk, { request_id: mine, state: response.state || 'sent' });
  paintReceipt(rk);
  for (let i = 0; i < 60; i++) {
    const cur = RECEIPTS.get(rk);
    if (!cur || cur.request_id !== mine) return; // a newer write took over
    if (RECEIPT_DONE.has(cur.state)) break;
    await new Promise(r => setTimeout(r, 2000));
    const got = await api('commands/' + encodeURIComponent(mine));
    const now = RECEIPTS.get(rk);
    if (!now || now.request_id !== mine) return;
    if (got && got.state) {
      now.state = got.state;
      paintReceipt(rk);
    }
  }
  const last = RECEIPTS.get(rk);
  if (last && last.request_id === mine && last.state === 'confirmed')
    setTimeout(() => {
      const again = RECEIPTS.get(rk);
      if (again && again.request_id === mine) {
        RECEIPTS.delete(rk);
        paintReceipt(rk);
      }
    }, 8000);
}

//: Values typed into a number control but not yet sent, keyed "<id>:<key>".
//
//: The panel repaints every few seconds from the device's own state, replacing
//: the whole body. `paintPanelBody` refuses to do that while something inside
//: has focus, which covers typing, but not the moment you look away: the input
//: is then rebuilt from the device's value and whatever you typed is gone. Held
//: here instead, so a repaint re-renders the edit rather than discarding it.
//
//: Since a BLE accessory stopped echoing writes (its ACK proves nothing, so
//: only its next status counts), a switch or select the user just moved lives
//: here too: the control shows the chosen value, marked dirty, until the device
//: itself reports it — or refuses it, and the control honestly falls back.
//
//: Cleared once the value is accepted, or when it matches the device again.
const PENDING_EDITS = new Map();
const editKey = (id, key) => id + ':' + key;

// Does the device's raw value already agree with the pending choice? A switch
// device value is 1/0/true/false, its pending payload is 'ON'/'OFF'; a select
// device value is the option's raw value, its pending payload is the label,
// so the label has to be mapped back through `option_values` to be compared.
function pendingMatchesDevice(pending, e) {
  if (String(pending) === String(e.value)) return true;
  if (e.component === 'select') {
    const options = (e.options || []).map(String);
    const values =
      e.option_values && e.option_values.length ? e.option_values : options.map((_, idx) => idx);
    const idx = options.indexOf(String(pending));
    return idx >= 0 && String(values[idx]) === String(e.value);
  }
  const on = e.value === 1 || e.value === true || e.value === '1';
  return String(pending).toUpperCase() === (on ? 'ON' : 'OFF');
}

onInput('entity-number', el => {
  const k = editKey(el.dataset.id, el.dataset.key);
  if (el.value === '' || el.value === String(el.dataset.deviceValue)) PENDING_EDITS.delete(k);
  else PENDING_EDITS.set(k, el.value);
  // Mark it visibly unsaved: a number that survives a repaint but has not been
  // sent would otherwise be indistinguishable from the device's own state.
  el.classList.toggle('dirty', PENDING_EDITS.has(k));
});

// Seconds since midnight -> HH:MM:SS, or '' for anything that is not a time of
// day. Empty rather than 00:00:00 on purpose: none of these settings is seeded,
// so before the device reports one there is no hour to show, and a zero would
// read as midnight.
function secondsToClock(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n < 0 || n >= 86400) return '';
  const p = x => String(Math.floor(x)).padStart(2, '0');
  return `${p(n / 3600)}:${p((n / 60) % 60)}:${p(n % 60)}`;
}

function controlRow(id, e, kind) {
  const k = kind ? ` data-kind="${esc(kind)}"` : '';
  const nm = esc(e.name) + (ENTITY_HELP[e.key] ? help(ENTITY_HELP[e.key]) : '');
  // A choice the user just made on a control that no longer echoes writes.
  // Shown until the device reports it (then dropped here, on the match), so
  // the control neither snaps back nor pretends the device already agreed.
  const pk = editKey(id, e.key);
  let pending = PENDING_EDITS.get(pk);
  if (pending !== undefined && pendingMatchesDevice(pending, e)) {
    PENDING_EDITS.delete(pk);
    pending = undefined;
  }
  if (e.component === 'switch') {
    const on =
      pending !== undefined
        ? String(pending).toUpperCase() === 'ON'
        : e.value === 1 || e.value === true || e.value === '1';
    return `<label class="ctrl"><span>${nm}</span>
      <span class="sw"><input type="checkbox" ${on ? 'checked' : ''} class="${pending !== undefined ? 'dirty' : ''}" data-change="set-entity-switch" data-id="${esc(id)}" data-key="${esc(e.key)}"${k}><span class="sl"></span></span></label>`;
  }
  if (e.component === 'number') {
    // The Set button finds its input by walking the DOM rather than by an id
    // built from the entity key — one less device-supplied string in markup.
    // The range is SHOWN, not just enforced by the input: a bare spinner gives
    // no clue what the maximum is, and typing past it silently does nothing.
    const range =
      e.min != null && e.max != null
        ? ` <span class="mut">(${esc(e.min)}–${esc(e.max)}${e.unit ? ' ' + esc(e.unit) : ''})</span>`
        : e.unit
          ? ` <span class="mut">(${esc(e.unit)})</span>`
          : '';
    const pending = PENDING_EDITS.get(editKey(id, e.key));
    const shown = pending !== undefined ? pending : (e.value ?? '');
    return `<label class="ctrl"><span>${nm}${range}</span>
      <span class="cn"><input type="number" class="${pending !== undefined ? 'dirty' : ''}" value="${esc(shown)}" min="${esc(e.min)}" max="${esc(e.max)}" step="${esc(e.step)}"
        data-input="entity-number" data-id="${esc(id)}" data-key="${esc(e.key)}" data-device-value="${esc(e.value ?? '')}">
      <button class="mini" data-action="set-entity-number" data-id="${esc(id)}" data-key="${esc(e.key)}"${k}>Set</button></span></label>`;
  }
  if (e.component === 'time') {
    // The device stores seconds since midnight; the control shows a clock. Same
    // conversion Home Assistant gets from ha/discovery.py::_time_value_template,
    // and the payload sent back is the same HH:MM:SS string an HA time entity
    // publishes — so both paths land on ha/commands.py::_coerce_time.
    const pending = PENDING_EDITS.get(editKey(id, e.key));
    const device = secondsToClock(e.value);
    const shown = pending !== undefined ? pending : device;
    // `step` in SECONDS, and a minute by default: every value these fields have
    // ever carried is minute-aligned (13:00, 12:00, 08:15), so a seconds
    // spinner offered a precision the schedule does not have.
    return `<label class="ctrl"><span>${nm}</span>
      <span class="cn"><input type="time" step="${esc(e.step || 60)}" class="${pending !== undefined ? 'dirty' : ''}" value="${esc(shown)}"
        data-input="entity-number" data-id="${esc(id)}" data-key="${esc(e.key)}" data-device-value="${esc(device)}">
      <button class="mini" data-action="set-entity-time" data-id="${esc(id)}" data-key="${esc(e.key)}"${k}>Set</button></span></label>`;
  }
  // select — device value maps to an option via option_values, or by bare
  // index when an entity declares none (ha/discovery.py::_select_value_template
  // does the same fallback server-side: `option_values or range(len(options))`).
  const values =
    e.option_values && e.option_values.length
      ? e.option_values
      : (e.options || []).map((_, idx) => idx);
  // A pending choice is the label itself; the device value has to be mapped.
  const sel =
    pending !== undefined
      ? (e.options || []).findIndex(o => String(o) === String(pending))
      : values.findIndex(v => String(v) === String(e.value));
  const opts = (e.options || [])
    .map((o, idx) => `<option ${idx === sel ? 'selected' : ''}>${esc(o)}</option>`)
    .join('');
  return `<label class="ctrl"><span>${nm}</span>
    <span class="cn"><select class="${pending !== undefined ? 'dirty' : ''}" data-change="set-entity-select" data-id="${esc(id)}" data-key="${esc(e.key)}"${k}>${opts}</select></span></label>`;
}

// A setting in the drawer: the name and what it does on the left, the control on the right, and under the
// control the receipt of the last write. The same switch, select, number and time as `controlRow`, laid out
// the way the concept's `.setrow` is.
function settingRow(id, e, kind, { desc, disabled = false, change = 'set-entity-switch' } = {}) {
  const key = e.key;
  const k = kind ? ` data-kind="${esc(kind)}"` : '';
  const dom = 'c-' + String(id).replace(/\W/g, '') + '-' + String(key).replace(/\W/g, '');
  const pk = editKey(id, key);
  let pending = PENDING_EDITS.get(pk);
  if (pending !== undefined && pendingMatchesDevice(pending, e)) {
    PENDING_EDITS.delete(pk);
    pending = undefined;
  }
  const dirty = pending !== undefined ? ' dirty' : '';
  const dis = disabled ? ' disabled' : '';
  let ctl;
  let hint = '';
  if (e.component === 'switch') {
    const on =
      pending !== undefined
        ? String(pending).toUpperCase() === 'ON'
        : e.value === 1 || e.value === true || e.value === '1';
    ctl = `<label class="sw"><input type="checkbox" id="${dom}" ${on ? 'checked' : ''}${dis} class="${dirty.trim()}" data-change="${esc(change)}" data-id="${esc(id)}" data-key="${esc(key)}"${k}><span class="sl"></span></label>`;
  } else if (e.component === 'number') {
    if (e.min != null && e.max != null)
      hint = `${esc(e.min)} to ${esc(e.max)}${e.unit ? ' ' + esc(e.unit) : ''}`;
    else if (e.unit) hint = esc(e.unit);
    const shown = pending !== undefined ? pending : (e.value ?? '');
    ctl = `<span class="cn"><input type="number" id="${dom}" class="inp-num${dirty}"${dis} value="${esc(shown)}" min="${esc(e.min)}" max="${esc(e.max)}" step="${esc(e.step)}"
        data-input="entity-number" data-id="${esc(id)}" data-key="${esc(key)}" data-device-value="${esc(e.value ?? '')}">
      <button type="button" class="act set-btn" data-action="set-entity-number" data-id="${esc(id)}" data-key="${esc(key)}"${k}>Set</button></span>`;
  } else if (e.component === 'time') {
    const device = secondsToClock(e.value);
    const shown = pending !== undefined ? pending : device;
    ctl = `<span class="cn"><input type="time" id="${dom}" step="${esc(e.step || 60)}" class="${dirty.trim()}"${dis} value="${esc(shown)}"
        data-input="entity-number" data-id="${esc(id)}" data-key="${esc(key)}" data-device-value="${esc(device)}">
      <button type="button" class="act set-btn" data-action="set-entity-time" data-id="${esc(id)}" data-key="${esc(key)}"${k}>Set</button></span>`;
  } else {
    const values =
      e.option_values && e.option_values.length
        ? e.option_values
        : (e.options || []).map((_, idx) => idx);
    const sel =
      pending !== undefined
        ? (e.options || []).findIndex(o => String(o) === String(pending))
        : values.findIndex(v => String(v) === String(e.value));
    const opts = (e.options || [])
      .map((o, idx) => `<option ${idx === sel ? 'selected' : ''}>${esc(o)}</option>`)
      .join('');
    ctl = `<span class="cn"><select id="${dom}" class="${dirty.trim()}"${dis} data-change="set-entity-select" data-id="${esc(id)}" data-key="${esc(key)}"${k}>${opts}</select></span>`;
  }
  const text = desc !== undefined ? desc : ENTITY_DESC[key] || '';
  const h = [text ? esc(text) : '', hint ? `<span class="mut">${hint}</span>` : '']
    .filter(Boolean)
    .join(' ');
  const help_ = ENTITY_HELP[key] ? help(ENTITY_HELP[key]) : '';
  return `<div class="setrow"><div class="od-fill"><label class="t" for="${dom}">${esc(e.name)}${help_}</label>${h ? `<div class="h">${h}</div>` : ''}</div>
    <div class="ctl">${ctl}${receiptHtml(id, key)}</div></div>`;
}

export {
  entityTable,
  controlRow,
  settingRow,
  PENDING_EDITS,
  editKey,
  ENTITY_DESC,
  watchReceipt,
  receiptHtml,
};
