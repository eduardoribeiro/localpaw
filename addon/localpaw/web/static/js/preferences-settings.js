import { api, esc, toast } from './core.js';
import { onChange } from './delegate.js';
import { block } from './devices.js';
import { setRow } from './settings-ui.js';
import { setPrefs, getPrefs, autoUnits, autoTwelve, fmtClock, fmtQuantity } from './prefs.js';

// Settings -> Preferences (ADR-0017, LPW-155): how LocalPaw SHOWS units, times and language. Nothing here is
// sent to a device. "Automatic" is worked out from this browser today; reading Home Assistant's own values
// needs one check on a real instance first (ADR-0017, open questions).

const unitsName = s => (s === 'imperial' ? 'Imperial (oz, fl oz, °F)' : 'Metric (g, ml, °C)');
const clockName = twelve => (twelve ? '12-hour (6:00 PM)' : '24-hour (18:00)');

const select = (key, value, options) =>
  `<select aria-label="${esc(key)}" data-change="pref-set" data-key="${esc(key)}">${options
    .map(
      ([v, label]) =>
        `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(label)}</option>`,
    )
    .join('')}</select>`;

function preview() {
  const now = Math.floor(Date.now() / 1000);
  const tile = (k, v) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`;
  return `<dl class="kvs" id="prefPreview">${tile('Time', fmtClock(now, { seconds: true }))}${tile(
    'Weight',
    fmtQuantity(4.2, 'kg'),
  )}${tile('Water', fmtQuantity(250, 'ml', 0))}${tile('Temperature', fmtQuantity(21, '°C', 0))}</dl>`;
}

function paint() {
  const el = document.getElementById('prefView');
  if (!el) return;
  const p = getPrefs();
  el.innerHTML = `<div class="stack-5">${block(
    'prefs',
    'Display',
    `${setRow(
      'Measurement system',
      'Water, weight and temperature in the panel and in exports. Home Assistant shows entities in its own units.',
      select('units', p.units, [
        ['auto', `Automatic (from your browser): ${unitsName(autoUnits())}`],
        ['metric', unitsName('metric')],
        ['imperial', unitsName('imperial')],
      ]),
    )}${setRow(
      'Time format',
      'How times of day are written.',
      select('time_format', p.time_format, [
        ['auto', `Automatic (from your browser): ${clockName(autoTwelve())}`],
        ['12', clockName(true)],
        ['24', clockName(false)],
      ]),
    )}${setRow(
      'Language',
      'More languages appear here once they are translated.',
      select('language', p.language, [
        ['auto', 'Automatic (from your browser): English'],
        ['en', 'English'],
      ]),
    )}<p class="sub" style="margin-top:14px">Preview</p>${preview()}`,
    {
      sub: 'These only change how LocalPaw shows a value. Nothing here is sent to a device, and no entity changes.',
    },
  )}</div>`;
}

async function loadPreferences() {
  const r = await api('preferences').catch(() => null);
  if (r && r.preferences) setPrefs(r.preferences);
  paint();
}

/** Fetch the stored preferences once at start-up, so the first screen already uses them. */
export async function initPreferences() {
  const r = await api('preferences').catch(() => null);
  if (r && r.preferences) setPrefs(r.preferences);
}

onChange('pref-set', async el => {
  const r = await api('preferences', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ [el.dataset.key]: el.value }),
  });
  if (r.error) {
    toast('Error: ' + r.error);
    loadPreferences();
    return;
  }
  setPrefs(r.preferences);
  toast('Saved');
  paint();
});

export { loadPreferences };
