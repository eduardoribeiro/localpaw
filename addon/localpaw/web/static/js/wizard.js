import { icon } from './icons.js';
import { api, esc, relTime } from './core.js';
import { onAction, onInput } from './delegate.js';
import { runProvision, provisionWarning, provisionUrlWarning, tzOptions } from './provision.js';
import { showDeviceTab, loadDevices } from './devices.js';
import { openDevice, closeDrawer } from './cards.js';

// The Add device wizard: one dialog, a short list of steps per way of connecting a device.
//
// A way of connecting is an entry in METHODS with its own `steps`. A Bluetooth proxy or another
// brand's Wi-Fi set-up is a new entry, not a new dialog; the first step (choose how) is shared and
// the stepper, the buttons and the focus handling are generic. Each step has
//   label   its name in the stepper
//   render  (w) -> HTML for the body (every dynamic value goes through esc())
//   nav     (w) -> the buttons: {label, action, primary, disabled}
//   enter   (w) -> optional, runs when the step is shown
// and acts through `data-action="wiz-..."` handlers registered at the bottom. Nothing here sends a
// device a command: Bluetooth provisioning is the existing engine in provision.js, driven through
// a reporter, and the relay method only opens the parent device's own panel.

//: The wizard's one piece of state. Cleared when the dialog closes, so a Wi-Fi password is never kept.
let W = fresh();
function fresh() {
  return { brand: null, method: null, i: 0, d: {}, watcher: null };
}

const dlg = () => document.getElementById('addDlg');
const body = () => document.getElementById('wizBody');

// ---- the Bluetooth set-up method -------------------------------------------------------------
// What the progress bar shows, in order. `stage()` calls from the engine move it along; the last
// two are ours: the engine is done once the device has been told, and the device is only really
// added when it first calls LocalPaw.
const STAGES = [
  ['choose', 'Choose the device in your browser’s Bluetooth prompt', 8],
  ['connect', 'Connect over Bluetooth', 22],
  ['identify', 'Ask the device who it is', 38],
  ['credentials', 'Send the Wi-Fi details and this server’s address', 55],
  ['join', 'Wait for it to join your Wi-Fi', 72],
  ['finish', 'Finish setting up', 86],
  ['appear', 'Wait for it to call LocalPaw', 94],
];
const stageIndex = name => STAGES.findIndex(s => s[0] === name);

const prepareStep = {
  label: 'Get ready',
  async enter(w) {
    w.d.info = w.d.info || (await api('info').catch(() => ({})));
    paint();
  },
  render(w) {
    const hasBt = !!(navigator.bluetooth && navigator.bluetooth.requestDevice);
    const warn = provisionWarning(hasBt, window.isSecureContext);
    w.d.blocked = !!warn.card;
    return `<p class="mut">Get the device into pairing mode. It will join your Wi-Fi and then call this app.</p>
    <ol class="wiz-list">
      <li><b>Power it on</b> and let it finish starting.</li>
      <li><b>Put it in pairing mode:</b> hold its Wi-Fi / reset button until it starts advertising over Bluetooth. How that looks depends on the model, so check its manual if you are unsure.</li>
      <li><b>Stay close</b> to it with Bluetooth switched on, in Chrome or Edge.</li>
    </ol>
    ${warn.card ? `<div class="card notice">${warn.card}</div>` : ''}
    <p class="mut wiz-note">A fountain or purifier has no Wi-Fi of its own. Add it with <b>Add through another device (relay)</b> instead.</p>`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    { label: 'Next', action: 'wiz-next', primary: true, disabled: w.d.blocked },
  ],
};

const networkStep = {
  label: 'Network',
  async enter(w) {
    w.d.info = w.d.info || (await api('info').catch(() => ({})));
    if (w.d.server === undefined) w.d.server = w.d.info.api_url || '';
    if (w.d.tz === undefined) w.d.tz = String(-new Date().getTimezoneOffset() / 60);
    paint();
  },
  render(w) {
    const warns = provisionUrlWarning(w.d.server || '')
      .map(h => `<div class="card notice">${h}</div>`)
      .join('');
    return `<p class="mut">The network the device will join, and the address it will call. The password goes from this page straight to the device over Bluetooth. It is not sent to LocalPaw or anyone else.</p>
    <label class="mut field-label">Wi-Fi name (SSID)</label>
    <input data-input="wiz-field" data-field="ssid" value="${esc(w.d.ssid || '')}" autocomplete="off">
    <label class="mut field-label">Wi-Fi password</label>
    <input data-input="wiz-field" data-field="pass" type="password" value="${esc(w.d.pass || '')}" autocomplete="off">
    <label class="mut field-label">Server address the device will call</label>
    <input data-input="wiz-field" data-field="server" value="${esc(w.d.server || '')}">
    <div id="wizUrlWarn">${warns}</div>
    <details class="adv"><summary>Time zone</summary>
      <p class="mut">The device has no clock settings of its own, so it takes this offset. The detected one is selected.</p>
      <select data-input="wiz-field" data-field="tz">${tzOptions(Number(w.d.tz))}</select></details>`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    {
      label: 'Next',
      action: 'wiz-next',
      primary: true,
      disabled: !(w.d.ssid && w.d.pass && w.d.server),
    },
  ],
};

function progressHtml(w) {
  const cur = stageIndex(w.d.stage || 'choose');
  const pct = w.d.phase === 'found' ? 100 : STAGES[Math.max(cur, 0)][2];
  const items = STAGES.map(([, label], k) => {
    const state = w.d.phase === 'found' || k < cur ? 'done' : k === cur ? 'now' : '';
    const mark = state === 'done' ? icon('check') : state === 'now' ? '●' : '○';
    return `<li class="${state}"><span aria-hidden="true">${mark}</span> ${esc(label)}</li>`;
  }).join('');
  return `<div class="wiz-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div>
    <ul class="wiz-stages">${items}</ul>`;
}

