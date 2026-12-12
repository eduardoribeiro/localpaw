// Light, dark, or follow the system. The stylesheet follows `prefers-color-scheme`
// on its own; this only adds a manual override, remembered in this browser.
// The button shows the theme it switches TO, as the concept does: a sun in dark, a moon in light.
import { onAction } from './delegate.js';
import { icon } from './icons.js';

const KEY = 'localpaw-theme';
// Guarded: a browser without matchMedia (or the test harness) must still load the panel.
const SYSTEM_DARK =
  typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: dark)') : null;
const isDark = () => {
  const t = document.documentElement.dataset.theme;
  return t ? t === 'dark' : !!(SYSTEM_DARK && SYSTEM_DARK.matches);
};
function paintButton() {
  const b = document.getElementById('themeBtn');
  if (!b) return;
  const dark = isDark();
  b.innerHTML = icon(dark ? 'sun' : 'moon');
  b.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
  b.title = b.getAttribute('aria-label');
}
function apply(t) {
  if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t;
  else delete document.documentElement.dataset.theme;
  paintButton();
}
try {
  apply(localStorage.getItem(KEY));
} catch (_) {
  paintButton();
}
// Following the system: the icon follows it too.
if (SYSTEM_DARK && SYSTEM_DARK.addEventListener)
  SYSTEM_DARK.addEventListener('change', paintButton);

onAction('toggle-theme', () => {
  const next = isDark() ? 'light' : 'dark';
  apply(next);
  try {
    localStorage.setItem(KEY, next);
  } catch (_) {}
});
