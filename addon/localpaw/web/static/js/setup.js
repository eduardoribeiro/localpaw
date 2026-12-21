import { api, esc, toast } from './core.js';
import { onAction, onChange } from './delegate.js';
import { help } from './help.js';
import { loadCapture } from './capture.js';
import { block } from './devices.js';
import { setRow, statusBadge, settingsTable, confirmDialog } from './settings-ui.js';

// ---------------- Setup ----------------
// Categories with BOTH a size and an age cap, in display order. This is the
// single source for the retention table and for saveRetention — they were two
// hardcoded lists, so a category added to one rendered an input that silently
// never saved.
//
// `rawUpload` ("Staged uploads") is deliberately NOT here. Staged files are
// deleted twice over without anyone asking: inline by the media pipeline the
// moment an upload is filed, and by the sweeper for orphans whose metadata
// never arrived — with a code-level one-hour floor a panel edit cannot lower.
// It was a setting for a failure mode nobody can observe, over a dot-directory
// no screen in this app can browse. The server-side default stays.
//
// `wasteCheck` and `healthPic` ARE here now: both are photo galleries the
// Timeline renders, so they are the categories most likely to be the ones
// filling a disk, and they had no control at all while two internal caches did.
const RETENTION_LABELS = {
  fullVideo: 'Recordings',
  eventImage: 'Snapshots',
  highLight: 'Highlights',
  dynamicVideo: 'Motion Clips',
  cloudDouble: 'Timelapses',
  wasteCheck: 'Waste photos',
  healthPic: 'Health photos',
  deviceLog: 'Device logs',
  thumbnail: 'Thumbnail cache',
};
function numOrNull(id) {
  const v = document.getElementById(id).value;
  return v === '' ? null : Number(v);
}
onAction('save-retention', () => saveRetention());
async function saveRetention() {
  const body = {};
  for (const k of Object.keys(RETENTION_LABELS))
    body[k] = { max_mb: numOrNull('ret_' + k + '_mb'), max_days: numOrNull('ret_' + k + '_days') };
  // Age-only categories: rows of their own rather than RETENTION_LABELS
  // entries, which carry a size cap these two do not have.
  body.events = { max_days: numOrNull('ret_events_days') };
  body.history = { max_days: numOrNull('ret_history_days') };
  body.blocked = { max_days: numOrNull('ret_blocked_days') };
  const r = await api('retention', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  toast(r.ok ? 'Retention saved' : 'Error: ' + (r.error || 'failed'));
}

// The proxy guards stay VISIBLE but disabled while proxy mode is off: hiding
// "RCE guard is on" would be worse than showing it inactive. The upstream
// picker and the blocked-attempts table are hidden outright — they say nothing
// at all when nothing is being forwarded.
const CUSTOM_UPSTREAM = '__custom__';

// Settings sections served from this module. The left-hand menu (nav.js) picks one; every save
// re-renders whichever one is showing.
let SECTION = 'connection';
async function loadSetup(section) {
  if (section) SECTION = section;
  const i = await api('info');
  // No `api('devices')` here: this tab used to repeat the Devices tab's own
  // table verbatim from the same array. `api('info')` already carries the
  // device count, which is the only thing Setup actually needs to say.
  const ret = await api('retention');
  const pl = await api('petlibro/proxy').catch(() => ({ enabled: false }));
  const st = SECTION === 'storage' ? await api('storage').catch(() => ({})) : {};
  const v = document.getElementById('setupView');
  const s = i.settings || {};
  const w = i.settings_writable;
  const rd = ret.retention || {};
  const on = s.proxy_mode;
  const sw = (key, val, enabled) =>
    `<span class="sw"><input type="checkbox" ${val ? 'checked' : ''} ${w && enabled !== false ? '' : 'disabled'} data-change="save-setting" data-key="${esc(key)}"><span class="sl"></span></span>`;
  // A guard row that greys out with proxy mode, rather than disappearing.
  const guard = (key, val, title, hint) =>
    `<label class="ctrl${on ? '' : ' disabled'}"><span>${title}<br><span class="mut" style="font-size:11px">${hint}</span></span>${sw(key, val, on)}</label>`;

  // An empty setting means the server's default, which it flags for us — the
  // picker must not have to guess which key that is.
  const presets = i.upstreams || [];
  const fallback = (presets.find(u => u.default) || presets[0] || {}).key || '';
  const current = s.proxy_upstream || fallback;
  const sel = presets.some(u => u.key === current) ? current : CUSTOM_UPSTREAM;

  const proxyCard = `
  <div class="card"><h3>Cloud proxy${help(
    'Proxy mode lives here and nowhere else — it is not a configuration option. It applies immediately and survives a restart. Traffic capture is under Diagnostics.',
  )}${w ? '' : ' <span class="badge warn">read-only — running outside Home Assistant</span>'}</h3>
    <div class="ctrls">
      <label class="ctrl"><span>Proxy mode<br><span class="mut" style="font-size:11px">forward every device request to the real PetKit cloud and answer with its reply</span></span>${sw('proxy_mode', s.proxy_mode)}</label>
    </div>
    ${
      on
        ? `<div style="margin-top:14px"><label class="mut">Upstream server</label>
      <span class="cn" style="display:flex;gap:6px;margin-top:4px;flex-wrap:wrap">
        <select id="proxyUpSel" ${w ? '' : 'disabled'} data-change="save-upstream">
          ${presets.map(u => `<option value="${esc(u.key)}" ${sel === u.key ? 'selected' : ''}>${esc(u.key)} — ${esc(u.url)}</option>`).join('')}
          <option value="${CUSTOM_UPSTREAM}" ${sel === CUSTOM_UPSTREAM ? 'selected' : ''}>custom…</option>
        </select>
      </span>
      ${
        sel === CUSTOM_UPSTREAM
          ? `<span class="cn" style="display:flex;gap:6px;margin-top:6px">
        <input id="proxyUp" value="${esc(s.proxy_upstream)}" ${w ? '' : 'disabled'} placeholder="https://api-eu.petkt.com/6/">
        <button class="mini" ${w ? '' : 'disabled'} data-action="save-proxy-upstream">Set</button></span>`
          : ''
      }
      <label class="mut" style="display:block;margin-top:10px">DNS for upstream lookups${help(
        'Only used to find the server above. Leave empty unless your router or Pi-hole points PetKit’s names at this app — then it would point them here for us too, and proxy mode would reach itself instead of the cloud.',
      )}</label>
      <span class="cn" style="display:flex;gap:6px;margin-top:4px">
        <input id="proxyDns" value="${esc(s.proxy_dns || '')}" ${w ? '' : 'disabled'} placeholder="empty = system resolver">
        <button class="mini" ${w ? '' : 'disabled'} data-action="save-proxy-dns">Set</button></span>
    </div>`
        : ''
    }
    <p class="sub" style="margin-top:14px">${on ? 'Removed from the cloud’s replies:' : 'Guards for proxy mode — inactive until it is on.'}</p>
    <div class="ctrls">
      ${guard('proxy_block_run_cmd', 'proxy_block_run_cmd' in s ? s.proxy_block_run_cmd : true, 'Block run_cmd <span class="badge warn">RCE guard</span>', 'strip shell commands the cloud tries to run on the device')}
      ${guard('proxy_block_ota', 'proxy_block_ota' in s ? s.proxy_block_ota : true, 'Block OTA push <span class="badge warn">firmware guard</span>', 'answer the OTA endpoints locally; drop firmware images found elsewhere')}
      ${guard('proxy_block_log_upload', 'proxy_block_log_upload' in s ? s.proxy_block_log_upload : true, 'Block log upload <span class="badge warn">privacy</span>', 'withhold the token the device needs to send its debug log to PetKit')}
      ${guard('proxy_mqtt_bridge', 'proxy_mqtt_bridge' in s ? s.proxy_mqtt_bridge : true, 'Upstream MQTT bridge', 'also bridge the device’s MQTT session to the real Aliyun broker')}
      ${guard('proxy_media_real_oss', !!s.proxy_media_real_oss, 'Media → real OSS', 'let the device upload recordings to PetKit instead of us — nothing lands locally')}
      ${guard('proxy_local_cvr_window', !!s.proxy_local_cvr_window, 'Keep recording locally', 'ignore the cloud’s subscription window and tell the camera its storage is active — a lapsed PetKit plan otherwise stops recording with no error anywhere')}
    </div>
    ${on ? upstreamStatus(i.upstream || {}) : ''}
    ${on ? `<div id="blockedView" style="margin-top:14px"></div>` : ''}
  </div>`;
  const plTime = ts => (ts ? new Date(ts * 1000).toLocaleString() : '—');
  const plSession = x =>
    `<tr><td><code>${esc(x.serial)}</code></td>
      <td>${x.connected ? '<span class="badge ok">connected</span>' : x.error ? '<span class="badge bad">failing</span>' : '<span class="badge">connecting</span>'}</td>
      <td>${esc(x.sent)} sent · ${esc(x.received)} received</td>
      <td class="mut">${esc(x.error || (x.since ? 'since ' + plTime(x.since) : ''))}</td></tr>`;
  const plBlocked = x =>
    `<tr><td><code>${esc(x.rule)}</code></td><td>${esc(x.channel)}</td><td>${esc(x.cmd || '—')}</td><td>${esc(x.count)}</td><td class="mut">${plTime(x.last_seen)}</td></tr>`;
  const plLearned = x =>
    `<tr><td class="mut">${plTime(x.ts)}</td><td>${esc(x.channel)}</td><td>${esc(x.cmd || '—')}</td>
      <td>${x.delivered ? '<span class="badge ok">delivered to the device</span>' : x.allowed ? '<span class="badge">not delivered</span>' : '<span class="badge warn">would be blocked</span>'}${x.rules && x.rules.length ? ' <span class="mut">' + esc(x.rules.join(', ')) + '</span>' : ''}${x.why ? ' <span class="mut">' + esc(x.why) + '</span>' : ''}</td>
      <td><details><summary class="mut">body</summary><code style="word-break:break-all">${esc(x.body)}</code></details></td></tr>`;
  const plOn = pl.mode === 'observe' || pl.mode === 'relay';
  const plProxyCard = !pl.enabled
    ? ''
    : `
  <div class="card"><h3>Petlibro cloud proxy <span class="badge warn">experimental</span>${help(
    'Proxy mode for Petlibro lives here and nowhere else. LocalPaw signs in to Petlibro’s own server as each enrolled device and passes the device’s messages up, so the cloud answers as it normally would. In observe mode what it sends back is only recorded and screened here. In relay mode a short allowlist of it reaches a fountain: pump, light and flow-mode writes and the state request. A feeder never receives anything from the cloud.',
  )}</h3>
    <p class="sub">Turning this on sends each enrolled device’s messages — its serial number, readings and Wi-Fi signal — to Petlibro. The device itself stays blocked from the internet. Not tested against Petlibro’s real servers yet.</p>
    <div class="ctrls">
      <label class="ctrl"><span>Mode<br><span class="mut" style="font-size:11px">off · observe: mirror the device to Petlibro and record the replies, deliver nothing · relay: also pass a fountain’s pump, light and flow commands from the cloud</span></span>
        <select data-change="pl-proxy-mode" aria-label="Petlibro proxy mode">
          ${['off', 'observe', 'relay'].map(m => `<option value="${m}" ${pl.mode === m ? 'selected' : ''}>${m}</option>`).join('')}
        </select></label>
    </div>
    <label class="mut" style="display:block;margin-top:10px">Petlibro’s server${help(
      'The real, public broker. A name that resolves to a private address, such as a DNS rule that points it at LocalPaw, is refused instead of looping.',
    )}</label>
    <span class="cn" style="display:flex;gap:6px;margin-top:4px;flex-wrap:wrap">
      <input id="plProxyHost" value="${esc(pl.host || '')}" placeholder="mqtt.us.petlibro.com">
      <input id="plProxyPort" value="${esc(pl.port || '')}" style="width:80px" inputmode="numeric" aria-label="Port">
      <button class="mini" data-action="pl-proxy-address">Set</button></span>
    ${
      plOn
        ? `<p class="sub" style="margin-top:14px">Sessions</p>
    ${
      (pl.sessions || []).length
        ? `<table><tbody>${pl.sessions.map(plSession).join('')}</tbody></table>`
        : '<p class="mut">No enrolled device yet, so nothing is connected.</p>'
    }
    <p class="sub" style="margin-top:14px">Blocked rules <span class="mut">(the only thing kept on disk)</span></p>
    ${
      (pl.blocked || []).length
        ? `<table><thead><tr><th>Rule</th><th>Channel</th><th>Command</th><th>Times</th><th>Last</th></tr></thead><tbody>${pl.blocked.map(plBlocked).join('')}</tbody></table>`
        : '<p class="mut">Nothing blocked so far.</p>'
    }
    <p class="sub" style="margin-top:14px">What the cloud has said <span class="mut">(in memory, newest first)</span>
      <button class="mini" data-action="pl-proxy-refresh">Refresh</button></p>
    ${
      (pl.learned || []).length
        ? `<table><thead><tr><th>When</th><th>Channel</th><th>Command</th><th>Screening</th><th></th></tr></thead><tbody>${pl.learned.slice(0, 50).map(plLearned).join('')}</tbody></table>`
        : '<p class="mut">Nothing yet. A device sends its first heartbeat within a minute or two.</p>'
    }`
        : ''
    }
  </div>`;
  // The port a device dials is the one in the API URL; the broker ports come from the same info.
  const apiPort = (() => {
    try {
      const u = new URL(i.api_url);
      return u.port || (u.protocol === 'https:' ? '443' : '80');
    } catch {
      return '';
    }
  })();
  const ports = [
    ['PetKit HTTP', apiPort, 'Devices call this for setup, state and uploads.'],
    ['MQTT broker', i.mqtt_port, 'PetKit devices publish here once they reach the broker.'],
    ...(i.mqtt_tls
      ? [
          [
            'MQTT over TLS',
            i.mqtt_tls_port,
            'The same broker, encrypted. Needs the certificate below.',
          ],
        ]
      : []),
  ].filter(p => p[1]);
  const haBadge = !i.ha_enabled
    ? statusBadge('offline', 'Disabled')
    : i.ha_publishing
      ? statusBadge('ok', 'Connected')
      : statusBadge('failed', 'Down');
  const connCard = `<div class="stack-5">
    ${block(
      'conn',
      'Addresses devices must use',
      `${setRow('API address (apiServers)', 'The address a device calls instead of PetKit’s cloud. Most models take it over Bluetooth from Add device; the oldest need a DNS redirect.', `<code>${esc(i.api_url)}</code>`)}
       ${settingsTable(
         ['Service', 'Port', 'What it does'],
         ports.map(
           p =>
             `<tr><td>${esc(p[0])}</td><td class="mono">${esc(p[1])}</td><td class="muted">${esc(p[2])}</td></tr>`,
         ),
       )}
       ${setRow('Broker certificate', 'The self-signed certificate the broker shows. If it is missing, a device that expects TLS will not connect.', i.cert_exists ? statusBadge('ok', 'Present') : statusBadge('failed', 'Missing'))}
       ${setRow('MQTT sign-in check', 'Accept-all suits a trusted network; strict enforces the device’s own signature.', i.strict_auth ? statusBadge('pending', 'Strict') : statusBadge('offline', 'Accept-all'))}`,
      { sub: 'Bound at startup. Change them in the add-on’s Configuration tab, then restart.' },
    )}
    ${block(
      'conn',
      'Home Assistant',
      `${setRow('Entities in Home Assistant', 'Whether this app’s entities are reaching Home Assistant right now. This is its connection to HA’s broker, not the one your devices use.', haBadge)}
       ${setRow('Devices known', 'Counted from the devices that have connected at least once.', `<b>${esc(i.device_count ?? 0)}</b>`)}`,
    )}
    ${block(
      'conn',
      'About this install',
      `${setRow('Version', 'The code actually running. If an update did not take effect this still shows the old number.', `<code>${esc(i.version || '?')}</code>`)}`,
    )}
  </div>`;
  const gb = n => (n / 1073741824).toFixed(n >= 10737418240 ? 0 : 1) + ' GB';
  const used = (st.media_bytes || 0) + (st.db_bytes || 0);
  const pct = st.total ? Math.min(100, Math.round((100 * (st.total - st.free)) / st.total)) : 0;
  const oldest = st.oldest_media ? new Date(st.oldest_media * 1000).toLocaleDateString() : '—';
  const numIn = (id, val) =>
    `<input type="number" class="inp-num" id="${id}" value="${esc(val ?? '')}" min="0" aria-label="${esc(id)}">`;
  const retRows = Object.keys(RETENTION_LABELS).map(k => {
    const c = rd[k] || {};
    return `<tr><td>${RETENTION_LABELS[k]}</td><td>${numIn('ret_' + k + '_mb', c.max_mb)}</td><td>${numIn('ret_' + k + '_days', c.max_days)}</td></tr>`;
  });
  const dayRow = (title, hint, id, val) =>
    setRow(title, hint, `<span class="cn">${numIn(id, val)}<span class="muted">days</span></span>`);
  const saveBtn = `<div class="blk-foot"><button type="button" class="act primary" data-action="save-retention">Save retention</button></div>`;
  const storageCard = `<div class="stack-5">
    ${block(
      'stor',
      'Storage health',
      `<div class="od-row" style="--od-gap:16px"><div class="od-fill"><div class="bar" role="img" aria-label="${pct}% of the disk is used"><i style="width:${pct}%"></i></div></div><span class="small">${st.total ? `${gb(st.total - st.free)} of ${gb(st.total)} used` : 'Disk size unknown'}</span></div>
       <dl class="kvs"><div><dt>Free on disk</dt><dd>${st.total ? gb(st.free) : '—'}</dd></div><div><dt>Media and database</dt><dd>${st.total ? gb(used) : '—'}</dd></div><div><dt>Oldest media</dt><dd>${esc(oldest)}</dd></div></dl>`,
    )}
    ${block(
      'stor',
      'Media retention',
      `${settingsTable(['Kind', 'Size cap (MB)', 'Keep for (days)'], retRows)}${saveBtn}`,
      {
        sub: 'Over the size cap the oldest files go first; past the age cap they go regardless of size. A blank field, or 0, means no cap. The sweep runs about every 10 minutes.',
      },
    )}
    ${block(
      'stor',
      'History',
      `${dayRow('Raw events (Timeline)', 'How long the events behind the Timeline are kept.', 'ret_events_days', (rd.events || {}).max_days)}
       ${dayRow('Shared event and reading history', 'What Activity, History is drawn from.', 'ret_history_days', (rd.history || {}).max_days)}
       ${dayRow('Blocked attempts', 'Instructions the real cloud sent that were refused. The rows are tiny, so a long window costs almost nothing.', 'ret_blocked_days', (rd.blocked || {}).max_days)}
       ${saveBtn}`,
    )}
  </div>`;
  v.innerHTML =
    { connection: connCard, storage: storageCard, proxy: proxyCard + plProxyCard }[SECTION] ||
    connCard;
  if (on && SECTION === 'proxy') loadBlocked(i.redactions || {});
}
const PL_MODE_WARNING = {
  observe:
    'Observe mode sends each enrolled Petlibro device’s messages (serial number, readings, Wi-Fi signal) to Petlibro’s servers. ' +
    'Nothing they reply is delivered to the device. Turn it on?',
  relay:
    'Relay mode does that too, and also lets a short allowlist of Petlibro’s commands reach a fountain: pump, light and flow mode, ' +
    'for example from the Petlibro app. A feeder never receives anything. Turn it on?',
};
onChange('pl-proxy-mode', async el => {
  const mode = el.value;
  if (PL_MODE_WARNING[mode] && !window.confirm(PL_MODE_WARNING[mode])) {
    loadSetup();
    return;
  }
  const r = await api('petlibro/proxy', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  });
  toast(r.error ? 'Error: ' + r.error : 'Petlibro proxy: ' + mode);
  loadSetup();
});
onAction('pl-proxy-address', async () => {
  const host = document.getElementById('plProxyHost').value.trim();
  const port = parseInt(document.getElementById('plProxyPort').value, 10);
  const r = await api('petlibro/proxy', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ host, port }),
  });
  toast(r.error ? 'Error: ' + r.error : 'Saved');
  loadSetup();
});
onAction('pl-proxy-refresh', () => loadSetup());
onChange('save-setting', el => saveSetting(el.dataset.key, el.checked));
// Capture records everything a device says, secrets included, so turning it ON asks first. Off does not.
onChange('toggle-capture', async el => {
  if (el.checked) {
    const ok = await confirmDialog({
      title: 'Turn capture on?',
      body: '<p>LocalPaw will record all device traffic, including sensitive details, until you turn it off.</p>',
      ok: 'Start capture',
    });
    if (!ok) {
      el.checked = false;
      return;
    }
  }
  saveSetting('capture', el.checked);
});
// "custom…" only reveals the text box; nothing is saved until a real value is
// picked, so switching to it does not blank a working upstream.
onChange('save-upstream', el =>
  el.value === CUSTOM_UPSTREAM ? renderCustomUpstream() : saveSetting('proxy_upstream', el.value),
);
onAction('save-proxy-dns', () =>
  saveSetting('proxy_dns', document.getElementById('proxyDns').value),
);
onAction('save-proxy-upstream', () =>
  saveSetting('proxy_upstream', document.getElementById('proxyUp').value),
);
function renderCustomUpstream() {
  const sel = document.getElementById('proxyUpSel');
  if (sel && !document.getElementById('proxyUp')) {
    sel.parentElement.insertAdjacentHTML(
      'afterend',
      '<span class="cn" style="display:flex;gap:6px;margin-top:6px"><input id="proxyUp" placeholder="https://api.eu-pet.com/6/">' +
        '<button class="mini" data-action="save-proxy-upstream">Set</button></span>',
    );
    document.getElementById('proxyUp').focus();
  }
}
async function saveSetting(key, value) {
  const r = await api('settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ [key]: value }),
  });
  toast(r.ok ? 'Saved · ' + key : 'Error: ' + (r.error || 'failed'));
  loadSetup(); // re-render (guards ungrey, the upstream picker appears, …)
  if (key === 'capture') loadCapture();
}

