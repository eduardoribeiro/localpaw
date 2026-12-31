import { api, esc, toast } from './core.js';
import { onChange, onAction } from './delegate.js';
import { setRow, statusBadge, confirmDialog } from './settings-ui.js';

// Settings -> Connection (LPW-232, stage 2): the addresses a device is handed and the MQTT sign-in check, set from
// LocalPaw itself. They apply at once and are kept across restarts; Reset goes back to the add-on's option.
// A device is told a new address the next time it calls; a wrong one makes it unreachable until it is changed back,
// so saving an address asks first.

let reload = () => {};
/** The Connection page registers how to redraw itself, so a change shows at once. */
export function onConnectionChanged(fn) {
  reload = fn;
}

const where = g =>
  g && g.saved ? statusBadge('ok', 'Set here') : statusBadge('offline', 'From the add-on option');

const resetBtn = (key, g) =>
  g && g.saved
    ? `<button type="button" class="act ghost" data-action="conn-reset" data-key="${esc(key)}">Reset</button>`
    : '';

function addressRow(key, title, hint, g) {
  const v = (g && g.value) || '';
  return setRow(
    title,
    `${hint} ${where(g)}${g && g.saved && g.option ? ` The add-on option says <code>${esc(g.option)}</code>.` : ''}`,
    `<span class="cal-btns">${resetBtn(key, g)}<input type="url" class="inp-addr" id="addr_${esc(key)}" aria-label="${esc(title)}" value="${esc(v)}" spellcheck="false" autocomplete="off"><button type="button" class="act" data-action="conn-save-address" data-key="${esc(key)}">Save</button></span>`,
  );
}

/** The API address row, the one a device calls instead of PetKit's cloud. */
export const apiAddressRow = g =>
  addressRow(
    'api_url',
    'API address (apiServers)',
    'The address a device calls instead of PetKit’s cloud. Most models take it over Bluetooth from Add device; the oldest need a DNS redirect.',
    g,
  );

/** The media upload address, where devices send photos and video. */
export const mediaAddressRow = g =>
  addressRow(
    'bucket_endpoint',
    'Media upload address',
    'Where devices upload photos and video. A host and port, with no path.',
    g,
  );

/** The MQTT sign-in check: a switch between accept-all and the device's own signature. */
export function signatureRow(g) {
  const on = !!(g && g.value);
  return setRow(
    'Enforce the device’s MQTT signature',
    `Accept-all suits a trusted network. Turning this on refuses a device whose signature does not check out, so a signature quirk can lock one out; devices already connected stay connected. ${where(g)}`,
    `<span class="cal-btns">${resetBtn('mqtt_strict_auth', g)}<span class="sw"><input type="checkbox" ${on ? 'checked' : ''} aria-label="Enforce the device’s MQTT signature" data-change="conn-strict"><span class="sl"></span></span></span>`,
  );
}

const pendingNote = g =>
  g && g.pending
    ? ` ${statusBadge('failed', 'Waits for a restart')} Running now: <code>${esc(String(g.running))}</code>. It changes when LocalPaw next starts.`
    : '';

/** The device broker's TLS listener: a switch and a port. Saved now, bound at the next start (LPW-232, stage 4). */
export function tlsRows(on, port) {
  const sw = !!(on && on.value);
  return `${setRow(
    'MQTT over TLS',
    `A second, encrypted listener for devices that dial TLS. The broker binds its listeners when LocalPaw starts, so this is saved now and used at the next start. The listener's port must also be published in the add-on's Network settings. ${where(on)}${pendingNote(on)}`,
    `<span class="cal-btns">${resetBtn('mqtt_tls', on)}<span class="sw"><input type="checkbox" ${sw ? 'checked' : ''} aria-label="MQTT over TLS" data-change="conn-tls"><span class="sl"></span></span></span>`,
  )}${setRow(
    'TLS port',
    `The port the encrypted listener uses, usually 443. ${where(port)}${pendingNote(port)}`,
    `<span class="cal-btns">${resetBtn('mqtt_tls_port', port)}<input type="number" class="inp-addr" id="tlsPort" aria-label="TLS port" min="1" max="65535" inputmode="numeric" value="${esc((port && port.value) ?? '')}"><button type="button" class="act" data-action="conn-save-tls-port">Save</button></span>`,
  )}`;
}

async function send(body, done) {
  const r = await api('settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (r.error) {
    toast('Error: ' + r.error);
    reload();
    return false;
  }
  toast(done);
  reload();
  return true;
}

onAction('conn-save-address', async el => {
  const key = el.dataset.key;
  const value = (document.getElementById('addr_' + key)?.value || '').trim();
  const what = key === 'api_url' ? 'API address' : 'media upload address';
  const ok = await confirmDialog({
    title: `Change the ${what}?`,
    body: `<p>Devices will be told <code>${esc(value)}</code> the next time they call. If it is wrong, they cannot reach LocalPaw until you change it back (Reset restores the add-on option).</p>`,
    ok: 'Change address',
  });
  if (!ok) {
    reload();
    return;
  }
  await send({ [key]: value }, `Saved. Devices are told the new ${what} at their next call.`);
});
onChange('conn-tls', el =>
  send({ mqtt_tls: el.checked }, 'Saved. The TLS listener changes when LocalPaw next starts.'),
);
onAction('conn-save-tls-port', () =>
  send(
    { mqtt_tls_port: document.getElementById('tlsPort')?.value },
    'Saved. The new port is used when LocalPaw next starts.',
  ),
);
onAction('conn-reset', el => send({ reset: [el.dataset.key] }, 'Back to the add-on option.'));
onChange('conn-strict', async el => {
  const on = el.checked;
  if (on) {
    const ok = await confirmDialog({
      title: 'Enforce the MQTT signature?',
      body: '<p>A device whose signature does not check out will be refused, and it will keep retrying. Devices already connected stay connected. Turn it off again here if one cannot connect.</p>',
      ok: 'Enforce signature',
    });
    if (!ok) {
      reload();
      return;
    }
  }
  await send(
    { mqtt_strict_auth: on },
    on ? 'Signature enforced.' : 'Accepting every device again.',
  );
});

