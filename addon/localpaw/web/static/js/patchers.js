import { api, esc, toast, fmtBytes } from './core.js';
import { onAction } from './delegate.js';
import { statusBadge, settingsBanner, confirmDialog } from './settings-ui.js';

// ---------------- Patchers ----------------
// The design's page: a red risk banner, then one block per device in a grid. A device can carry several
// patchers here, so each is a section inside its device's block.
async function loadPatchers() {
  const ds = await api('devices');
  const v = document.getElementById('patchView');
  if (!ds.length) {
    v.innerHTML =
      '<div class="empty"><b>No devices connected</b><p class="mut">Connect a device first, then come back to apply patches.</p></div>';
    return;
  }
  const info = await Promise.all(ds.map(dev => api('devices/' + dev.id + '/patcher')));
  const head = dev =>
    `<div><div class="dname">${esc(dev.name)}</div><div class="xs muted">${esc(dev.type.toUpperCase())} · #${esc(dev.id)}</div></div>`;
  const cards = ds.map((dev, n) => {
    const p = info[n];
    if (!p.supported)
      return `<article class="card block pcard">${head(dev)}<p class="small muted">Patchers are only available for the Linux models (T5, T6, T7, D4H, D4SH, W7H). This device uses a different platform.</p></article>`;
    const ip = p.device_ip || '?';
    const noIp = !ip || ip === '?';
    const patchers = Object.entries(p.patchers || {})
      .map(([pid, pt]) => {
        // Real newlines in the description are rendered by `white-space:pre-line`; only the literal
        // two-character sequence "\n" becomes a <br>. Splitting first and escaping each piece keeps
        // that without ever un-escaping.
        const desc = String(pt.description ?? '')
          .split('\\n')
          .map(esc)
          .join('<br>');
        const badges = [
          pt.applied ? statusBadge('ok', 'Applied') : statusBadge('offline', 'Not applied'),
          pt.unavailable
            ? statusBadge('stale', pt.unavailable)
            : pt.greyed
              ? statusBadge('ok', 'MQTT connected')
              : '',
        ].join(' ');
        return `<section class="pat">
          <div class="pat-h"><b>${esc(pt.name)}</b><span class="cn">${badges}</span></div>
          <p class="small pat-d">${desc}</p>
          <p class="xs muted" title="Checked on the device before anything is written. The exact requirement is measured at apply time and is usually smaller.">Needs about ${esc(fmtBytes(pt.needs_bytes))} free on /system.</p>
          ${pt.needs_pubkey ? `<div class="field"><label class="mut">Public key</label><input type="text" class="ssh-pubkey" data-dev="${esc(dev.id)}" data-patcher="${esc(pid)}" placeholder="ssh-rsa AAAA... or ecdsa-sha2-..." value="${esc(pt.ssh_pubkey || '')}" aria-label="Public key"></div>` : ''}
          <div class="cn">
            <button type="button" class="act danger" ${pt.greyed || noIp ? 'disabled' : ''} data-action="apply-patch" data-id="${esc(dev.id)}" data-patcher="${esc(pid)}" data-name="${esc(pt.name)}">Run patcher</button>
            <button type="button" class="act ghost" data-action="remove-patch" data-id="${esc(dev.id)}" data-patcher="${esc(pid)}" data-name="${esc(pt.name)}">Remove</button>
          </div>
          <pre id="plog_${esc(dev.id)}_${esc(pid)}" style="display:none;margin-top:8px;font-size:11px;max-height:200px;overflow:auto"></pre>
        </section>`;
      })
      .join('');
    return `<article class="card block pcard">${head(dev)}${noIp ? `<p>${statusBadge('stale', 'Device IP unknown. Wait for a state report before patching.')}</p>` : ''}${patchers}</article>`;
  });
  v.innerHTML = `<div class="stack-5">
    ${settingsBanner('err', 'alert', '<b>Risk.</b> Patchers change a device’s firmware. An interrupted patch can leave it unusable and void its warranty. Use them only if the normal set-up methods do not work. Everything is written to the device’s writable /system partition; the read-only /app partition is never touched, and removing a patch just deletes those files and reboots the device back to stock.')}
    <div class="dgrid">${cards.join('')}</div>
  </div>`;
}
onAction('apply-patch', el =>
  applyPatch(Number(el.dataset.id), el.dataset.patcher, el.dataset.name),
);
onAction('remove-patch', el =>
  removePatch(Number(el.dataset.id), el.dataset.patcher, el.dataset.name),
);
async function applyPatch(id, patcher, name) {
  const ok = await confirmDialog({
    title: `Patch with “${name}”?`,
    body: '<p>This modifies the device firmware. Do not unplug the device while it runs.</p><p>Make sure you understand what it does before you go on.</p>',
    ok: 'Run patcher',
    danger: true,
  });
  if (!ok) return;
  const lg = document.getElementById('plog_' + id + '_' + patcher);
  if (lg) {
    lg.style.display = 'block';
    lg.textContent = 'Starting...\n';
  }
  toast('Applying ' + name + '...');
  const r = await api('devices/' + id + '/patcher', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      patcher,
      action: 'apply',
      pubkey:
        (document.querySelector(`.ssh-pubkey[data-patcher="${patcher}"][data-dev="${id}"]`) || {})
          .value || '',
    }),
  });
  if (!r.ok) {
    toast('Error: ' + (r.error || 'failed'));
    if (lg) lg.textContent += 'ERROR: ' + (r.error || 'failed') + '\n';
  }
}
async function removePatch(id, patcher, name) {
  const ok = await confirmDialog({
    title: `Remove “${name}”?`,
    body: '<p>The patch’s files are deleted from the device and it reboots back to stock firmware.</p>',
    ok: 'Remove patch',
    danger: true,
  });
  if (!ok) return;
  const lg = document.getElementById('plog_' + id + '_' + patcher);
  if (lg) {
    lg.style.display = 'block';
    lg.textContent = 'Removing...\n';
  }
  const r = await api('devices/' + id + '/patcher', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ patcher, action: 'remove' }),
  });
  if (!r.ok) {
    toast('Error: ' + (r.error || 'failed'));
  }
}

export { loadPatchers };