const runStep = {
  label: 'Provision',
  render(w) {
    const d = w.d;
    const log = (d.log || []).join('\n');
    const logHtml = log
      ? `<details class="adv"><summary>Details</summary><pre class="wiz-log">${esc(log)}</pre></details>`
      : '';
    if (d.phase === 'running' || d.phase === 'waiting') {
      return `${progressHtml(w)}<p class="wiz-status" role="status">${esc(d.status || '')}</p>
        ${d.phase === 'running' && (d.stage || 'choose') === 'choose' ? '<p class="mut">Your browser will ask which device to use. Pick the one named <b>Petkit…</b></p>' : ''}${logHtml}`;
    }
    if (d.phase === 'failed') {
      return `<div class="card notice"><b>That did not work.</b><p style="margin:6px 0 0">${esc(d.status || 'The device did not respond.')}</p></div>
        <p class="mut">Check that it is still in pairing mode and close enough, then try again.</p>${logHtml}`;
    }
    if (d.phase === 'stalled') {
      return `<div class="card notice"><b>The device was configured, but has not called LocalPaw yet.</b>
        <p style="margin:6px 0 0">It can take a few minutes to restart and join Wi-Fi. If it never appears, the Wi-Fi details may be wrong, or the server address cannot be reached from the device's network. A device that was already online and sending heartbeats cannot be told apart from the others, so check the Devices page.</p></div>${logHtml}`;
    }
    return `<p>Ready. When you press <b>Start</b>, your browser opens its Bluetooth prompt: choose the device, and keep it close until this finishes. It takes about a minute.</p>
      <ul class="wiz-sum"><li>Wi-Fi: <b>${esc(w.d.ssid)}</b></li><li>Server: <b>${esc(w.d.server)}</b></li></ul>`;
  },
  nav(w) {
    const p = w.d.phase;
    if (p === 'running' || p === 'waiting')
      return [{ label: 'Working…', action: '', disabled: true }];
    if (p === 'failed')
      return [
        { label: 'Back', action: 'wiz-back' },
        { label: 'Try again', action: 'wiz-start', primary: true },
      ];
    if (p === 'stalled')
      return [
        { label: 'Close', action: 'wiz-cancel' },
        { label: 'Keep waiting', action: 'wiz-watch', primary: true },
      ];
    return [
      { label: 'Back', action: 'wiz-back' },
      { label: 'Start', action: 'wiz-start', primary: true },
    ];
  },
};

const doneStep = {
  label: 'Done',
  render(w) {
    const f = w.d.found;
    return `<div class="wiz-done"><div class="big" aria-hidden="true">${icon('paw')}</div>
      <h3>${f ? esc(f.name) + ' is connected' : 'Device connected'}</h3>
      <p class="mut">${f && f.isNew ? `It registered as #${esc(f.id)}.` : 'It reconnected.'} Its card is on the Devices page.</p></div>`;
  },
  nav: w => [
    { label: 'Add another', action: 'wiz-again' },
    { label: 'Open device', action: 'wiz-open', primary: true, disabled: !w.d.found },
  ],
};

// A new run starts here: the engine reports into the wizard through this.
function reporter() {
  return {
    status(t) {
      W.d.status = String(t).trim();
      if (isOn(runStep)) paint();
    },
    log(line) {
      (W.d.log = W.d.log || []).push(line);
    },
    stage(name) {
      W.d.stage = name;
      if (isOn(runStep)) paint();
    },
    reset() {
      W.d.log = [];
      W.d.status = '';
      W.d.stage = 'choose';
    },
    done(heard) {
      W.d.heard = heard;
    },
    fail() {},
  };
}

async function startProvision() {
  const d = W.d;
  d.phase = 'running';
  d.found = null;
  paint();
  const ok = await runProvision(
    { ssid: d.ssid, pwd: d.pass, server: d.server, timezone: d.tz },
    reporter(),
  );
  if (!dlg() || !dlg().open) return; // closed while it ran
  if (!ok) {
    d.phase = 'failed';
    paint();
    return;
  }
  await startWatching();
}

// The engine is finished once the device has been told. It is only *added* when it first calls
// LocalPaw, either as a new device or, for one we already know, with a newer heartbeat than before.
async function startWatching() {
  const d = W.d;
  d.phase = 'waiting';
  d.stage = 'appear';
  d.status = 'Configured. Waiting for the device to restart and call LocalPaw…';
  paint();
  const before = await api('devices');
  const startedAt = Date.now() / 1000;
  const lastSeen = x => x.last_heartbeat || x.last_seen || 0;
  const known = new Map((Array.isArray(before) ? before : []).map(x => [x.id, x]));
  // A device we already knew only counts as "back" if it was offline or quiet when we started
  // waiting. Every other device heartbeats every few seconds, so "any newer heartbeat" would report
  // success for a device that has nothing to do with this set-up.
  const wasQuiet = x => !x.online || startedAt - lastSeen(x) > 120;
  let tries = 0;
  stopWatch();
  W.watcher = setInterval(async () => {
    tries++;
    const ds = await api('devices').catch(() => []);
    const list = Array.isArray(ds) ? ds : [];
    const fresh = list.find(x => !known.has(x.id));
    const back = list.find(x => {
      const was = known.get(x.id);
      return was && wasQuiet(was) && lastSeen(x) > startedAt;
    });
    const hit = fresh || back;
    if (hit) {
      stopWatch();
      d.found = { id: hit.id, name: hit.name, isNew: !!fresh };
      d.phase = 'found';
      goTo(W.i + 1);
    } else if (tries > 36) {
      // about three minutes
      stopWatch();
      d.phase = 'stalled';
      paint();
    }
  }, 5000);
}
function stopWatch() {
  if (W.watcher) clearInterval(W.watcher);
  W.watcher = null;
}

// ---- the relay method ------------------------------------------------------------------------
const relayPickStep = {
  label: 'Relay device',
  async enter(w) {
    // Only a feeder or litter box can relay: a fountain or purifier is what gets relayed.
    const cs = await api('cards').catch(() => []);
    w.d.parents = (Array.isArray(cs) ? cs : []).filter(
      c => c.kind === 'device' && (c.category === 'feeder' || c.category === 'litter'),
    );
    paint();
  },
  render(w) {
    const list = w.d.parents;
    if (!list) return '<p class="mut">Loading…</p>';
    if (!list.length)
      return '<p class="mut">No device is connected yet to relay for it. Set one up over Bluetooth first.</p>';
    return `<p class="mut">A fountain or purifier talks Bluetooth only. Pick the feeder or litter box, within Bluetooth range of it, that will pass its messages on.</p>
      ${list
        .map(
          x => `<button class="opt${String(w.d.parent) === String(x.id) ? ' on' : ''}" data-action="wiz-pick" data-id="${esc(x.id)}">
            <b>${esc(x.name)}</b> <span class="mut">${esc(x.type.toUpperCase())} · #${esc(x.id)} · ${x.online ? 'online' : 'offline'}${x.last_seen ? ' · heard ' + esc(relTime(x.last_seen)) : ''}</span>
            ${x.mqtt ? '' : '<span class="mut">Talks HTTP only: it passes on readings, but cannot carry commands.</span>'}</button>`,
        )
        .join('')}`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    { label: 'Next', action: 'wiz-next', primary: true, disabled: !w.d.parent },
  ],
};

