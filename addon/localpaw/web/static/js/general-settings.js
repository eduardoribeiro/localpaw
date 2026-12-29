import { api, esc, toast } from './core.js';
import { onChange, onAction } from './delegate.js';
import { block } from './devices.js';
import { setRow, statusBadge } from './settings-ui.js';

// Settings -> General (LPW-232): the add-on's own options that can be changed from here. Each applies at once
// and is kept across restarts; Reset goes back to what the add-on's configuration says. Network ports and the
// panel sign-in stay in the add-on's configuration in Home Assistant (a port mapping is the Supervisor's to
// change, and a wrong sign-in change could lock the panel).

const LEVELS = [
  ['DEBUG', 'Debug (very detailed)'],
  ['INFO', 'Info (normal)'],
  ['WARNING', 'Warning'],
  ['ERROR', 'Error'],
];

let G = {};

const where = g =>
  g.saved ? statusBadge('ok', 'Set here') : statusBadge('offline', 'From the add-on option');

const resetBtn = (key, g) =>
  g.saved
    ? `<button type="button" class="act ghost" data-action="gen-reset" data-key="${esc(key)}">Reset</button>`
    : '';

function paint() {
  const el = document.getElementById('generalView');
  if (!el) return;
  const lv = G.log_level || { value: 'INFO', option: 'INFO', saved: false };
  const ot = G.offline_timeout || { value: 180, option: 180, saved: false };
  const level = String(lv.value).toUpperCase();
  el.innerHTML = `<div class="stack-5">${block(
    'general',
    'Logging',
    setRow(
      'Log level',
      `How much LocalPaw writes to its log. Debug is very detailed and fills the log quickly, so use it only while investigating. ${where(lv)} The add-on option says ${esc(String(lv.option).toUpperCase())}.`,
      `<span class="cal-btns">${resetBtn('log_level', lv)}<select aria-label="Log level" data-change="gen-level">${LEVELS.map(
        ([v, label]) =>
          `<option value="${esc(v)}" ${v === level ? 'selected' : ''}>${esc(label)}</option>`,
      ).join('')}</select></span>`,
    ),
    { sub: 'Applies at once, with no restart, and is kept when LocalPaw restarts.' },
  )}${block(
    'general',
    'Devices',
    setRow(
      'Offline timeout',
      `Seconds without contact before a device is shown as unavailable, from 30 to 3600. ${where(ot)} The add-on option says ${esc(String(ot.option))}.`,
      `<span class="cal-btns">${resetBtn('offline_timeout', ot)}<input type="number" id="genTimeout" aria-label="Offline timeout in seconds" min="30" max="3600" step="10" value="${esc(String(ot.value))}" inputmode="numeric"><button type="button" class="act" data-action="gen-save-timeout">Save</button></span>`,
    ),
    { sub: 'Applies at the next check, within half a minute, and is kept when LocalPaw restarts.' },
  )}<p class="sub">Network ports and the panel sign-in are set in the add-on's configuration in Home Assistant.</p></div>`;
}

export async function loadGeneral() {
  const r = await api('settings').catch(() => null);
  G = (r && r.general) || {};
  paint();
}

async function save(body, done) {
  const r = await api('settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (r.error) {
    toast('Error: ' + r.error);
    loadGeneral();
    return;
  }
  G = r.general || G;
  toast(done);
  paint();
}

onChange('gen-level', el => save({ log_level: el.value }, 'Saved. The new log level applies now.'));
onAction('gen-save-timeout', () => {
  const n = Number(document.getElementById('genTimeout')?.value);
  if (!Number.isInteger(n) || n < 30 || n > 3600) {
    toast('Enter a whole number of seconds from 30 to 3600.');
    return;
  }
  save({ offline_timeout: n }, 'Saved. The new timeout applies at the next check.');
});
onAction('gen-reset', el => save({ reset: [el.dataset.key] }, 'Back to the add-on option.'));
