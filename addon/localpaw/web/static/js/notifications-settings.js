import { api, esc, toast } from './core.js';
import { onAction } from './delegate.js';
import { block } from './devices.js';
import { setRow, statusBadge, confirmDialog } from './settings-ui.js';

// Settings -> Notifications (ADR-0019, LPW-236). Where LocalPaw tells you something needs you, and which things it
// tells you about. There is no destination until you add one, and an address or token is never shown again: the
// field stays blank and a note says one is saved.

let VIEW = null;
// The channel rows as drawn. A new row has no id until it is saved.
let ROWS = [];
// The notify services Home Assistant offers, or null when it cannot be asked: the field stays a plain text box then.
let SERVICES = null;

const TYPE_NAME = { webhook: 'Webhook', ntfy: 'ntfy', homeassistant: 'Home Assistant' };
const label = kind => {
  const text = String(kind).replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};
const box = (id, on) =>
  `<span class="sw"><input type="checkbox" id="${id}"${on ? ' checked' : ''} aria-label="${esc(id)}"><span class="sl"></span></span>`;

// One list shared by every Home Assistant row. A datalist offers the choices as you type and still lets you enter a name
// that is not in it.
function servicesList() {
  if (!SERVICES || !SERVICES.length) return '';
  return `<datalist id="nf_services">${SERVICES.map(n => `<option value="${esc(n)}"></option>`).join('')}</datalist>`;
}

function rowHtml(c, i) {
  const field = (id, ph, val = '', type = 'text') =>
    `<input type="${type}" id="nf_${id}_${i}" value="${esc(val)}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false">`;
  const type = c.type;
  const lines = [setRow('Name', '', field('name', TYPE_NAME[type], c.name))];
  if (type === 'webhook' || type === 'ntfy')
    lines.push(
      setRow(
        type === 'ntfy' ? 'Topic address' : 'Address',
        c.id
          ? `Saved as <code>${esc(c.url)}</code>. Leave blank to keep it.`
          : type === 'ntfy'
            ? 'For example https://ntfy.sh/your-private-topic. Anyone who knows the topic can read it.'
            : 'An http:// or https:// address that receives each message as JSON.',
        field('url', 'https://', '', 'password'),
      ),
    );
  if (type === 'ntfy')
    lines.push(
      setRow(
        'Access token',
        c.token_set ? 'One is saved. Leave blank to keep it.' : 'Only if your topic needs one.',
        field('token', '', '', 'password'),
      ),
    );
  if (type === 'homeassistant')
    lines.push(
      setRow(
        'Notify service',
        SERVICES && SERVICES.length
          ? 'Leave empty for a notification inside Home Assistant, or pick a service to reach a phone. You can also type one that is not listed.'
          : 'Leave empty for a notification inside Home Assistant, or name a service such as mobile_app_phone to reach a phone.',
        `${field('service', 'mobile_app_phone', c.service).replace('<input ', '<input list="nf_services" ')}`,
      ),
    );
  lines.push(
    setRow('On', 'Off keeps it saved without sending.', box(`nf_on_${i}`, c.enabled !== false)),
  );
  const test = c.id
    ? `<button type="button" class="act" data-action="nf-test" data-id="${esc(c.id)}">Send test</button>`
    : '<span class="mut">Save it, then you can send a test.</span>';
  return `<div class="nf-row">
    <h4>${esc(TYPE_NAME[type] || type)} ${c.id ? '' : statusBadge('pending', 'Not saved yet')}</h4>
    ${lines.join('')}
    <div class="blk-foot">${test}<button type="button" class="act" data-action="nf-remove" data-i="${i}">Remove</button></div>
  </div>`;
}

