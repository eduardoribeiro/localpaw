import { icon } from './icons.js';
import { esc, relTime } from './core.js';
import { onAction } from './delegate.js';
import { fmtEntityValue } from './format.js';

// The Devices page: a grid of cards, and a drawer that holds one device's full
// panel. The data comes from `/api/cards`, which says what is urgent and which
// actions answer it (manufacturers/petkit/cards.py); this file only draws it.
// The panel inside the drawer is the existing per-device panel, rebuilt by
// devices.js, so nothing about editing a device changed.

//: Simple line icons per category, used when no product image is present.
const ICONS = {
  litter:
    '<svg viewBox="0 0 64 64"><rect x="10" y="8" width="44" height="48" rx="10"/><circle cx="32" cy="34" r="12"/><path d="M20 16h24"/></svg>',
  feeder:
    '<svg viewBox="0 0 64 64"><path d="M18 8h28l4 18H14z"/><rect x="14" y="26" width="36" height="28" rx="6"/><path d="M24 44h16"/></svg>',
  fountain:
    '<svg viewBox="0 0 64 64"><path d="M32 8c8 12 14 18 14 26a14 14 0 0 1-28 0c0-8 6-14 14-26z"/><path d="M24 36a8 8 0 0 0 8 8"/></svg>',
  purifier:
    '<svg viewBox="0 0 64 64"><rect x="16" y="8" width="32" height="48" rx="8"/><path d="M24 24h16M24 32h16M24 40h16"/></svg>',
  other: '<svg viewBox="0 0 64 64"><rect x="12" y="12" width="40" height="40" rx="10"/></svg>',
};

let CARDS = [];
let LAST_JSON = '';
let SELECTED = null;

const keyOf = c => (c.kind === 'device' ? 'd' : c.kind === 'petlibro' ? 'p' : 'a') + c.id;

function cardHtml(c) {
  const key = keyOf(c);
  const level = c.status && c.status.level ? c.status.level : 'ok';
  const alert = (c.alerts || [])[0];
  const facts = (c.facts || [])
    .map(f => `<div class="fact"><small>${esc(f.name)}</small><b>${fmtEntityValue(f)}</b></div>`)
    .join('');
  const actions = (c.actions || [])
    .map((a, i) => {
      const cls = 'act' + (i ? ' ghost' : '') + (a.destructive ? ' danger' : '');
      if (c.kind === 'accessory')
        return `<button class="${cls}" data-action="press-entity" data-id="${esc(c.id)}" data-key="${esc(a.key)}" data-kind="ble" data-name="${esc(a.label)}">${esc(a.label)}</button>`;
      return `<button class="${cls}" data-action="send-action" data-id="${esc(c.id)}" data-key="${esc(a.key)}" data-destructive="${a.destructive ? 1 : 0}" data-name="${esc(a.label)}"${a.prompt ? ` data-prompt="${esc(a.prompt)}"` : ''}>${esc(a.label)}</button>`;
    })
    .join('');
  const seen = c.last_seen ? ` · heard ${esc(relTime(c.last_seen))}` : '';
  return `<article class="dcard" data-card="${esc(key)}">
    <div class="dart"><span class="dicon">${ICONS[c.category] || ICONS.other}</span><img class="dimg hide-on-error" src="static/devices/${esc(c.type)}.png" alt="">
      <span class="dbadge"><i class="sdot ${esc(level)}"></i>${esc(c.status.text)}</span>
      <button class="dgear ghost act" data-action="open-device" data-key="${esc(key)}" aria-label="Open ${esc(c.name)}">${icon('cog')}</button></div>
    <div class="dbody"><div><div class="dname">${esc(c.name)}</div><div class="mut dmodel">${esc(c.type.toUpperCase())} · #${esc(c.id)}</div></div>
      ${alert ? `<div class="dalert ${esc(alert.level)}" role="status">${icon('alert', { cls: 'inl' })} ${esc(alert.text)}</div>` : ''}
      ${facts ? `<div class="dfacts">${facts}</div>` : ''}
      <div class="mut dvia">${esc(c.via)}${seen}</div>
      <div class="dactions">${actions}<button class="act ghost" data-action="open-device" data-key="${esc(key)}">Details</button></div></div>
  </article>`;
}

