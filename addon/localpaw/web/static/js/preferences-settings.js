import { api, esc, toast } from './core.js';
import { onChange, onAction } from './delegate.js';
import { block } from './devices.js';
import { setRow, statusBadge, confirmDialog } from './settings-ui.js';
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

let FEEDERS = [];

const grams = g => fmtQuantity(g, 'g', 2);

function calibrationRow(f) {
  const mine = f.grams_per_portion;
  const what = mine
    ? `${grams(mine)} per portion ${statusBadge('ok', 'Calibrated by you')}`
    : f.estimate
      ? `About ${grams(f.estimate)} per portion ${statusBadge('pending', `Estimate (${f.estimate_source})`)}`
      : `Shown in portions ${statusBadge('pending', 'Not calibrated')}`;
  const data = `data-brand="${esc(f.brand)}" data-id="${esc(f.id)}"`;
  return setRow(
    esc(f.name),
    what,
    `<span class="cal-btns">${mine ? `<button type="button" class="act ghost" data-action="cal-clear" ${data}>Remove</button>` : ''}<button type="button" class="act" data-action="cal-open" ${data}>${mine ? 'Recalibrate' : 'Calibrate'}</button></span>`,
  );
}

function calibrationBlock() {
  return block(
    'prefs',
    'Portion calibration',
    FEEDERS.length
      ? FEEDERS.map(calibrationRow).join('')
      : '<p class="sub">No feeders yet. A feeder appears here once it is connected.</p>',
    {
      sub: 'Feeders count in portions. Weigh what one drops and LocalPaw can show grams, labelled as yours. An estimate is only the manufacturer’s rough figure.',
    },
  );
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
  )}${calibrationBlock()}</div>`;
}

async function loadPreferences() {
  const [r, cal] = await Promise.all([
    api('preferences').catch(() => null),
    api('calibration').catch(() => null),
  ]);
  if (r && r.preferences) setPrefs(r.preferences);
  FEEDERS = cal && Array.isArray(cal.feeders) ? cal.feeders : [];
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

// The three-weighing dialog (the concept's): zero a bowl, let the feeder drop ONE portion into it, write the weight
// down, three times. The average is stored, always in grams, and labelled as the owner's own measurement.
let calDlg;
const MIN_G = 0.5;
const MAX_G = 250;

function calibrate(feeder) {
  return new Promise(resolve => {
    calDlg?.remove();
    const d = (calDlg = document.createElement('dialog'));
    d.className = 'cdlg cal';
    d.setAttribute('aria-labelledby', 'calT');
    let step = 0;
    let saved = null;
    const w = ['', '', ''];
    const valid = v => Number(v) >= MIN_G && Number(v) <= MAX_G;
    const avg = () => Math.round((w.reduce((a, b) => a + Number(b), 0) / 3) * 10) / 10;
    const paintStep = () => {
      const body =
        step === 0
          ? `<ol class="cal-steps"><li>Put an empty bowl on a kitchen scale and zero it.</li><li>Ask <b>${esc(feeder.name)}</b> to dispense <b>one portion</b> into the bowl.</li><li>Write down the weight in grams. Repeat three times.</li></ol><p class="sub">Three weighings smooth out small differences between drops. Weigh in grams, whatever units the panel shows.</p>`
          : step === 1
            ? `<div class="cal-grid">${[0, 1, 2]
                .map(
                  i =>
                    `<label class="cal-field">Weighing ${i + 1} (g)<input type="number" inputmode="decimal" step="0.1" min="${MIN_G}" max="${MAX_G}" value="${esc(w[i])}" data-i="${i}" aria-describedby="calE${i}"><span class="cal-err" id="calE${i}" role="alert" hidden>A weight in grams, from ${MIN_G} to ${MAX_G}.</span></label>`,
                )
                .join('')}</div>`
            : `<dl class="kvs"><div><dt>Grams per portion</dt><dd>${avg()} g</dd></div></dl><p class="sub">Average of ${w.map(Number).join(', ')} g. It will be labelled <b>calibrated by you</b>.</p>`;
      d.innerHTML = `<div class="cdlg-h"><h2 id="calT">Calibrate ${esc(feeder.name)}</h2></div>
        <div class="cdlg-b"><p class="eyebrow">Step ${step + 1} of 3</p>${body}</div>
        <div class="cdlg-f">${step ? '<button type="button" class="act ghost" data-v="back">Back</button>' : '<button type="button" class="act ghost" data-v="cancel">Cancel</button>'}
          <button type="button" class="act primary" data-v="next">${step === 2 ? 'Save calibration' : 'Next'}</button></div>`;
      const first = d.querySelector('input') || d.querySelector('[data-v="next"]');
      first.focus();
    };
    d.addEventListener('input', e => {
      const i = e.target.dataset.i;
      if (i === undefined) return;
      w[i] = e.target.value;
      // Fixing a value clears its complaint straight away, not at the next press of Next.
      if (valid(w[i])) {
        e.target.removeAttribute('aria-invalid');
        d.querySelector(`#calE${i}`).hidden = true;
      }
    });
    d.addEventListener('click', async e => {
      if (e.target === d) return d.close();
      const b = e.target.closest('[data-v]');
      if (!b) return;
      if (b.dataset.v === 'cancel') return d.close();
      if (b.dataset.v === 'back') {
        step--;
        return paintStep();
      }
      if (step === 1) {
        let bad = null;
        w.forEach((v, i) => {
          const input = d.querySelector(`input[data-i="${i}"]`);
          const err = d.querySelector(`#calE${i}`);
          const ok = valid(v);
          err.hidden = ok;
          if (ok) input.removeAttribute('aria-invalid');
          else {
            input.setAttribute('aria-invalid', 'true');
            bad = bad || input;
          }
        });
        if (bad) return bad.focus();
      }
      if (step < 2) {
        step++;
        return paintStep();
      }
      b.disabled = true;
      const r = await api('calibration', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ brand: feeder.brand, id: feeder.id, grams_per_portion: avg() }),
      });
      if (r.error) {
        toast('Error: ' + r.error);
        b.disabled = false;
        return;
      }
      saved = avg();
      d.close();
    });
    d.addEventListener('close', () => {
      d.remove();
      resolve(saved);
    });
    document.body.appendChild(d);
    paintStep();
    d.showModal();
  });
}

const feederOf = el => FEEDERS.find(f => f.brand === el.dataset.brand && f.id === el.dataset.id);

onAction('cal-open', async el => {
  const f = feederOf(el);
  if (f && (await calibrate(f)) !== null) {
    toast('Calibration saved');
    loadPreferences();
  }
});

onAction('cal-clear', async el => {
  const f = feederOf(el);
  if (!f) return;
  const ok = await confirmDialog({
    title: 'Remove calibration?',
    body: `<p><b>${esc(f.name)}</b> goes back to showing portions${f.estimate ? ` (with the manufacturer’s estimate of about ${grams(f.estimate)} per portion)` : ''}. The feeder itself is not changed.</p>`,
    ok: 'Remove',
    danger: true,
  });
  if (!ok) return;
  const r = await api('calibration', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ brand: f.brand, id: f.id, grams_per_portion: null }),
  });
  if (r.error) toast('Error: ' + r.error);
  else toast('Calibration removed');
  loadPreferences();
});

export { loadPreferences };