function paint() {
  const el = document.getElementById('notifView');
  if (!el || !VIEW) return;
  const types = VIEW.types.filter(t => t !== 'homeassistant' || VIEW.homeassistant_available);
  const add = types
    .map(
      t =>
        `<button type="button" class="act" data-action="nf-add" data-type="${esc(t)}">Add ${esc(TYPE_NAME[t] || t)}</button>`,
    )
    .join(' ');
  const kinds = VIEW.kinds
    .map(k => {
      const on = k.default
        ? !VIEW.disabled_kinds.includes(k.kind)
        : VIEW.enabled_kinds.includes(k.kind);
      return setRow(
        label(k.kind),
        k.default ? 'On unless you turn it off.' : 'Off unless you turn it on.',
        box(`nk_${k.kind}`, on),
      );
    })
    .join('');
  el.innerHTML = `<div class="stack-5">
    ${block(
      'notif',
      'Where messages go',
      `${ROWS.length ? ROWS.map(rowHtml).join('') : '<p class="mut">No destination yet, so nothing is sent.</p>'}
       <div class="blk-foot">${add}</div>
       ${servicesList()}
       ${VIEW.homeassistant_available ? '' : '<p class="mut">The Home Assistant channel needs LocalPaw to run as the Home Assistant add-on.</p>'}`,
      {
        sub: 'LocalPaw sends nothing anywhere you have not added here. A webhook or ntfy topic receives the device’s name, what is wrong and the time, and nothing else: no account, address, event or image.',
      },
    )}
    ${block(
      'notif',
      'What to tell me about',
      `${kinds || '<p class="mut">Nothing has been reported yet.</p>'}
       ${setRow('Also tell me when it clears', 'A second message when a problem goes away.', box('nf_cleared', VIEW.notify_cleared))}`,
      {
        sub: 'A condition is said once when it begins. Things that are due again repeat at most once a day.',
      },
    )}
    <div class="blk-foot"><button type="button" class="act primary" data-action="nf-save">Save notifications</button></div>
  </div>`;
}

async function loadNotifications() {
  const r = await api('notifications');
  if (r.error) {
    const el = document.getElementById('notifView');
    if (el) el.innerHTML = `<p class="mut">${esc(r.error)}</p>`;
    return;
  }
  VIEW = r;
  ROWS = r.channels.map(c => ({ ...c }));
  SERVICES = null;
  paint();
  // Asked after the first paint, so a slow Home Assistant never holds the screen back.
  if (r.homeassistant_available) {
    const found = await api('notifications/services');
    SERVICES = found && Array.isArray(found.services) ? found.services : null;
    if (SERVICES && SERVICES.length) {
      ROWS = collect(); // keep what was typed while the list was on its way
      paint();
    }
  }
}

// What the inputs say now, so adding or removing a row does not lose what was typed in the others.
function collect() {
  const val = id => (document.getElementById(id) || {}).value || '';
  return ROWS.map((c, i) => ({
    ...c,
    name: val(`nf_name_${i}`) || c.name,
    url: val(`nf_url_${i}`) || undefined,
    token: val(`nf_token_${i}`) || undefined,
    service: document.getElementById(`nf_service_${i}`) ? val(`nf_service_${i}`) : c.service,
    enabled: (document.getElementById(`nf_on_${i}`) || {}).checked !== false,
  }));
}

onAction('nf-add', el => {
  ROWS = collect();
  ROWS.push({
    type: el.dataset.type,
    name: '',
    enabled: true,
    url: '',
    token_set: false,
    service: '',
  });
  paint();
});
onAction('nf-remove', async el => {
  const ok = await confirmDialog({
    title: 'Remove this destination?',
    body: '<p>It stops receiving messages once you save.</p>',
    ok: 'Remove',
    danger: true,
  });
  if (!ok) return;
  ROWS = collect();
  ROWS.splice(Number(el.dataset.i), 1);
  paint();
});
onAction('nf-save', async el => {
  const channels = collect().map(c => ({
    id: c.id || undefined,
    type: c.type,
    name: c.name,
    enabled: c.enabled,
    url: c.url,
    token: c.token,
    service: c.service,
  }));
  const enabled_kinds = [];
  const disabled_kinds = [];
  for (const k of VIEW.kinds) {
    const on = (document.getElementById(`nk_${k.kind}`) || {}).checked;
    if (k.default && !on) disabled_kinds.push(k.kind);
    if (!k.default && on) enabled_kinds.push(k.kind);
  }
  el.disabled = true;
  const r = await api('notifications', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      channels,
      enabled_kinds,
      disabled_kinds,
      notify_cleared: (document.getElementById('nf_cleared') || {}).checked === true,
    }),
  });
  el.disabled = false;
  toast(r.error ? 'Error: ' + r.error : 'Notifications saved');
  if (!r.error) {
    VIEW = r;
    ROWS = r.channels.map(c => ({ ...c }));
    paint();
  }
});
onAction('nf-test', async el => {
  el.disabled = true;
  const r = await api('notifications/test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: el.dataset.id }),
  });
  el.disabled = false;
  toast(
    r.error
      ? 'Error: ' + r.error
      : r.ok
        ? 'Test sent'
        : 'The test did not arrive: check the address, and the log says why',
  );
});

export { loadNotifications };
