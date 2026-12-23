import { esc } from './core.js';
import { help } from './help.js';
import { block } from './devices.js';
import { setRow, statusBadge, settingsTable, settingsBanner } from './settings-ui.js';
import { fmtClock, fmtWhen } from './prefs.js';

// The Cloud proxy section (LPW-189): one set of cards per brand, built from the same rows, with a switch
// at the top to choose which brand's cards are showing. A brand's mode, its guards and what it has seen
// read the same way for PetKit and Petlibro; what differs is only which options exist.

export const CUSTOM_UPSTREAM = '__custom__';

const sw = (attrs, on, enabled, label) =>
  `<span class="sw"><input type="checkbox" ${on ? 'checked' : ''} ${enabled ? '' : 'disabled'} aria-label="${esc(label)}" ${attrs}><span class="sl"></span></span>`;

const plTime = ts => (ts ? fmtWhen(ts) : '—');

// Once a taken-over device settles down it polls only the heartbeat, PetKit refuses that, and we answer
// locally, so nothing in the UI would otherwise differ from proxy being off. This row is what says it is
// running.
function upstreamStatus(counts) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (!total)
    return setRow('Forwarded calls', 'None yet. A device polls about every 10 seconds.', '—');
  const ok = counts.ok || 0;
  const refused = Object.entries(counts).filter(([k]) => k.startsWith('error_'));
  const failed = Object.entries(counts).filter(([k]) => k.startsWith('http_'));
  const badges = [
    statusBadge(ok ? 'ok' : 'offline', `${ok} answered`),
    ...refused.map(([k, n]) => statusBadge('stale', `${n} refused (${k.slice(6)})`)),
    ...failed.map(([k, n]) => statusBadge('failed', `${n} × HTTP ${k.slice(5)}`)),
  ].join(' ');
  const note =
    refused.length && !ok
      ? 'The cloud is refusing every session-bearing call. That is expected once this app has taken the device over, since the session it presents is one we issued. The device is served our own answers throughout.'
      : 'How the real cloud answered what was forwarded.';
  return setRow(`Forwarded ${total} calls`, note, `<span class="cn">${badges}</span>`);
}

