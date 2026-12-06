// Light, dark, or follow the system. The stylesheet follows `prefers-color-scheme`
// on its own; this only adds a manual override, remembered in this browser.
import { onAction } from './delegate.js';

const KEY = 'localpaw-theme';
function apply(t) {
  if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t;
  else delete document.documentElement.dataset.theme;
}
try {
  apply(localStorage.getItem(KEY));
} catch (_) {}

onAction('toggle-theme', () => {
  const root = document.documentElement;
  const dark = root.dataset.theme
    ? root.dataset.theme === 'dark'
    : matchMedia('(prefers-color-scheme: dark)').matches;
  const next = dark ? 'light' : 'dark';
  apply(next);
  try {
    localStorage.setItem(KEY, next);
  } catch (_) {}
});
