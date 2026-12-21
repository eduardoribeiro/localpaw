import { api, esc, deviceLabeler } from './core.js';
import { onChange } from './delegate.js';

let initialized = false;
const $ = id => document.getElementById(id);

async function initialize() {
  if (initialized) return;
  const result = $('feedingHistoryResult');
  const devices = await api('devices');
  if (!Array.isArray(devices)) {
    result.textContent = 'Could not load feeders: ' + (devices.error || 'unknown error');
    return;
  }
  const feeders = devices.filter(d => String(d.type).toLowerCase() === 'd4s');
  const label = deviceLabeler(devices);
  $('historyDevice').innerHTML = feeders
    .map(d => `<option value="${esc(d.id)}">${esc(label(d))}</option>`)
    .join('');
  $('feedingHistoryTools').hidden = !feeders.length;
  if (!feeders.length) {
    result.innerHTML = '<p class="hs-note">No D4S feeder is registered.</p>';
    return;
  }
  initialized = true;
  await loadFeeding();
}

// 1.0 portions reads "1"; 0.5 stays "0.5".
const num = v => String(Math.round(v * 100) / 100);
const quantity = v => (v == null ? 'Unknown' : esc(num(v)));

// The date range is the History page's own From and To: one range for everything on the page.
async function loadFeeding() {
  if (!initialized) return initialize();
  const result = $('feedingHistoryResult');
  const params = new URLSearchParams({
    device: $('historyDevice').value,
    start: $('deviceHistoryStart').value,
    end: $('deviceHistoryEnd').value,
    group: $('historyGroup').value,
  });
  const history = await api('feeding-history?' + params);
  if (history.error) {
    result.textContent = history.error;
    return;
  }
  if (!history.periods.length) {
    result.innerHTML =
      '<p class="hs-note">No feeding completions were recorded for this period. Missing history is not proof of no feeds.</p>';
    return;
  }
  const portions = p =>
    p.hopper1_portions == null && p.hopper2_portions == null
      ? null
      : (p.hopper1_portions || 0) + (p.hopper2_portions || 0);
  const totals = history.periods.map(portions);
  const max = Math.max(1, ...totals.filter(v => v != null));
  result.innerHTML = `<p class="hs-note">Coverage is unknown; older or offline events may be missing. Manual feeds require a matching locally issued command ID.</p>
    <div class="hs-tw"><table class="hs-tbl"><thead><tr><th>Period</th><th>Portions</th><th class="hs-chart"><span class="sr">Chart</span></th><th>Dispenses</th><th>Hopper 1</th><th>Hopper 2</th><th>Manual</th><th>Origin unknown</th></tr></thead><tbody>${history.periods
      .map((p, i) => {
        const t = totals[i];
        return `<tr><td>${esc(p.period)}</td><td class="hs-nowrap">${t == null ? 'Unknown' : esc(num(t))}</td><td class="hs-chart"><div class="hs-bar" role="img" aria-label="${t == null ? 'unknown' : esc(num(t)) + ' portions'}"><i style="width:${t == null ? 0 : Math.round((t / max) * 100)}%"></i></div></td><td>${esc(p.dispenses)}</td><td>${quantity(p.hopper1_portions)}</td><td>${quantity(p.hopper2_portions)}</td><td>${esc(p.origin_manual)}</td><td>${esc(p.origin_unknown)}</td></tr>`;
      })
      .join('')}</tbody></table></div>`;
}

onChange('fh-filter', () => loadFeeding());

export { initialize as initFeedingHistory, loadFeeding };