const BLE_TYPES = [
  ['ctw3', 'EverSweet Max Cordless (CTW3)'],
  ['ctw2', 'EverSweet Solo 2 (CTW2)'],
  ['w5', 'EverSweet 3 Pro / Solo (W5)'],
  ['w4', 'EverSweet (W4)'],
  ['k3', 'Pura Air spray (K3)'],
];
const HOWS = [
  ['import', 'Import from PetKit'],
  ['move', 'Move one I already added'],
  ['hand', 'Enter by hand'],
];
const postJson = (path, body) =>
  api(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
const helpText = text => `<span class="mut wiz-help">${esc(text)}</span>`;

// Which accessories are registered under a different device, so one can be moved here. A K3 is
// excluded: it is linked from its litter box, not relayed.
function movable(w) {
  return (w.d.devices || [])
    .filter(x => String(x.id) !== String(w.d.parent))
    .flatMap(x => (x.ble || []).filter(b => b.type !== 'k3').map(b => ({ ...b, from: x })));
}

const relayAccessoryStep = {
  label: 'Accessory',
  async enter(w) {
    w.d.how = w.d.how || 'import';
    w.d.note = '';
    const ds = await api('devices').catch(() => []);
    w.d.devices = Array.isArray(ds) ? ds : [];
    const p = w.d.devices.find(x => String(x.id) === String(w.d.parent));
    w.d.parentName = p ? p.name : 'the device';
    paint();
  },
  render(w) {
    const how = w.d.how;
    const tabs = `<div class="viewswitch wiz-how" role="tablist" aria-label="How to add it">${HOWS.map(
      ([k, label]) =>
        `<button role="tab" class="${k === how ? 'on' : ''}" aria-selected="${k === how}" data-action="wiz-how" data-how="${k}">${esc(label)}</button>`,
    ).join('')}</div>`;
    const note = w.d.note ? `<p class="wiz-status" role="status">${esc(w.d.note)}</p>` : '';
    const busy = w.d.busy ? ' disabled' : '';
    let main = '';
    if (how === 'import') {
      main = `<p class="mut">Asks PetKit which accessories <b>${esc(w.d.parentName)}</b> owns, and copies each one's Bluetooth address and pairing secret across. It only works for a device that is in your PetKit account, and it asks PetKit only when you press the button.</p>
        <button class="act primary" data-action="wiz-import"${busy}>${w.d.busy ? 'Asking PetKit…' : 'Import from PetKit'}</button>${note}`;
    } else if (how === 'move') {
      const rows = movable(w);
      main = rows.length
        ? `<p class="mut">These are already known to LocalPaw but relayed by another device. Move one to <b>${esc(w.d.parentName)}</b> when it is the device in Bluetooth range of the accessory. Only the link changes. Only one device should relay it.</p>
          <table class="stbl"><tbody>${rows
            .map(
              b => `<tr><td><b>${esc(b.type.toUpperCase())}</b> <span class="mut">#${esc(b.id)}</span></td>
              <td><code>${esc(b.mac)}</code></td><td class="mut">relayed by ${esc(b.from.name || b.from.type)}</td>
              <td><button class="act" data-action="wiz-move" data-id="${esc(b.id)}"${busy}>Relay through ${esc(w.d.parentName)}</button></td></tr>`,
            )
            .join('')}</tbody></table>${note}`
        : `<p class="mut">No accessory is registered under another device.</p>${note}`;
    } else {
      const v = k => esc(w.d[k] || '');
      main = `<p class="mut">Only if PetKit cannot supply them. You need the accessory's <b>Bluetooth address</b> and its <b>pairing secret</b>, both from the accessory itself or PetKit's app. There is no way to work them out here, and the accessory refuses the connection without the right secret.</p>
        <label class="mut field-label">Accessory</label>
        <select data-input="wiz-field" data-field="ble_type"><option value="">Choose…</option>${BLE_TYPES.map(([k, l]) => `<option value="${k}"${w.d.ble_type === k ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>
        <label class="mut field-label">Bluetooth address (MAC)</label>
        <input data-input="wiz-field" data-field="mac" value="${v('mac')}" placeholder="AA:BB:CC:DD:EE:FF" autocomplete="off">
        <label class="mut field-label">Pairing secret</label>
        <input data-input="wiz-field" data-field="secret" value="${v('secret')}" placeholder="from the accessory" autocomplete="off">
        ${helpText('Eight bytes, written into the accessory once and kept until a factory reset. PetKit’s cloud generates it the first time the app sets the fountain up, and the accessory refuses any other, so one that has been through PetKit’s app needs THAT secret. A factory-fresh accessory has none and accepts eight zero bytes.')}
        <label class="mut field-label">Name it (optional)</label>
        <input data-input="wiz-field" data-field="sn" value="${v('sn')}" placeholder="serial or a label" autocomplete="off">
        <details class="adv"><summary>Advanced</summary>
          <label class="mut field-label">Identifier</label>
          <input data-input="wiz-field" data-field="ble_id" value="${v('ble_id')}" placeholder="chosen for you">
          ${helpText('A number this app uses for the accessory; it becomes its Home Assistant device id. Leave it blank unless you want to reuse the id PetKit’s app gave it.')}
          <label class="mut field-label">Poll interval</label>
          <input data-input="wiz-field" data-field="interval" value="${esc(w.d.interval || '240')}">
          ${helpText('How often the relay reads the accessory. 240 is what PetKit sends. On the one D4 we have captured it behaved as minutes, so a reading about every 4 hours; lower it for fresher readings.')}
          <label class="mut field-label">Scan type</label>
          <input data-input="wiz-field" data-field="scan_type" value="${v('scan_type')}" placeholder="default">
          ${helpText('The number the relay is told to scan for. Leave blank for the default of the model you chose, and say which value worked if you change it.')}
        </details>${note}`;
    }
    return `${tabs}${main}`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    w.d.how === 'hand'
      ? {
          label: w.d.busy ? 'Adding…' : 'Add accessory',
          action: 'wiz-pair',
          primary: true,
          disabled: !(w.d.ble_type && w.d.mac) || w.d.busy,
        }
      : { label: 'Close', action: 'wiz-cancel' },
  ],
};

const relayDoneStep = {
  label: 'Done',
  render(w) {
    return `<div class="wiz-done"><div class="big" aria-hidden="true">${icon('paw')}</div>
      <h3>Accessory added</h3>
      <p class="mut">${esc(w.d.result || '')}</p>
      <p class="mut">${esc(w.d.parentName || 'The device')} reads it over Bluetooth. A device that polls over HTTP picks up its new list on its next fetch, which can be up to a few minutes.</p></div>`;
  },
  nav: () => [
    { label: 'Add another', action: 'wiz-relay-again' },
    { label: 'Open the device', action: 'wiz-relay-open', primary: true },
  ],
};

// An action in the accessory step: run it, say what happened, move to Done on success.
async function accessoryAction(run) {
  const d = W.d;
  d.busy = true;
  d.note = '';
  paint();
  let r;
  try {
    r = await run();
  } catch (e) {
    r = { error: String(e) };
  }
  d.busy = false;
  if (!dlg() || !dlg().open) return;
  const fail = text => {
    d.note = text;
    paint();
  };
  if (r.error) return fail('Error: ' + r.error);
  if (r.account_unknown)
    return fail(
      'PetKit does not know this device: it was never added to your PetKit account, so it cannot say which accessories it owns. Import on a device that is in your account (a litter box or feeder set up with the PetKit app), then move the accessory here. Or enter it by hand.',
    );
  if (r.imported === 0) return fail('PetKit has no new accessories for this device.');
  const refused = (r.results || []).filter(
    x => !['imported', 'updated', 'unchanged'].includes(x.outcome),
  );
  d.result =
    r.imported != null
      ? `Imported ${r.imported} accessor${r.imported === 1 ? 'y' : 'ies'}${refused.length ? `, ${refused.length} skipped: ${refused.map(x => x.outcome).join('; ')}` : ''}.`
      : r.note || 'It is registered.';
  loadDevices();
  goTo(W.i + 1);
}

// ---- the Bluetooth proxy method ---------------------------------------------------------------------------
// An accessory read directly through an ESPHome Bluetooth proxy: no PetKit device relays for it. Four
// steps: hear it (a scan through the proxy), say which secret it uses, test the connection for real, add it.
// Nothing is saved until the test has passed, and an accessory LocalPaw already knows is switched over
// rather than added a second time (its stored secret never travels to the panel).

//: What `/api/ble/proxy` last said; null until asked. The "How" step asks, so it can disable this method
//: with the reason instead of failing three steps in.
let PROXY = null;
async function refreshProxy() {
  PROXY = await api('ble/proxy').catch(() => ({
    configured: false,
    connected: false,
    error: 'could not ask the add-on',
  }));
}
const normMac = m =>
  String(m || '')
    .replace(/[^0-9a-f]/gi, '')
    .toUpperCase();
const BLE_MODELS = [
  ['ctw3', 'EverSweet Max Cordless (CTW3)'],
  ['ctw2', 'EverSweet Solo 2 (CTW2)'],
  ['w5', 'EverSweet 3 Pro / Solo (W5)'],
  ['w4', 'EverSweet (W4)'],
];
const modelSelect = (cur, field = 'ble_type') =>
  `<select data-input="wiz-field" data-field="${field}"><option value="">Choose…</option>${BLE_MODELS.map(
    ([k, l]) => `<option value="${k}"${cur === k ? ' selected' : ''}>${esc(l)}</option>`,
  ).join('')}</select>`;

async function proxyScan(w) {
  w.d.scanning = true;
  w.d.scanError = '';
  paint();
  const r = await api('ble/proxy/scan?seconds=8');
  if (!dlg() || !dlg().open) return;
  w.d.scanning = false;
  if (r.error) {
    w.d.scanError = r.error;
    w.d.found = [];
  } else {
    w.d.found = r.devices || [];
    w.d.heard = r.heard;
  }
  paint();
}

const proxyFindStep = {
  label: 'Find it',
  async enter(w) {
    if (w.d.found === undefined) await proxyScan(w);
  },
  render(w) {
    const d = w.d;
    if (d.scanning)
      return `<p class="wiz-status" role="status">Listening through ${esc((PROXY && PROXY.name) || 'the proxy')} for about 8 seconds…</p>
        <p class="mut">Make sure the accessory is powered, and not connected to a phone or another app: it accepts one connection at a time.</p>`;
    const list = (d.found || [])
      .map(
        x => `<button class="opt${normMac(d.mac) === normMac(x.mac) ? ' on' : ''}" data-action="wiz-proxy-pick" data-mac="${esc(x.mac)}">
        <span class="optrow"><span><b>${esc(x.name || x.mac)}</b>
        <span class="mut">${esc(x.mac)} · signal ${esc(x.rssi)} dBm${x.via ? ' · heard by ' + esc(x.via) : ''}${x.known_id ? ' · already in LocalPaw, will be switched to the proxy' : ''}</span></span>
        ${x.ble_type ? `<span class="tag">${esc(x.ble_type.toUpperCase())}</span>` : ''}</span></button>`,
      )
      .join('');
    const hand = `<details class="adv"${d.found && d.found.length ? '' : ' open'}><summary>Not listed? Enter it by hand</summary>
        <label class="mut field-label">Model</label>${modelSelect(d.ble_type)}
        <label class="mut field-label">Bluetooth address (MAC)</label>
        <input data-input="wiz-field" data-field="mac" value="${esc(d.mac || '')}" placeholder="AA:BB:CC:DD:EE:FF" autocomplete="off"></details>`;
    return `${d.scanError ? `<div class="card notice">${esc(d.scanError)}</div>` : ''}
      ${
        list
          ? `<p class="mut">PetKit accessories this proxy can hear, strongest first. Pick yours.</p>${list}`
          : d.scanError
            ? ''
            : `<p class="mut">${d.heard === 0 ? 'The proxy heard no Bluetooth device at all. Another client (Home Assistant, for one) may hold its advertisement listener, so it can be unable to scan while still able to connect: enter the accessory by hand below, and it will be tried directly.' : 'The proxy heard no PetKit accessory. Bring it closer, check the accessory is powered and free, then scan again.'}</p>`
      }${hand}`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    { label: 'Scan again', action: 'wiz-proxy-rescan', disabled: w.d.scanning },
    {
      label: 'Next',
      action: 'wiz-next',
      primary: true,
      disabled: w.d.scanning || !(w.d.ble_type && normMac(w.d.mac).length === 12),
    },
  ],
};

const proxySecretStep = {
  label: 'Secret',
  render(w) {
    const d = w.d;
    if (d.known_id)
      return `<p>LocalPaw already holds this accessory's pairing secret (from your PetKit account or an earlier entry), so there is nothing to type. Next, it is tested through the proxy before anything changes.</p>`;
    return `<p class="mut">An accessory accepts a connection only from someone who knows its pairing secret. PetKit's cloud makes it the first time the PetKit app sets the fountain up.</p>
      ${d.ble_type ? '' : `<label class="mut field-label">Model</label>${modelSelect(d.ble_type)}`}
      <label class="mut field-label">Pairing secret</label>
      <input data-input="wiz-field" data-field="secret" value="${esc(d.secret || '')}" placeholder="hexadecimal, from the PetKit account" autocomplete="off">
      <p class="mut wiz-note">Leave it empty only for a factory-fresh accessory, which accepts a blank secret. One that has been through the PetKit app needs its own, and it can be added through a PetKit device first (Add through another device, then Import from PetKit) and switched to the proxy afterwards. LocalPaw never writes a new secret into an accessory.</p>`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    { label: 'Next', action: 'wiz-next', primary: true, disabled: !w.d.ble_type },
  ],
};

async function proxyTest(w) {
  const d = w.d;
  d.test = { phase: 'running' };
  d.finishError = '';
  paint();
  const body = d.known_id
    ? { petkit_id: d.known_id }
    : { ble_type: d.ble_type, mac: d.mac, secret: d.secret || '' };
  const r = await postJson('ble/proxy/probe', body);
  if (!dlg() || !dlg().open) return;
  d.test = r.ok
    ? { phase: 'ok', reading: r.reading }
    : { phase: 'fail', error: r.error || 'it did not answer' };
  paint();
}

// Up to six of what it reported, the useful ones first, as `batteryPercent 100` and so on.
const READING_FIRST = [
  'batteryPercent',
  'filterPercent',
  'powerStatus',
  'mode',
  'lackWarning',
  'filterWarning',
];
function readingSummary(reading) {
  const flat = [];
  for (const section of Object.values(reading || {}))
    for (const [k, v] of Object.entries(section || {}))
      if (typeof v === 'number' || typeof v === 'string') flat.push([k, v]);
  const rank = k => {
    const i = READING_FIRST.indexOf(k);
    return i < 0 ? READING_FIRST.length : i;
  };
  return flat
    .sort((x, y) => rank(x[0]) - rank(y[0]))
    .slice(0, 6)
    .map(([k, v]) => `<li><span class="mut">${esc(k)}</span> <b>${esc(v)}</b></li>`)
    .join('');
}

const proxyTestStep = {
  label: 'Test',
  async enter(w) {
    if (!w.d.test || w.d.test.phase === 'fail') await proxyTest(w);
  },
  render(w) {
    const t = w.d.test || {};
    if (t.phase === 'running' || !t.phase)
      return `<p class="wiz-status" role="status">Connecting through the proxy, checking the pairing secret and asking for a reading…</p>
        <p class="mut">This can take up to half a minute. Nothing has been saved yet.</p>`;
    if (t.phase === 'fail')
      return `<div class="card notice"><b>That did not work.</b><p style="margin:6px 0 0">${esc(t.error)}</p></div>
        <p class="mut">Nothing was changed. Fix the cause, then try again.</p>`;
    return `<p class="wiz-status" role="status">It answered. The proxy can reach the accessory and the secret is right.</p>
      <ul class="wiz-sum">${readingSummary(t.reading)}</ul>
      ${w.d.finishError ? `<div class="card notice">${esc(w.d.finishError)}</div>` : ''}
      <p class="mut">${
        w.d.known_id
          ? 'Adding it switches this accessory from its PetKit device to the proxy, and tells that device to stop scanning for it.'
          : 'Adding it saves the accessory and reads it through the proxy from now on.'
      }</p>`;
  },
  nav: w => {
    const p = (w.d.test || {}).phase;
    if (p === 'ok')
      return [
        { label: 'Back', action: 'wiz-back' },
        {
          label: w.d.finishing ? 'Adding…' : 'Add it',
          action: 'wiz-proxy-finish',
          primary: true,
          disabled: !!w.d.finishing,
        },
      ];
    if (p === 'fail')
      return [
        { label: 'Back', action: 'wiz-back' },
        { label: 'Try again', action: 'wiz-proxy-test', primary: true },
      ];
    return [{ label: 'Testing…', action: '', disabled: true }];
  },
};

const proxyDoneStep = {
  label: 'Done',
  render(w) {
    const a = w.d.added || {};
    return `<div class="wiz-done"><div class="big" aria-hidden="true">${icon('paw')}</div>
      <h3>${esc(a.name || 'Accessory')} is read through the proxy</h3>
      <p class="mut">${a.switched ? 'It was switched from its PetKit device.' : 'It was added.'} LocalPaw reads it now and then on its poll interval; the Read now button takes a reading straight away.</p></div>`;
  },
  nav: () => [
    { label: 'Add another', action: 'wiz-proxy-again' },
    { label: 'Open it', action: 'wiz-proxy-open', primary: true },
  ],
};

async function proxyFinish() {
  const d = W.d;
  d.finishing = true;
  d.finishError = '';
  paint();
  const r = d.known_id
    ? await postJson('ble/' + encodeURIComponent(d.known_id) + '/transport', {
        transport: 'direct',
      })
    : await postJson('ble', {
        ble_type: d.ble_type,
        mac: d.mac,
        secret: d.secret || '',
        transport: 'direct',
      });
  d.finishing = false;
  if (!dlg() || !dlg().open) return;
  if (r.error) {
    d.finishError = 'Error: ' + r.error;
    paint();
    return;
  }
  const acc = (r.accessories || []).find(x => normMac(x.mac) === normMac(d.mac));
  d.added = {
    id: acc ? acc.petkit_id : d.known_id,
    name: acc ? acc.name : '',
    switched: !!d.known_id,
  };
  loadDevices();
  goTo(W.i + 1);
}

onAction('wiz-proxy-pick', el => {
  const x = (W.d.found || []).find(f => f.mac === el.dataset.mac);
  if (!x) return;
  W.d.mac = x.mac;
  W.d.ble_type = x.ble_type || W.d.ble_type || '';
  W.d.known_id = x.known_id || null;
  W.d.secret = '';
  W.d.test = null;
  paint();
});
onAction('wiz-proxy-rescan', () => {
  W.d.found = undefined;
  proxyScan(W);
});
onAction('wiz-proxy-test', () => proxyTest(W));
onAction('wiz-proxy-finish', () => proxyFinish());
onAction('wiz-proxy-again', () => {
  const { brand, method } = W;
  W = fresh();
  W.brand = brand;
  W.method = method;
  goTo(2);
});
onAction('wiz-proxy-open', () => {
  const id = W.d.added && W.d.added.id;
  close();
  if (id) openDevice('a' + id);
});

// ---- Petlibro (experimental, ADR-0013): redirect the device to LocalPaw, then enrol it -----------
let PL = null;
async function refreshPetlibro() {
  PL = await api('petlibro').catch(() => ({ enabled: false, error: 'could not ask the add-on' }));
}
const PL_PREFIXES = ['WF01', 'WF02', 'WF03', 'WF04', 'AF01', 'AF03', 'AF04', 'AF05', 'AF06'];
const plSerial = v => String(v || '').trim();
// A Luma litter box has no serial prefix we know, so the owner says it is one (status only, early beta).
const plSerialOk = (v, luma = false) =>
  plSerial(v).length >= 8 && (luma || PL_PREFIXES.includes(plSerial(v).toUpperCase().slice(0, 4)));
const plRule = d =>
  `-s <DEVICE-IP>/32 -p tcp --dport 1883 -j DNAT --to-destination <LOCALPAW-HOST-IP>:${(PL && PL.port) || 18830}`;

const plRedirectStep = {
  label: 'Redirect',
  async enter() {
    await refreshPetlibro();
    paint();
  },
  render() {
    const p = PL || {};
    if (p.mode === 'existing')
      return `<p>LocalPaw is a client of the broker your Petlibro devices already use (<code>${esc((p.broker || {}).host || '')}:${esc((p.broker || {}).port || '')}</code>), so there is no port to map and nothing to redirect. ${p.listening ? 'It is connected to that broker.' : '<b>It is not connected to that broker yet</b>: check the address, user and password in the add-on options.'}</p>
      <ol class="wiz-list">
        <li>The device must already reach that broker as it does today (your DNS override or router rule for <code>mqtt.us.petlibro.com</code> stays as it is).</li>
        <li>The broker's user for LocalPaw must be allowed to read <code>dl/#</code> and publish to the devices' <code>dl/…/sub</code> topics.</li>
        <li>Next, give LocalPaw the device's serial number. It listens to that serial only, and only for a short time.</li>
      </ol>`;
    return `<p>A Petlibro device dials <code>mqtt.us.petlibro.com</code> on port <b>1883</b>. LocalPaw listens on its own port, <b>${esc(p.port || 18830)}</b>, so the device's traffic has to be redirected there. LocalPaw never changes your router or DNS itself.</p>
      <ol class="wiz-list">
        <li><b>Remove the DNS override</b> that points <code>mqtt.us.petlibro.com</code> at Home Assistant. If the device and Home Assistant are on the same network, the device would otherwise talk straight to Home Assistant's port 1883 (the Mosquitto add-on) and never cross the router.</li>
        <li><b>Add a redirect on your router</b> for that one device, and keep its internet blocked for everything else:
          <pre class="wiz-code" tabindex="0">${esc(plRule())}</pre>
          <button class="act ghost" data-action="copy-url" data-url="${esc(plRule())}">Copy</button>
          <span class="mut">Replace the two placeholders. Most routers can do this: look for source-based port forwarding or DNAT. On UniFi use a Custom NAT rule (Destination NAT), not Port Forwarding, plus a Masquerade rule if the device and Home Assistant share a network; DOCS.md has the full steps.</span></li>
        <li>Power-cycle the device once the rule is in, so it reconnects (with a backup battery, take the battery out too).</li>
      </ol>
      <p class="mut wiz-note">Experimental: the protocol is taken from another project's published notes and has been checked on one Dockstream 2 Cordless so far. Readings and the pump and light switches (in Home Assistant) work; more is coming. Timezone the device will follow: ${esc(p.timezone || 'unknown')}.</p>`;
  },
  nav: () => [
    { label: 'Back', action: 'wiz-back' },
    { label: 'I have done this', action: 'wiz-next', primary: true },
  ],
};

const plSerialStep = {
  label: 'Serial',
  render(w) {
    const v = plSerial(w.d.pl_serial);
    const luma = !!w.d.pl_luma;
    const model =
      v && !plSerialOk(v, luma)
        ? '<span class="mut">That does not look like a Petlibro serial number.</span>'
        : '';
    const lumaNote = luma
      ? `<div class="card notice"><b>Luma litter box: status only, early beta.</b>
          <p style="margin:6px 0 0">It shows what the Luma reports (activity, visits, waste bin, filter) and is sent nothing that moves it. It has not been tried on a cat here. It falls back to plain MQTT on port 1883 when port 8883 is refused, so the router needs <b>two</b> rules for this device only: redirect TCP 1883 to LocalPaw and <b>reject</b> TCP 8883. <b>Do not reject 8883 without the 1883 redirect</b>: it would then send its login and short-lived storage keys unencrypted over the internet. No DNS override is needed.</p></div>`
      : '';
    return `<p class="mut">LocalPaw accepts only a device it was told to expect. Type the serial number printed on the device (or shown in the Petlibro app).</p>
      <label class="mut field-label">Serial number</label>
      <input data-input="wiz-field" data-field="pl_serial" value="${esc(w.d.pl_serial || '')}" placeholder="WF01…" autocomplete="off" spellcheck="false">
      ${model}
      <p><button class="act ghost" data-action="pl-luma" aria-pressed="${luma}">${luma ? '✓ ' : ''}This is a Luma litter box</button></p>
      ${lumaNote}
      <p class="mut wiz-note">On the next step LocalPaw opens a two-minute window for exactly this serial. The device's own login is learned the first time it connects and is never shown again.</p>`;
  },
  nav: w => [
    { label: 'Back', action: 'wiz-back' },
    {
      label: 'Wait for it',
      action: 'pl-start',
      primary: true,
      disabled: !plSerialOk(w.d.pl_serial, w.d.pl_luma),
    },
  ],
};

function plDevice() {
  const serial = plSerial(W.d.pl_serial).toUpperCase();
  return ((PL && PL.devices) || []).find(x => x.serial.toUpperCase() === serial);
}
async function plWatch(w) {
  const d = w.d;
  d.pl_watch = true;
  while (dlg() && dlg().open && W.method && W.method.id === 'petlibro-local' && d.pl_waiting) {
    await refreshPetlibro();
    const dev = plDevice();
    if (dev && dev.enrolled && dev.last_seen) {
      d.pl_waiting = false;
      d.pl_found = dev;
      loadDevices();
      paint();
      goTo(W.i + 1);
      break;
    }
    if (PL && PL.enrolment && !PL.enrolment.open) {
      d.pl_waiting = false;
      d.pl_error =
        'No device connected in time. Check the redirect rule, that the DNS override is gone, and that you power-cycled the device, then try again.';
    }
    paint();
    await new Promise(r => setTimeout(r, 2000));
  }
  d.pl_watch = false;
}
const plConnectStep = {
  label: 'Connect',
  render(w) {
    const d = w.d;
    if (d.pl_error)
      return `<div class="card notice"><b>Not yet.</b><p style="margin:6px 0 0">${esc(d.pl_error)}</p></div>`;
    const left =
      PL && PL.enrolment && PL.enrolment.open ? Math.round(PL.enrolment.seconds_left) : 0;
    return `<p class="wiz-status" role="status">Waiting for ${esc(plSerial(d.pl_serial).toUpperCase())} to connect… ${left ? left + ' s left' : ''}</p>
      <p class="mut">Power-cycle the device now if you have not. ${PL && PL.mode === 'existing' ? `LocalPaw is on the broker at ${esc((PL.broker || {}).host || '')} and will listen to only this serial.` : `LocalPaw is listening on port ${esc((PL && PL.port) || 18830)} and will accept only this serial.`}</p>`;
  },
  nav: w => [
    { label: 'Cancel', action: 'pl-cancel' },
    ...(w.d.pl_error ? [{ label: 'Try again', action: 'pl-start', primary: true }] : []),
  ],
};

const plDoneStep = {
  label: 'Done',
  render(w) {
    const dev = w.d.pl_found || {};
    const r = Object.entries(dev.readings || {})
      .slice(0, 6)
      .map(([k, v]) => `<li><span class="mut">${esc(k)}</span> <b>${esc(v)}</b></li>`)
      .join('');
    return `<div class="wiz-done"><div class="big" aria-hidden="true">${icon('paw')}</div>
      <h3>${esc(dev.model || 'Your Petlibro device')} is talking to LocalPaw</h3>
      ${r ? `<ul class="wiz-sum">${r}</ul>` : '<p class="mut">It has not reported readings yet; they arrive within a few seconds.</p>'}
      <p class="mut">Experimental. It appears on the Devices page and in Home Assistant.</p></div>`;
  },
  nav: () => [
    { label: 'Close', action: 'wiz-cancel' },
    { label: 'Open it', action: 'pl-open', primary: true },
  ],
};

onAction('pl-start', async () => {
  const d = W.d;
  d.pl_error = '';
  const r = await postJson('petlibro/enrol', {
    serial: plSerial(d.pl_serial).toUpperCase(),
    seconds: 120,
    ...(d.pl_luma ? { model: 'PLLB001' } : {}),
  });
  if (r.error) {
    d.pl_error = r.error;
    goTo(W.i);
    return;
  }
  d.pl_waiting = true;
  await refreshPetlibro();
  const at = stepsOf().indexOf(plConnectStep);
  if (W.i !== at) goTo(at);
  else paint();
  if (!d.pl_watch) plWatch(W);
});
onAction('pl-luma', () => {
  W.d.pl_luma = !W.d.pl_luma;
  paint();
});
onAction('pl-cancel', async () => {
  W.d.pl_waiting = false;
  await api('petlibro/enrol', { method: 'DELETE' });
  goTo(W.i - 1);
});
onAction('pl-open', () => {
  const dev = W.d.pl_found;
  close();
  if (dev) openDevice('p' + dev.serial);
});

// ---- the brands and their methods ----------------------------------------------------------
// A brand is a tile on the first step; `disabled` is the reason shown on one that is not built yet.
// The logo is `static/brands/<id>.png`, supplied by the owner like the device images; when the file
// is missing the tile shows the name alone. Brand names and logos belong to their owners and are
// used only to say what LocalPaw can talk to.
const BRANDS = [
  { id: 'petkit', name: 'PetKit' },
  { id: 'petlibro', name: 'Petlibro', tag: 'Experimental' },
  { id: 'tuya', name: 'Tuya', disabled: 'Coming soon' },
];

// A way of connecting a device of a brand. `disabled` is the reason shown on one that does not
// exist yet. A Bluetooth proxy becomes `steps: [...]` here; the rest of the wizard does not change.
const METHODS = [
  {
    id: 'ble-wifi',
    brand: 'petkit',
    icon: 'wifi',
    title: 'Set up over Bluetooth',
    desc: 'Send Wi-Fi details to a new feeder, litter box or fountain from this browser.',
    tag: 'Chrome / Edge',
    // Web Bluetooth needs a secure page AND Chrome or Edge. When this browser cannot do it, the
    // method is switched off here, on the choice, with the reason, instead of failing two steps in.
    unavailable() {
      const secure = window.isSecureContext;
      const warn = provisionWarning(
        !!(navigator.bluetooth && navigator.bluetooth.requestDevice),
        secure,
      );
      return warn.card
        ? { tag: secure ? 'Chrome / Edge only' : 'Needs HTTPS', html: warn.card }
        : null;
    },
    steps: [prepareStep, networkStep, runStep, doneStep],
  },
  {
    id: 'relay',
    brand: 'petkit',
    icon: 'swap',
    title: 'Add through another device (relay)',
    desc: 'A fountain or purifier that talks Bluetooth, through a feeder or litter box you already have.',
    steps: [relayPickStep, relayAccessoryStep, relayDoneStep],
  },
  {
    id: 'proxy',
    brand: 'petkit',
    icon: 'proxy',
    title: 'Add through a Bluetooth proxy',
    desc: 'An ESPHome Bluetooth proxy near the device. No PetKit device needed.',
    // Switched off, with the reason, until a proxy is configured and reachable.
    unavailable() {
      if (!PROXY) return { tag: 'Checking…', html: 'Looking for your Bluetooth proxy…' };
      if (!PROXY.configured)
        return {
          tag: 'Not set up',
          html: 'No Bluetooth proxy is configured. Set <b>Bluetooth proxy address</b> in this add-on’s Configuration (an ESP32 running ESPHome with <code>bluetooth_proxy: active: true</code> near the accessory), save and restart, then come back.',
        };
      if (!PROXY.connected)
        return {
          tag: 'Cannot reach it',
          html: `The proxy is set up but LocalPaw cannot use it: ${esc(PROXY.error)}.`,
        };
      return null;
    },
    steps: [proxyFindStep, proxySecretStep, proxyTestStep, proxyDoneStep],
  },
  {
    id: 'petlibro-local',
    brand: 'petlibro',
    icon: 'router',
    title: 'Point it at LocalPaw',
    desc: 'Redirect the device to LocalPaw at your router, then add it here. The pump and light can be switched from Home Assistant.',
    tag: 'Experimental',
    unavailable() {
      if (PL && PL.enabled) return null;
      return {
        tag: 'Turned off',
        html: 'Petlibro support is off. Set <code>petlibro_enabled</code> in the add-on options, map the Petlibro port under Network, then restart LocalPaw.',
      };
    },
    steps: [plRedirectStep, plSerialStep, plConnectStep, plDoneStep],
  },
  {
    id: 'redirect',
    brand: 'petkit',
    icon: 'web',
    title: 'Point a device that is already on Wi-Fi at LocalPaw',
    desc: 'For models with no Bluetooth set-up, using a DNS or router redirect.',
    disabled: 'Guide coming',
    steps: [],
  },
];

const brandStep = {
  label: 'Brand',
  render: () =>
    `<p class="mut">Which brand is the device?</p><div class="brandgrid">${BRANDS.map(
      b => `<button class="brand-tile" data-action="wiz-brand" data-id="${esc(b.id)}"${b.disabled ? ' disabled' : ''}>
        <span class="brand-logo-box"><img class="hide-on-error" src="static/brands/${esc(b.id)}.png" alt=""><b>${esc(b.name)}</b></span>
        <span class="brand-name">${esc(b.name)}</span>
        ${b.disabled || b.tag ? `<span class="tag">${esc(b.disabled || b.tag)}</span>` : ''}</button>`,
    ).join('')}</div>
    <p class="mut wiz-note">Brand names and logos belong to their owners. LocalPaw is independent and is not endorsed by them.</p>`,
  nav: () => [{ label: 'Close', action: 'wiz-cancel' }],
};

const methodStep = {
  label: 'How',
  async enter() {
    await Promise.all([refreshProxy(), refreshPetlibro()]);
    paint();
  },
  render: () =>
    `<p class="mut">How will this ${esc(W.brand ? W.brand.name : '')} device reach LocalPaw?</p>${METHODS.filter(
      m => W.brand && m.brand === W.brand.id,
    )
      .map(m => {
        const why = m.unavailable ? m.unavailable() : null;
        const off = m.disabled || why;
        const tag = m.disabled || (why && why.tag) || m.tag;
        return `<button class="opt" data-action="wiz-method" data-id="${esc(m.id)}"${off ? ' disabled' : ''}>
        <span class="optrow"><span class="optic" aria-hidden="true">${icon(m.icon)}</span><span><b>${esc(m.title)}</b><span class="mut">${esc(m.desc)}</span></span>
        ${tag ? `<span class="tag">${esc(tag)}</span>` : ''}</span></button>${why ? `<div class="card notice wiz-why">${why.html}</div>` : ''}`;
      })
      .join('')}`,
  nav: () => [{ label: 'Back', action: 'wiz-back' }],
};

// ---- the shell -------------------------------------------------------------------------------
// brand -> method -> that method's own steps; a step only exists once its choice is made
const stepsOf = () => [
  brandStep,
  ...(W.brand ? [methodStep] : []),
  ...(W.method ? W.method.steps : []),
];
const isOn = step => stepsOf()[W.i] === step;

function paint() {
  const d = dlg();
  if (!d || !d.open) return;
  const steps = stepsOf();
  const step = steps[W.i];
  // The stepper counts only the chosen method's own steps (the concept's way); brand and method are choices
  // made before it, so the dialog is titled for them until a method is picked.
  const lead = W.method ? steps.length - W.method.steps.length : steps.length;
  const path = steps.slice(lead);
  const at = W.i - lead;
  const stepper = document.getElementById('wizSteps');
  stepper.hidden = !W.method;
  stepper.innerHTML = path
    .map(
      (s, k) =>
        `<li${k === at ? ' aria-current="step"' : ''}${k < at ? ' data-done="1"' : ''}><span class="n">${k < at ? icon('check') : k + 1}</span><span>${esc(s.label)}</span></li>`,
    )
    .join('');
  document.getElementById('wizTitle').textContent = W.method
    ? W.method.title
    : W.brand
      ? 'How will it connect?'
      : 'Add a device';
  body().innerHTML = step.render(W);
  const last = W.method && at === path.length - 1;
  document.getElementById('wizNav').innerHTML = step
    .nav(W)
    .map(b => {
      const back = b.action === 'wiz-back';
      const next = b.primary && !last;
      return `<button class="act${b.primary ? ' primary' : ' ghost'}"${b.action ? ` data-action="${esc(b.action)}"` : ''}${b.disabled ? ' disabled' : ''}>${back ? icon('chevron-left') : ''}${esc(b.label)}${next ? icon('chevron-right') : ''}</button>`;
    })
    .join('');
}

async function goTo(i) {
  W.i = i;
  paint();
  const step = stepsOf()[i];
  if (step && step.enter) await step.enter(W);
  const b = body();
  if (b) b.focus();
}

function open() {
  W = fresh();
  const d = dlg();
  if (d && !d.open) d.showModal();
  goTo(0);
}
function close() {
  stopWatch();
  W = fresh(); // the Wi-Fi password goes with it
  const d = dlg();
  if (d && d.open) d.close();
}

onAction('open-add', open);
// Settings -> Bluetooth set-up opens the wizard already on PetKit's Bluetooth method. When this browser
// cannot do Web Bluetooth the method is switched off, so it opens on the choice and the reason shows there.
onAction('open-add-ble', () => {
  open();
  const brand = BRANDS.find(b => b.id === 'petkit');
  const method = METHODS.find(m => m.id === 'ble-wifi');
  if (!brand || !method) return;
  W.brand = brand;
  if (method.unavailable && method.unavailable()) {
    goTo(1);
    return;
  }
  W.method = method;
  goTo(2);
});
onAction('wiz-cancel', close);
onAction('wiz-brand', el => {
  W.brand = BRANDS.find(b => b.id === el.dataset.id) || null;
  if (W.brand && !W.brand.disabled) goTo(1);
});
onAction('wiz-method', el => {
  W.method = METHODS.find(m => m.id === el.dataset.id) || null;
  if (W.method && !W.method.disabled && !(W.method.unavailable && W.method.unavailable())) goTo(2);
  else W.method = null;
});
onAction('wiz-next', () => goTo(W.i + 1));
onAction('wiz-back', () => {
  stopWatch();
  // stepping back past a choice un-makes it, so the steps after it leave the stepper
  if (W.i === 1) W.brand = null;
  if (W.i === 2) W.method = null;
  W.d.phase = null;
  goTo(Math.max(0, W.i - 1));
});
onAction('wiz-start', () => startProvision());
onAction('wiz-watch', () => startWatching());
onAction('wiz-pick', el => {
  W.d.parent = el.dataset.id;
  paint();
});
onAction('wiz-relay-open', () => {
  const id = Number(W.d.parent);
  close();
  showDeviceTab(id, 'settings');
  openDevice('d' + id);
});
onAction('wiz-relay-again', () => goTo(W.i - 1));
onAction('wiz-how', el => {
  W.d.how = el.dataset.how;
  W.d.note = '';
  paint();
});
onAction('wiz-import', () =>
  accessoryAction(() => postJson('ble/import', { device_id: Number(W.d.parent) })),
);
onAction('wiz-move', el =>
  accessoryAction(() =>
    postJson('ble/' + encodeURIComponent(el.dataset.id) + '/relay', {
      device_id: Number(W.d.parent),
    }),
  ),
);
onAction('wiz-pair', () => {
  const d = W.d;
  return accessoryAction(() =>
    postJson('ble', {
      ble_type: d.ble_type,
      petkit_id: Number(d.ble_id) || 0,
      mac: d.mac,
      secret: d.secret || '',
      interval: Number(d.interval) || 240,
      serial_number: d.sn || '',
      scan_type: Number(d.scan_type) || 0,
      link_with: Number(d.parent),
    }),
  );
});
// "Add an accessory through this device" on a device's own page: straight to the accessory step.
onAction('wiz-relay-from', el => {
  W = fresh();
  W.brand = BRANDS.find(b => b.id === 'petkit');
  W.method = METHODS.find(m => m.id === 'relay');
  W.d.parent = String(el.dataset.id);
  const d = dlg();
  closeDrawer();
  if (d && !d.open) d.showModal();
  goTo(3); // brand, how, relay device (chosen), accessory
});
onAction('wiz-again', () => {
  const { brand, method } = W;
  W = fresh();
  W.brand = brand;
  W.method = method;
  goTo(2);
});
onAction('wiz-open', () => {
  const f = W.d.found;
  close();
  if (f) openDevice('d' + f.id);
});
// Typing updates the state without repainting: a repaint would drop the caret.
onInput('wiz-field', el => {
  W.d[el.dataset.field] = el.value;
  // a test result belongs to the address, model and secret it was run with
  if (['secret', 'mac', 'ble_type'].includes(el.dataset.field)) W.d.test = null;
  const next = document.querySelector('#wizNav [data-action="wiz-next"]');
  if (next && isOn(networkStep)) next.disabled = !(W.d.ssid && W.d.pass && W.d.server);
  const plGo = document.querySelector('#wizNav [data-action="pl-start"]');
  if (plGo) plGo.disabled = !plSerialOk(W.d.pl_serial, W.d.pl_luma);
  const pair = document.querySelector('#wizNav [data-action="wiz-pair"]');
  if (pair) pair.disabled = !(W.d.ble_type && W.d.mac) || !!W.d.busy;
  if (el.dataset.field === 'server' && isOn(networkStep)) {
    const warn = document.getElementById('wizUrlWarn');
    if (warn)
      warn.innerHTML = provisionUrlWarning(el.value)
        .map(h => `<div class="card notice">${h}</div>`)
        .join('');
  }
});
// Esc and the backdrop close the <dialog> without going through `close()`: clean up there too.
if (dlg()) dlg().addEventListener('close', () => close());
