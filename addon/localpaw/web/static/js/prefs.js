// Display preferences (ADR-0017, LPW-155): measurement system, time format and language. They change how the
// panel SHOWS a value and are never sent to a device. `auto` is resolved here, from the browser; the server
// only stores the choice. This module imports nothing, so any panel module can use it without a cycle.

let P = { units: 'auto', time_format: 'auto', language: 'auto' };
const listeners = [];

export const getPrefs = () => P;
export function setPrefs(next) {
  P = { ...P, ...next };
  applyClockWidth();
  listeners.forEach(fn => fn(P));
}
/** Run `fn` whenever the preferences change (the Preferences page uses this to repaint its preview). */
export const onPrefs = fn => listeners.push(fn);

// ---- measurement system -----------------------------------------------------------------------------
// The same factors as `localpaw/utils/units.py`; tests/test_preferences.py fails if they drift apart.
export const G_PER_OZ = 28.349523125;
export const G_PER_LB = 453.59237;
export const ML_PER_FLOZ = 29.5735295625;

// Regions that use imperial units day to day. Used only to resolve `auto`.
const IMPERIAL_REGIONS = new Set(['US', 'LR', 'MM']);
export function autoUnits() {
  try {
    const region = new Intl.Locale(navigator.language || 'en').maximize().region;
    return IMPERIAL_REGIONS.has(region) ? 'imperial' : 'metric';
  } catch (_) {
    return 'metric';
  }
}
export const units = () => (P.units === 'auto' ? autoUnits() : P.units);

/** `value` in `unit`, as it should be shown: `{ value, unit }`. Metric leaves it alone. */
export function convertUnit(value, unit) {
  const n = Number(value);
  if (units() !== 'imperial' || !Number.isFinite(n)) return { value, unit };
  switch (unit) {
    case 'g':
      return { value: n / G_PER_OZ, unit: 'oz' };
    case 'kg':
      return { value: (n * 1000) / G_PER_LB, unit: 'lb' };
    case 'ml':
      return { value: n / ML_PER_FLOZ, unit: 'fl oz' };
    case 'L':
      return { value: (n * 1000) / ML_PER_FLOZ, unit: 'fl oz' };
    case '°C':
    case 'C':
      return { value: (n * 9) / 5 + 32, unit: '°F' };
    default:
      return { value, unit };
  }
}
/** A number and its unit as text, rounded for reading: "4.2 kg" or "9.3 lb". */
export function fmtQuantity(value, unit, digits = 1) {
  const c = convertUnit(value, unit);
  const n = Number(c.value);
  const shown = Number.isFinite(n)
    ? String(Math.round(n * 10 ** digits) / 10 ** digits)
    : String(c.value);
  return c.unit ? `${shown} ${c.unit}` : shown;
}

// ---- time format ------------------------------------------------------------------------------------
export function autoTwelve() {
  try {
    return !!new Intl.DateTimeFormat(undefined, { timeStyle: 'short' }).resolvedOptions().hour12;
  } catch (_) {
    return /[AaPp]\.?[Mm]/.test(new Date(2020, 0, 1, 13, 0, 0).toLocaleTimeString());
  }
}
export const twelveHour = () =>
  P.time_format === '12' ? true : P.time_format === '24' ? false : autoTwelve();
// `undefined` leaves the viewer's locale in charge, which is what `auto` means.
const hour12 = () => (P.time_format === '12' ? true : P.time_format === '24' ? false : undefined);

/** A time of day from epoch seconds. `seconds` adds them. */
export function fmtClock(ts, { seconds = false } = {}) {
  if (!ts) return '';
  const o = { hour: 'numeric', minute: '2-digit', hour12: hour12() };
  if (seconds) o.second = '2-digit';
  return new Date(ts * 1000).toLocaleTimeString(undefined, o);
}
/** A date and time from epoch seconds. */
export function fmtWhen(ts) {
  if (ts == null || ts === '') return '';
  return new Date(ts * 1000).toLocaleString(undefined, { hour12: hour12() });
}

// The timeline's time column is a FIXED grid track: "13:23" and "1:23 PM" cannot share one width. The CSS
// default suits a 24-hour clock; a 12-hour one gets the wider track. Re-run whenever the preference changes.
function applyClockWidth() {
  if (typeof document === 'undefined' || !document.documentElement) return;
  const s = document.documentElement.style;
  if (twelveHour()) {
    s.setProperty('--tl-time-w', '88px');
    s.setProperty('--tl-time-w-sm', '72px');
  } else {
    s.removeProperty('--tl-time-w');
    s.removeProperty('--tl-time-w-sm');
  }
}
applyClockWidth();