// ---- Home Assistant's broker (LPW-232, stage 3) --------------------------------------------------------------------
// Where LocalPaw publishes its entities. A change reconnects at once; the password is write-only.

const field = (id, label, value, attrs = '') =>
  `<input class="inp-addr" id="${id}" aria-label="${esc(label)}" value="${esc(value ?? '')}" spellcheck="false" autocomplete="off" ${attrs}>`;

/** The broker rows for the Home Assistant card, and a Save and Reset footer. `ha` is the answer of `GET /api/ha-mqtt`. */
export function haBrokerRows(ha) {
  if (!ha || !ha.available) {
    return setRow(
      'Broker for Home Assistant',
      'Publishing to Home Assistant is turned off in this run, so there is nothing to set.',
      statusBadge('offline', 'Off'),
    );
  }
  const saved = new Set(ha.saved || []);
  const note = key =>
    saved.has(key)
      ? statusBadge('ok', 'Set here')
      : statusBadge('offline', 'From the add-on option');
  const opt = ha.option || {};
  const status = ha.connected
    ? statusBadge('ok', 'Connected')
    : statusBadge('failed', 'Not connected');
  return `${setRow(
    'Broker address',
    `The MQTT broker Home Assistant reads, usually Mosquitto. A host name or IP address only. ${note('ha_mqtt_host')} The add-on option says <code>${esc(opt.host || 'nothing')}</code>.`,
    field('haHost', 'Broker address', ha.host),
  )}${setRow('Broker port', `Usually 1883. ${note('ha_mqtt_port')}`, field('haPort', 'Broker port', ha.port, 'type="number" min="1" max="65535" inputmode="numeric"'))}${setRow(
    'User',
    `Leave empty for an anonymous broker. ${note('ha_mqtt_user')}`,
    field('haUser', 'Broker user', ha.user),
  )}${setRow(
    'Password',
    `Never shown again once saved. Leave empty to keep the one that is set; Clear removes it. ${ha.password_set ? statusBadge('ok', 'A password is set') : statusBadge('offline', 'No password')}`,
    `<span class="cal-btns">${ha.password_set ? '<button type="button" class="act ghost" data-action="ha-clear-password">Clear</button>' : ''}<input class="inp-addr" id="haPass" type="password" aria-label="Broker password" autocomplete="new-password" placeholder="${ha.password_set ? 'Keep the current password' : ''}"></span>`,
  )}<div class="blk-foot cal-btns">${status}${saved.size ? '<button type="button" class="act ghost" data-action="ha-reset">Reset to the add-on options</button>' : ''}<button type="button" class="act primary" data-action="ha-save">Save and reconnect</button></div>`;
}

async function putHa(body, done) {
  const r = await api('ha-mqtt', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (r.error) {
    toast('Error: ' + r.error);
    reload();
    return;
  }
  toast(done);
  reload();
  // The reconnect takes a moment: look again until it is up, for a few seconds.
  for (let i = 0; i < 6; i++) {
    await new Promise(resolve => setTimeout(resolve, 1000));
    const s = await api('ha-mqtt').catch(() => null);
    if (s && s.settings && s.settings.connected) {
      toast('Connected to the broker.');
      reload();
      return;
    }
  }
  toast('Not connected yet. Check the address, port and login.');
  reload();
}

onAction('ha-save', async () => {
  const host = (document.getElementById('haHost')?.value || '').trim();
  const body = {
    host,
    port: document.getElementById('haPort')?.value,
    user: document.getElementById('haUser')?.value || '',
    password: document.getElementById('haPass')?.value || '',
  };
  const ok = await confirmDialog({
    title: 'Reconnect to this broker?',
    body: `<p>LocalPaw will disconnect from Home Assistant's broker and connect to <code>${esc(host)}:${esc(body.port)}</code>. If these details are wrong, nothing reaches Home Assistant until you correct them (Reset restores the add-on options). Devices keep working either way.</p>`,
    ok: 'Save and reconnect',
  });
  if (!ok) {
    reload();
    return;
  }
  await putHa(body, 'Saved. Reconnecting.');
});
onAction('ha-clear-password', () =>
  putHa({ clear_password: true }, 'Password cleared. Reconnecting.'),
);
onAction('ha-reset', async () => {
  const ok = await confirmDialog({
    title: 'Go back to the add-on options?',
    body: '<p>The broker address, port, user and password saved here are forgotten, and LocalPaw reconnects with what the add-on options say.</p>',
    ok: 'Reset and reconnect',
  });
  if (ok) await putHa({ reset: true }, 'Back to the add-on options. Reconnecting.');
});