function petkit(i, s, w) {
  const on = !!s.proxy_mode;
  const presets = i.upstreams || [];
  // An empty setting means the server's default, which it flags for us.
  const fallback = (presets.find(u => u.default) || presets[0] || {}).key || '';
  const current = s.proxy_upstream || fallback;
  const sel = presets.some(u => u.key === current) ? current : CUSTOM_UPSTREAM;
  const guard = (key, dflt, title, hint, badge) =>
    setRow(
      `${title}${badge ? ` ${statusBadge('stale', badge)}` : ''}`,
      hint,
      sw(`data-change="save-setting" data-key="${key}"`, key in s ? s[key] : dflt, w && on, title),
    );
  const mode = setRow(
    'Mode',
    'Local only answers every device request here and never asks PetKit. Forwarding sends each one to the real cloud and answers with its reply.',
    `<select aria-label="PetKit proxy mode" ${w ? '' : 'disabled'} data-change="pk-mode">
       <option value="off" ${on ? '' : 'selected'}>Block cloud (recommended)</option>
       <option value="on" ${on ? 'selected' : ''}>Forward to PetKit</option></select>`,
  );
  const upstream = on
    ? setRow(
        'Upstream server',
        'Where forwarded requests go.',
        `<span class="cn"><select id="proxyUpSel" ${w ? '' : 'disabled'} data-change="save-upstream" aria-label="Upstream server">
           ${presets.map(u => `<option value="${esc(u.key)}" ${sel === u.key ? 'selected' : ''}>${esc(u.key)} — ${esc(u.url)}</option>`).join('')}
           <option value="${CUSTOM_UPSTREAM}" ${sel === CUSTOM_UPSTREAM ? 'selected' : ''}>custom…</option></select></span>`,
      ) +
      (sel === CUSTOM_UPSTREAM
        ? setRow(
            'Custom upstream',
            'The full address, ending in the API version.',
            `<span class="cn"><input id="proxyUp" value="${esc(s.proxy_upstream)}" ${w ? '' : 'disabled'} placeholder="https://api-eu.petkt.com/6/" aria-label="Custom upstream"><button class="act" ${w ? '' : 'disabled'} data-action="save-proxy-upstream">Set</button></span>`,
          )
        : '') +
      setRow(
        `DNS for upstream lookups${help('Only used to find the server above. Leave empty unless your router or Pi-hole points PetKit’s names at this app. Then it would point them here for us too, and proxy mode would reach itself instead of the cloud.')}`,
        'Empty uses the system resolver.',
        `<span class="cn"><input id="proxyDns" value="${esc(s.proxy_dns || '')}" ${w ? '' : 'disabled'} placeholder="system resolver" aria-label="DNS server"><button class="act" ${w ? '' : 'disabled'} data-action="save-proxy-dns">Set</button></span>`,
      )
    : '';
  const guards = [
    guard(
      'proxy_block_run_cmd',
      true,
      'Block run_cmd',
      'Strip shell commands the cloud tries to run on the device.',
      'RCE guard',
    ),
    guard(
      'proxy_block_ota',
      true,
      'Block OTA push',
      'Answer the OTA endpoints locally and drop firmware images found elsewhere.',
      'Firmware guard',
    ),
    guard(
      'proxy_block_log_upload',
      true,
      'Block log upload',
      'Withhold the token the device needs to send its debug log to PetKit.',
      'Privacy',
    ),
    guard(
      'proxy_keep_feed_schedule',
      true,
      'Keep my feeding schedule',
      'A feeder that has a schedule saved here is given that one, not the cloud’s. Turn off to let the PetKit app’s schedule through.',
      'Schedule',
    ),
    guard(
      'proxy_mqtt_bridge',
      true,
      'Upstream MQTT bridge',
      'Also bridge the device’s MQTT session to the real Aliyun broker.',
    ),
    guard(
      'proxy_media_real_oss',
      false,
      'Media to the real cloud',
      'Let the device upload recordings to PetKit instead of us. Nothing lands locally.',
    ),
    guard(
      'proxy_local_cvr_window',
      false,
      'Keep recording locally',
      'Ignore the cloud’s subscription window and tell the camera its storage is active. A lapsed PetKit plan otherwise stops recording with no error anywhere.',
    ),
  ].join('');
  return `${block(
    'proxy-pk',
    'PetKit cloud proxy',
    `${w ? '' : `<p>${statusBadge('stale', 'Read-only: running outside Home Assistant')}</p>`}${mode}${upstream}${on ? upstreamStatus(i.upstream || {}) : ''}`,
    {
      sub: 'Proxy mode lives here and nowhere else. It applies immediately and survives a restart.',
    },
  )}
  ${block('proxy-pk', 'Guards', guards, { sub: on ? 'Removed from the cloud’s replies.' : 'Inactive until the mode forwards to PetKit.' })}
  ${block('proxy-pk', 'Blocked attempts', '<div id="blockedView"></div>', { sub: 'Instructions the real PetKit cloud sent that were refused. Kept in the database, so the list outlives a restart.' })}`;
}

const PL_MODES = {
  off: ['Off', 'Petlibro devices talk to LocalPaw only. Nothing is sent to the cloud.'],
  observe: [
    'Observe',
    'The cloud is contacted and its replies are logged, but not passed to the device.',
  ],
  relay: [
    'Relay',
    'A short allowlist of the cloud’s replies reaches a fountain: pump, light and flow mode. A feeder gets nothing.',
  ],
};

