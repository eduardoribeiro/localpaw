import { esc } from './core.js';
import { outlineIcon } from './icons.js';

// The pieces every Settings section is built from, so a section only says WHAT it holds (the concept's
// settings.js): a row is the name and one sentence on the left and its control on the right; blocks fold
// (`block` in devices.js); a confirm is one dialog, not the browser's.

/** One setting: title, a sentence under it, the control at the right, and what came of the last write. */
export const setRow = (title, hint, control, extra = '') =>
  `<div class="setrow"><div class="od-fill"><div class="t">${title}</div>${hint ? `<div class="h">${hint}</div>` : ''}</div><div class="ctl">${control}${extra}</div></div>`;

/** A switch bound to the shared `save-setting` handler (setup.js). */
export const settingSwitch = (key, on, writable, label) =>
  `<span class="sw"><input type="checkbox" ${on ? 'checked' : ''} ${writable ? '' : 'disabled'} aria-label="${esc(label)}" data-change="save-setting" data-key="${esc(key)}"><span class="sl"></span></span>`;

/** The concept's status badge: ok, stale (amber), pending, offline or failed. */
export const statusBadge = (kind, text) =>
  `<span class="sbadge" data-k="${kind}"><span class="dot"></span>${esc(text)}</span>`;

/** A table in the concept's frame. `head` is a list of column names, `rows` a list of ready-made <tr>s. */
export const settingsTable = (head, rows) =>
  `<div class="tbl-wrap"><table class="tbl"><thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;

/** A banner: warn, err, info or exp, an icon, and markup for its text. */
export const settingsBanner = (kind, iconName, html) =>
  `<div class="banner" data-k="${kind}">${outlineIcon(iconName)}<div>${html}</div></div>`;

let dlg;
/**
 * Ask before something that is hard to undo. Resolves true on the confirm button, false on Cancel, Esc or
 * the backdrop. `danger` makes the button red.
 */
export function confirmDialog({ title, body, ok = 'Confirm', danger = false }) {
  return new Promise(resolve => {
    dlg?.remove();
    dlg = document.createElement('dialog');
    dlg.className = 'cdlg';
    dlg.setAttribute('aria-labelledby', 'cdlgT');
    dlg.innerHTML = `<div class="cdlg-h"><h2 id="cdlgT">${esc(title)}</h2></div>
      <div class="cdlg-b">${body}</div>
      <div class="cdlg-f"><button type="button" class="act ghost" data-v="0">Cancel</button>
        <button type="button" class="act${danger ? ' danger' : ' primary'}" data-v="1">${esc(ok)}</button></div>`;
    let answer = false;
    dlg.addEventListener('click', e => {
      const b = e.target.closest('[data-v]');
      if (b) {
        answer = b.dataset.v === '1';
        dlg.close();
      } else if (e.target === dlg) dlg.close();
    });
    dlg.addEventListener('close', () => {
      dlg.remove();
      resolve(answer);
    });
    document.body.appendChild(dlg);
    dlg.showModal();
    dlg.querySelector('[data-v="0"]').focus();
  });
}