// Once a taken-over device settles down it polls only the heartbeat, PetKit
// refuses that, and we answer locally — so nothing in the UI would otherwise
// differ from proxy being off. This line is what says it is running.
function upstreamStatus(counts) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (!total)
    return '<p class="sub" style="margin-top:14px"><span class="mut">No calls forwarded yet — the device polls every ~10s.</span></p>';
  const ok = counts.ok || 0;
  const refused = Object.entries(counts).filter(([k]) => k.startsWith('error_'));
  const failed = Object.entries(counts).filter(([k]) => k.startsWith('http_'));
  let html =
    `<p class="sub" style="margin-top:14px">Forwarded <b>${total}</b> calls · ` +
    `<span class="badge ${ok ? 'ok' : ''}">${ok} answered</span> ` +
    refused
      .map(([k, n]) => `<span class="badge warn">${n} refused (${esc(k.slice(6))})</span>`)
      .join(' ') +
    failed
      .map(([k, n]) => `<span class="badge bad">${n} × HTTP ${esc(k.slice(5))}</span>`)
      .join(' ') +
    '</p>';
  if (refused.length && !ok)
    html +=
      '<p class="sub mut">The cloud is refusing every session-bearing call — expected once this app ' +
      'has taken the device over, since the session it presents is one we issued. The device is served our own answers throughout.</p>';
  return html;
}

