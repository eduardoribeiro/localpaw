import { api, esc, toast } from './core.js';
import { onAction, onChange } from './delegate.js';
import { loadCapture } from './capture.js';
import { block } from './devices.js';
import { setRow, statusBadge, settingsTable, confirmDialog } from './settings-ui.js';
import { proxyHtml, CUSTOM_UPSTREAM } from './proxy-settings.js';
import { fmtWhen } from './prefs.js';
import {
  apiAddressRow,
  mediaAddressRow,
  signatureRow,
  haBrokerRows,
  tlsRows,
  onConnectionChanged,
} from './connection-settings.js';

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

// Settings sections served from this module. The left-hand menu (nav.js) picks one; every save
// re-renders whichever one is showing.
let SECTION = 'connection';
// Which brand's proxy cards the Cloud proxy section shows (the switch at its top).
let BRAND = 'petkit';
async function loadSetup(section) {
  if (section) SECTION = section;
  const i = await api('info');
  // No `api('devices')` here: this tab used to repeat the Devices tab's own
  // table verbatim from the same array. `api('info')` already carries the
  // device count, which is the only thing Setup actually needs to say.
  const ret = await api('retention');
  const pl = await api('petlibro/proxy').catch(() => ({ enabled: false }));
  const ble = SECTION === 'connection' ? await api('ble/settings').catch(() => ({})) : {};
  const gen =
    SECTION === 'connection' ? (await api('settings').catch(() => ({}))).general || {} : {};
  const haBroker =
    SECTION === 'connection' ? (await api('ha-mqtt').catch(() => ({}))).settings || null : null;
  const st = SECTION === 'storage' ? await api('storage').catch(() => ({})) : {};
  const v = document.getElementById('setupView');
  const rd = ret.retention || {};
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
      `${apiAddressRow(gen.api_url)}${mediaAddressRow(gen.bucket_endpoint)}
       ${settingsTable(
         ['Service', 'Port', 'What it does'],
         ports.map(
           p =>
             `<tr><td>${esc(p[0])}</td><td class="mono">${esc(p[1])}</td><td class="muted">${esc(p[2])}</td></tr>`,
         ),
       )}
       ${setRow('Broker certificate', 'The self-signed certificate the broker shows. If it is missing, a device that expects TLS will not connect.', i.cert_exists ? statusBadge('ok', 'Present') : statusBadge('failed', 'Missing'))}
       ${signatureRow(gen.mqtt_strict_auth)}
       ${tlsRows(gen.mqtt_tls, gen.mqtt_tls_port)}`,
      {
        sub: 'The addresses and the sign-in check apply at once. The TLS listener is bound at startup, and the port mappings are in the add-on’s Network settings.',
      },
    )}
    ${block(
      'conn',
      'Home Assistant',
      `${setRow('Entities in Home Assistant', 'Whether this app’s entities are reaching Home Assistant right now. This is its connection to HA’s broker, not the one your devices use.', haBadge)}
       ${haBrokerRows(haBroker)}
       ${setRow('Devices known', 'Counted from the devices that have connected at least once.', `<b>${esc(i.device_count ?? 0)}</b>`)}`,
    )}
    ${bleBlock(ble)}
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
    { connection: connCard, storage: storageCard, proxy: proxyHtml({ info: i, pl, brand: BRAND }) }[
      SECTION
    ] || connCard;
  if (SECTION === 'proxy' && (BRAND === 'petkit' || !pl.enabled)) loadBlocked();
}
// How LocalPaw reaches Bluetooth accessories. The add-on's options are the starting values and what is saved here
// wins, so either place works. Secrets are never sent back: the field is blank and a placeholder says one is set.
function bleBlock(b) {
  const s = b.settings;
  if (!s) return '';
  const st = b.status || {};
  const badge = st.connected
    ? statusBadge('ok', 'Reachable' + (st.name ? ': ' + st.name : ''))
    : st.configured
      ? statusBadge('failed', 'Not reachable')
      : statusBadge('offline', 'Not set up');
  const txt = (id, val, ph = '', type = 'text') =>
    `<input type="${type}" id="${id}" value="${esc(val ?? '')}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false">`;
  const chk = (id, on) =>
    `<span class="sw"><input type="checkbox" id="${id}"${on ? ' checked' : ''} aria-label="${id}"><span class="sl"></span></span>`;
  const secret = (id, isSet) => txt(id, '', isSet ? 'set, leave blank to keep' : '', 'password');
  return block(
    'conn',
    'Bluetooth',
    `${setRow('Status', st.error ? esc(st.error) : 'Whether LocalPaw can reach a Bluetooth route right now.', badge)}
     ${setRow('Use Home Assistant’s Bluetooth', 'Reach accessories through Home Assistant’s own adapters and proxies, which works on a proxy Home Assistant already uses. Needs the LocalPaw Bluetooth integration (HACS).', chk('ble_homeassistant', s.ble_homeassistant))}
     ${setRow('Home Assistant URL', s.running_as_addon ? 'Not needed: the add-on signs in by itself.' : 'Only when LocalPaw is not the add-on, for example http://homeassistant.local:8123.', txt('ble_ha_url', s.ble_ha_url, 'http://homeassistant.local:8123'))}
     ${setRow('Home Assistant access token', s.running_as_addon ? 'Not needed as the add-on.' : 'A long-lived access token of an administrator. Never shown again.', secret('ble_ha_token', s.ble_ha_token_set))}
     ${setRow('Bluetooth proxy address', 'An ESPHome proxy (bluetooth_proxy: active: true) that Home Assistant does not use. Leave empty for none.', txt('ble_proxy_host', s.ble_proxy_host, '192.168.0.80'))}
     ${setRow('Proxy port', 'Usually 6053.', `<input type="number" class="inp-num" id="ble_proxy_port" value="${esc(s.ble_proxy_port)}" min="1" max="65535">`)}
     ${setRow('Proxy encryption key', 'The api: encryption: key: of the proxy.', secret('ble_proxy_key', s.ble_proxy_key_set))}
     ${setRow('Proxy password', 'Only for an old proxy that uses a password.', secret('ble_proxy_password', s.ble_proxy_password_set))}
     ${setRow('Proxy only LocalPaw uses', 'Let LocalPaw listen on the proxy (needed to scan). Turn on only for a proxy Home Assistant does not use: listening takes it from Home Assistant.', chk('ble_proxy_listen', s.ble_proxy_listen))}
     <div class="blk-foot"><button type="button" class="act primary" data-action="save-ble">Save and apply</button></div>`,
    {
      sub: 'Applies at once, no restart. These are also the add-on’s Bluetooth options; what you save here wins.',
    },
  );
}
onAction('save-ble', async el => {
  const val = id => document.getElementById(id);
  const body = {
    ble_homeassistant: val('ble_homeassistant').checked,
    ble_ha_url: val('ble_ha_url').value,
    ble_ha_token: val('ble_ha_token').value,
    ble_proxy_host: val('ble_proxy_host').value,
    ble_proxy_port: Number(val('ble_proxy_port').value),
    ble_proxy_key: val('ble_proxy_key').value,
    ble_proxy_password: val('ble_proxy_password').value,
    ble_proxy_listen: val('ble_proxy_listen').checked,
  };
  el.disabled = true;
  const r = await api('ble/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  el.disabled = false;
  toast(r.error ? 'Error: ' + r.error : 'Bluetooth settings applied');
  loadSetup();
});
const PL_MODE_WARNING = {
  off: ['Off', 'LocalPaw stops talking to Petlibro’s cloud. Devices keep working locally.'],
  observe: [
    'Observe',
    'Observe mode sends each enrolled Petlibro device’s messages (serial number, readings, Wi-Fi signal) to Petlibro’s servers. Nothing they reply is delivered to the device.',
  ],
  relay: [
    'Relay',
    'Relay mode does that too, and also lets a short allowlist of Petlibro’s commands reach a fountain: pump, light and flow mode, for example from the Petlibro app. A feeder never receives anything.',
  ],
};
onChange('pl-proxy-mode', async el => {
  const mode = el.value;
  const [name, warning] = PL_MODE_WARNING[mode] || [mode, ''];
  const ok = await confirmDialog({
    title: `Switch Petlibro proxy to ${name}?`,
    body: `<p>${esc(warning)}</p>`,
    ok: `Switch to ${name}`,
    danger: mode === 'relay',
  });
  if (!ok) {
    loadSetup();
    return;
  }
  const r = await api('petlibro/proxy', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  });
  toast(r.error ? 'Error: ' + r.error : 'Petlibro proxy: ' + name);
  loadSetup();
});
onChange('pk-mode', async el => {
  const forward = el.value === 'on';
  if (forward) {
    const ok = await confirmDialog({
      title: 'Forward to PetKit’s cloud?',
      body: '<p>Every device request is sent to PetKit and answered with its reply. PetKit will see this device’s traffic. Shell commands, firmware pushes and log uploads stay blocked unless you change them.</p>',
      ok: 'Forward to PetKit',
    });
    if (!ok) {
      loadSetup();
      return;
    }
  }
  saveSetting('proxy_mode', forward);
});
onAction('proxy-brand', el => {
  BRAND = el.dataset.brand === 'petlibro' ? 'petlibro' : 'petkit';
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
async function loadBlocked() {
  const v = document.getElementById('blockedView');
  if (!v) return;
  let r;
  try {
    r = await api('blocked?limit=25');
  } catch (e) {
    r = {};
  }
  // A blocked attempt is a cloud instruction we REFUSED (a shell command, a firmware push, a credential
  // swap). The routine rewrites, such as our address substituted on every poll, are counters and never
  // rows here, so on a healthy session this is empty and says so in one line.
  const rows = r.error ? [] : r.records || [];
  v.innerHTML = rows.length
    ? settingsTable(
        ['When', 'Kind', 'Endpoint', 'What it tried'],
        rows.map(
          b => `<tr><td class="muted" style="white-space:nowrap">${esc(fmtWhen(b.created_at || 0))}</td>
        <td>${statusBadge('failed', REDACT_LABELS[b.kind] || b.kind)}</td>
        <td><code>${esc(b.endpoint || '')}</code></td>
        <td class="muted">${esc(b.payload_json || '')}</td></tr>`,
        ),
      )
    : '<p class="muted">Nothing blocked so far.</p>';
}

export { loadSetup };
onConnectionChanged(() => loadSetup());