function petlibro(pl, w) {
  const on = pl.mode === 'observe' || pl.mode === 'relay';
  const tiles = Object.entries(PL_MODES)
    .map(
      ([k, v]) =>
        `<label class="ptile${pl.mode === k ? ' on' : ''}"><span class="od-row"><input type="radio" name="plmode" value="${k}" ${pl.mode === k ? 'checked' : ''} ${w ? '' : 'disabled'} data-change="pl-proxy-mode"><span class="t">${v[0]}</span></span><span class="small muted">${v[1]}</span></label>`,
    )
    .join('');
  const session = x =>
    `<tr><td><code>${esc(x.serial)}</code></td><td>${plTime(x.since)}</td><td>${
      x.connected
        ? statusBadge('ok', 'Connected')
        : x.error
          ? statusBadge('failed', 'Failing')
          : statusBadge('pending', 'Connecting')
    } <span class="muted">${esc(x.sent)} sent · ${esc(x.received)} received${x.error ? ' · ' + esc(x.error) : ''}</span></td></tr>`;
  const learned = x => {
    const st = x.delivered
      ? statusBadge('ok', 'Delivered to the device')
      : x.allowed
        ? statusBadge('offline', 'Not delivered')
        : statusBadge('failed', 'Would be blocked');
    const msg = `${esc(x.channel)}${x.cmd ? ' · ' + esc(x.cmd) : ''}`;
    const why = [x.rules && x.rules.length ? x.rules.join(', ') : '', x.why || '']
      .filter(Boolean)
      .join(' · ');
    return `<li><span class="mono muted">${esc(fmtClock(x.ts || 0, { seconds: true }))}</span><div class="od-fill"><b>${msg}</b>${why ? `<div class="xs muted">${esc(why)}</div>` : ''}<details><summary class="xs muted">body</summary><code style="word-break:break-all">${esc(x.body)}</code></details></div>${st}</li>`;
  };
  const blocked = x =>
    `<tr><td><code>${esc(x.rule)}</code></td><td>${esc(x.channel)}</td><td>${esc(x.cmd || '—')}</td><td>${esc(x.count)}</td><td class="muted">${plTime(x.last_seen)}</td></tr>`;
  const sessions = on
    ? block(
        'proxy-pl',
        'Current sessions',
        (pl.sessions || []).length
          ? settingsTable(['Device', 'Since', 'State'], pl.sessions.map(session))
          : '<p class="muted">No enrolled device yet, so nothing is connected.</p>',
      ) +
      block(
        'proxy-pl',
        'Blocked rules',
        (pl.blocked || []).length
          ? settingsTable(['Rule', 'Channel', 'Command', 'Times', 'Last'], pl.blocked.map(blocked))
          : '<p class="muted">Nothing blocked so far.</p>',
        { sub: 'The only thing kept on disk.' },
      ) +
      block(
        'proxy-pl',
        'What the cloud said',
        `${(pl.learned || []).length ? `<ul class="rtl">${pl.learned.slice(0, 50).map(learned).join('')}</ul>` : '<p class="muted">Nothing yet. A device sends its first heartbeat within a minute or two.</p>'}
         <div class="blk-foot"><button type="button" class="act ghost" data-action="pl-proxy-refresh">Refresh</button></div>`,
        { sub: 'Held in memory, newest first.' },
      )
    : '';
  return `${block(
    'proxy-pl',
    'Petlibro cloud proxy',
    `${settingsBanner('exp', 'info', '<b>Experimental.</b> Changing mode asks for confirmation. Not tested against Petlibro’s real servers yet.')}
     <fieldset class="ptiles"><legend class="lbl">Mode</legend><div class="tiles-sel">${tiles}</div></fieldset>
     ${setRow('Cloud server', 'The real, public broker. A name that resolves to a private address, such as a DNS rule pointing it at LocalPaw, is refused rather than looped.', `<span class="cn"><input id="plProxyHost" value="${esc(pl.host || '')}" placeholder="mqtt.us.petlibro.com" aria-label="Cloud server"><input id="plProxyPort" value="${esc(pl.port || '')}" class="inp-num" inputmode="numeric" aria-label="Port"><button class="act" ${w ? '' : 'disabled'} data-action="pl-proxy-address">Set</button></span>`)}`,
    {
      sub: 'Turning this on sends each enrolled device’s messages (its serial number, readings and Wi-Fi signal) to Petlibro. The device itself stays blocked from the internet.',
    },
  )}${sessions}`;
}

/** The Cloud proxy section's markup: the brand switch, then that brand's cards. */
export function proxyHtml({ info, pl, brand }) {
  const s = info.settings || {};
  const w = !!info.settings_writable;
  const both = !!pl.enabled;
  const active = both ? brand : 'petkit';
  const tab = (id, label) =>
    `<button type="button" data-action="proxy-brand" data-brand="${id}" class="${active === id ? 'on' : ''}" aria-pressed="${active === id}">${label}</button>`;
  return `<div class="stack-5">
    ${both ? `<div class="seg" role="group" aria-label="Brand">${tab('petkit', 'PetKit')}${tab('petlibro', 'Petlibro')}</div>` : ''}
    ${active === 'petlibro' ? petlibro(pl, w) : petkit(info, s, w)}
  </div>`;
}