// Blocked attempts are the persisted ones only. The routine rewrites — every
// dev_serverinfo poll substitutes our address — are counters, not rows.
const REDACT_LABELS = {
  rce: 'shell command',
  ota: 'firmware push',
  secret: 'credential swap',
  log_upload: 'log upload',
  server: 'server address',
  mqtt: 'broker address',
  oss_sts: 'media upload',
  locale: 'timezone',
};
async function loadBlocked(counts) {
  const v = document.getElementById('blockedView');
  if (!v) return;
  let r;
  try {
    r = await api('blocked?limit=25');
  } catch (e) {
    v.innerHTML = '';
    return;
  }
  if (r.error) {
    v.innerHTML = '';
    return;
  }
  // Only rendered when there is something to render. The counter chips that
  // used to head this section were dominated by routine rewrites — the server
  // address, the MQTT host, STS, the timezone — which fire on every poll, so
  // they scrolled a permanent "nothing is wrong" banner past the one thing
  // worth seeing. A blocked attempt is a cloud instruction we REFUSED (a shell
  // command, a firmware push, a credential swap); on a healthy session there
  // are none and this whole card should be absent, not saying so at length.
  const rows = r.records || [];
  if (!rows.length) {
    v.innerHTML = '';
    return;
  }
  v.innerHTML =
    `<h3 style="margin-top:0">Blocked attempts <span class="badge bad">${esc(rows.length)}</span>${help(
      'Instructions the real PetKit cloud sent that this app refused to pass on to your device. Kept in the database, so this list outlives a restart.',
    )}</h3>
    <table><thead><tr><th>When</th><th>What</th><th>Endpoint</th><th>Payload</th></tr></thead><tbody>` +
    rows
      .map(
        b => `<tr><td class="mut">${esc(new Date((b.created_at || 0) * 1000).toLocaleString())}</td>
        <td><span class="badge bad">${esc(REDACT_LABELS[b.kind] || b.kind)}</span></td>
        <td><code>${esc(b.endpoint || '')}</code></td>
        <td class="mut">${esc(b.payload_json || '')}</td></tr>`,
      )
      .join('') +
    '</tbody></table>';
}

export { loadSetup };