function addCardHtml() {
  return `<button class="dcard dadd" data-action="open-add"><span class="plus">+</span><b>Add a device</b><span class="mut">Bluetooth set-up, relay, proxy or Wi-Fi</span></button>`;
}

function renderCards(list) {
  CARDS = Array.isArray(list) ? list : [];
  const sig = JSON.stringify(CARDS);
  const box = document.getElementById('devCards');
  const sum = document.getElementById('devSummary');
  if (!box) return;
  const attention = CARDS.filter(c => c.alerts && c.alerts.length).length;
  const offline = CARDS.filter(c => !c.online).length;
  if (sum)
    sum.textContent = CARDS.length
      ? `${CARDS.length} device${CARDS.length === 1 ? '' : 's'}` +
        (attention ? ` · ${attention} need${attention === 1 ? 's' : ''} attention` : '') +
        (offline ? ` · ${offline} offline` : '') +
        ' · all data stays on your network'
      : 'Nothing connected yet';
  if (sig === LAST_JSON) return; // identical: leave the DOM (and any hover or focus) alone
  LAST_JSON = sig;
  box.innerHTML =
    (CARDS.length
      ? ''
      : '<div class="empty"><div class="big">' +
        icon('paw') +
        '</div><b>No devices connected yet</b>' +
        '<p class="mut">Set one up over Bluetooth, or point its <code>apiServers</code> URL at this app.</p></div>') +
    CARDS.map(cardHtml).join('') +
    addCardHtml();
}

// A product photo that loaded turns its art area into a white plate and hides the fallback icon: the
// photos are shot on white (some on off-white), so they are multiplied into the plate. `load` does not
// bubble, so it is caught on the way down.
document.addEventListener(
  'load',
  ev => {
    const t = ev.target;
    if (t && t.classList && t.classList.contains('dimg')) {
      const art = t.closest('.dart');
      if (art) art.classList.add('has-img');
    }
  },
  true,
);

// ---- the drawer ------------------------------------------------------------
function applySelection() {
  const drawer = document.getElementById('devDrawer');
  if (!drawer) return;
  document.querySelectorAll('#devPanels .devpanel').forEach(p => {
    const on = SELECTED !== null && p.dataset.panelKey === SELECTED;
    p.hidden = !on;
    if (p.open !== on) p.open = on; // opening fires `toggle`, which loads the detail
  });
  const open = SELECTED !== null;
  drawer.classList.toggle('open', open);
  drawer.setAttribute('aria-hidden', open ? 'false' : 'true');
  document.getElementById('drawerScrim').classList.toggle('hidden', !open);
  const c = CARDS.find(x => keyOf(x) === SELECTED);
  document.getElementById('drTitle').textContent = c ? c.name : '';
  document.getElementById('drSub').textContent = c ? `${c.type.toUpperCase()} · #${c.id}` : '';
}
function openDevice(key) {
  SELECTED = key;
  applySelection();
}
function closeDrawer() {
  SELECTED = null;
  applySelection();
}
onAction('open-device', el => openDevice(el.dataset.key));
onAction('close-drawer', closeDrawer);
document.addEventListener('keydown', ev => {
  if (ev.key === 'Escape' && SELECTED !== null) closeDrawer();
});
const selectedKey = () => SELECTED;

// A link like `#d3` (or `#a7` for an accessory, `#p<serial>` for a Petlibro device) opens that device's drawer; `#d3/advanced` opens a tab.
{
  const m = /^#([da]\d+|p\w+)(?:\/\w+)?$/.exec(location.hash);
  if (m) SELECTED = m[1];
}

export { renderCards, applySelection, selectedKey, closeDrawer, openDevice };
