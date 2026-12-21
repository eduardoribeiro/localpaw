import { outlineIcon } from './icons.js';
import { block } from './devices.js';
import { setRow, statusBadge, settingsBanner, confirmDialog } from './settings-ui.js';
import { BASE, api, esc, toast, fmtBytes } from './core.js';
import { onAction } from './delegate.js';

// ---------------- Capture ----------------
async function loadCapture() {
  const [c, info] = await Promise.all([api('capture'), api('info')]);
  const v = document.getElementById('capView');
  const writable = !!info.settings_writable;
  const total = c.files.reduce((n, f) => n + f.size, 0);
  const sw = `<span class="sw"><input type="checkbox" ${c.enabled ? 'checked' : ''} ${writable ? '' : 'disabled'} aria-label="Record device traffic to files" data-change="toggle-capture"><span class="sl"></span></span>`;
  const status = c.enabled ? statusBadge('pending', 'Recording') : statusBadge('offline', 'Off');
  const files = c.files.length
    ? `<ul class="rtl">${c.files
        .map(
          f => `<li>${outlineIcon('file')}<div class="od-fill"><a class="mono" data-action="view-capture" data-name="${esc(f.name)}">${esc(f.name)}</a>
        <div class="xs muted">${esc(f.lines)} lines · ${esc(fmtBytes(f.size))}</div></div>
        <a class="act ghost sm" href="${esc(BASE + 'api/capture/' + encodeURIComponent(f.name) + '/download')}">Download</a>
        <button type="button" class="act ghost sm danger-link" data-action="delete-capture" data-name="${esc(f.name)}" data-size="${esc(f.size)}">Delete</button></li>`,
        )
        .join('')}</ul>
      <p class="sub" style="margin-top:12px">Nothing prunes these: a capture is deliberate, so it is kept until you delete it. ${esc(fmtBytes(total))} in <code>${esc(c.dir)}</code>.</p>
      <div id="capBody"></div>`
    : `<p class="muted">${c.enabled ? 'No files yet — traffic appears once a device talks to this app.' : 'No capture files.'}</p>`;
  v.innerHTML = `<div class="stack-5">
    ${block(
      'diag',
      'Capture mode',
      `${setRow('Record device traffic to files', 'Writes every message to a capture file so a developer can study a new model. Applies at once, no restart.', sw)}
       ${settingsBanner('warn', 'alert', '<b>Every capture is sensitive.</b> The files are a verbatim recording of what your device said and was told. Expect your Wi-Fi name, LAN addresses, the device serial and its signing secret in any of them, and in proxy captures your account credentials. Read one before you send it anywhere.')}
       <div class="blk-foot" style="justify-content:flex-start;gap:8px"><span class="muted">Status</span>${status}${writable ? '' : '<span class="muted">Read-only: running outside Home Assistant.</span>'}</div>`,
    )}
    ${block('diag', 'Capture files', files)}
  </div>`;
}
onAction('delete-capture', el => deleteCapture(el.dataset.name, Number(el.dataset.size)));
async function deleteCapture(name, size) {
  // Irreversible and there is no second copy — a capture is usually the only
  // record of whatever it was recorded to investigate.
  const ok = await confirmDialog({
    title: `Delete ${name}?`,
    body: `<p>${esc(fmtBytes(size))} will be removed. This cannot be undone.</p>`,
    ok: 'Delete',
    danger: true,
  });
  if (!ok) return;
  const r = await api('capture/' + encodeURIComponent(name), { method: 'DELETE' });
  toast(r.ok ? 'Deleted ' + name : 'Error: ' + (r.error || 'failed'));
  // Clear the viewer if it was showing the file that just went away.
  const body = document.getElementById('capBody');
  if (body && body.textContent.includes(name)) body.innerHTML = '';
  loadCapture();
}
onAction('view-capture', el => viewCapture(el.dataset.name));
async function viewCapture(name) {
  // The name is a directory entry, so it can hold anything a filesystem allows —
  // percent-encode it rather than pasting it straight into the request path.
  const r = await api('capture/' + encodeURIComponent(name) + '?limit=60');
  document.getElementById('capBody').innerHTML =
    '<b>' +
    esc(name) +
    '</b> <span class="mut">(last ' +
    r.records.length +
    ' of ' +
    r.total +
    ')</span><pre>' +
    esc(r.records.map(x => JSON.stringify(x, null, 1)).join('\n')) +
    '</pre>';
}

export { loadCapture };
