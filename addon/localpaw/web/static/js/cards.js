import { icon } from './icons.js';
import { esc, relTime } from './core.js';
import { onAction, onChange } from './delegate.js';
import { fmtEntityValue } from './format.js';

// The Devices page: a grid of cards, and a drawer that holds one device's full
// panel. The data comes from `/api/cards`, which says what is urgent and which
// actions answer it (manufacturers/petkit/cards.py); this file only draws it.
// The panel inside the drawer is the existing per-device panel, rebuilt by
// devices.js, so nothing about editing a device changed.

//: The mdi glyph per category, used when no product image is present.
const CATEGORY_ICON = {
  litter: 'litter',
  feeder: 'bowl',
  fountain: 'water',
  purifier: 'purifier',
  camera: 'camera',
};
const GROUPS = [
  ['feeder', 'Feeders'],
  ['litter', 'Litter boxes'],
  ['fountain', 'Fountains'],
  ['purifier', 'Air purifiers'],
];

let CARDS = [];

/** The card's own "why it cannot run" sentence, for the drawer to show beside controls that stay live. */
export function whyDisabled(id, kind) {
  const c = CARDS.find(x => String(x.id) === String(id) && x.kind === kind);
  return ((c && c.actions) || []).map(a => a.disabled_reason).find(Boolean) || '';
}

//: What the grid was last built from: the grouping and which cards, in which order and group. While
//: it holds, an update patches the cards that changed and leaves every other node alone.
let LAST_LAYOUT = null;
//: Per card, the data it was last painted from.
const CARD_SIG = new Map();
let SELECTED = null;
let GROUP = 'none';

const keyOf = c => (c.kind === 'device' ? 'd' : c.kind === 'petlibro' ? 'p' : 'a') + c.id;

//: How the device reaches LocalPaw. One chip per card, the same for every manufacturer: the
//: brand never changes the layout, only (for an unverified one) adds an Experimental badge.
function linkOf(c) {
  if (!c.online) return ['wifi-off', 'Offline', 'offline'];
  if (c.kind === 'accessory') return ['bluetooth', 'Bluetooth', 'bluetooth'];
  if (c.kind === 'petlibro' || c.mqtt) return ['broadcast', 'MQTT', 'mqtt'];
  return ['wifi', 'Wi-Fi', 'wifi'];
}

function actionAttrs(c, a) {
  if (c.kind === 'accessory')
    return `data-action="press-entity" data-id="${esc(c.id)}" data-key="${esc(a.key)}" data-kind="ble" data-name="${esc(a.label)}"`;
  return `data-action="send-action" data-id="${esc(c.id)}" data-key="${esc(a.key)}" data-destructive="${a.destructive ? 1 : 0}" data-name="${esc(a.label)}"${a.prompt ? ` data-prompt="${esc(a.prompt)}"` : ''}`;
}

function cardHtml(c) {
  const key = keyOf(c);
  const level = c.status && c.status.level ? c.status.level : 'ok';
  const st = !c.online ? 'offline' : c.alerts && c.alerts.length ? 'attention' : 'online';
  const alert = (c.alerts || [])[0];
  const [linkIcon, linkText, linkKind] = linkOf(c);
  // An offline device's values are the last it reported, which is worth saying next to each of them.
  const stale = !c.online && (c.facts || []).length > 0;
  const facts = (c.facts || [])
    .map(
      f =>
        `<div><span class="fk">${esc(f.name)}</span><span class="fv">${fmtEntityValue(f)}${stale ? ' <span class="old">(old)</span>' : ''}</span></div>`,
    )
    .join('');
  const [first, ...rest] = c.actions || [];
  const primary = first
    ? `<button type="button" class="act primary" ${actionAttrs(c, first)}${first.disabled_reason ? ` disabled aria-describedby="why-${esc(keyOf(c))}"` : ''}>${esc(first.label)}</button>`
    : '';
  const more = rest.length
    ? `<span class="more-wrap"><button type="button" class="act" data-action="more-menu" aria-haspopup="menu" aria-expanded="false" aria-label="More actions for ${esc(c.name)}">${icon('dots-v')}</button><div class="more-menu" role="menu" hidden>${rest
        .map(
          a =>
            `<button type="button" role="menuitem" class="fm-item${a.destructive ? ' danger' : ''}" ${actionAttrs(c, a)}${a.disabled_reason ? ` disabled title="${esc(a.disabled_reason)}"` : ''}>${esc(a.label)}</button>`,
        )
        .join('')}</div></span>`
    : '';
  const seen = c.last_seen ? ` · heard ${esc(relTime(c.last_seen))}` : ' · never heard from';
  const badge = c.kind === 'petlibro' ? '<span class="badge" data-k="exp">Experimental</span>' : '';
  const stText = esc(c.status.text);
  // Why the buttons are greyed out, said once in words: the server sends it with the action.
  const why = ((c.actions || []).find(a => a.disabled_reason) || {}).disabled_reason;
  return `<article class="dcard" data-st="${st}" data-card="${esc(key)}" aria-label="${esc(c.name)}">
    <div class="dart"><span class="dicon">${icon(CATEGORY_ICON[c.category] || 'device', { cls: 'xl' })}</span><img class="dimg hide-on-error" src="static/devices/${esc(c.image || c.type)}.png" alt="">
      <div class="dtop"><span class="badge" data-k="${st === 'online' ? 'ok' : st}"><span class="dot" aria-hidden="true"></span>${stText}</span>
        <span class="linkchip" data-k="${linkKind}" role="img" aria-label="Connection: ${linkText}" title="${linkText}">${icon(linkIcon)}</span></div>
      <button type="button" class="act dgear" data-action="open-device" data-key="${esc(key)}" aria-label="Open ${esc(c.name)}" title="Open details">${icon('chevron-right')}</button></div>
    <div class="dbody"><div><div class="dname">${esc(c.name)}</div><div class="mut dmodel">${esc(c.type.toUpperCase())} · #${esc(c.id)} ${badge}</div></div>
      ${alert ? `<div class="dalert ${esc(alert.level)}" role="status">${icon('alert', { cls: 'inl' })}<span>${esc(alert.text)}</span></div>` : ''}
      ${stale ? `<div class="dalert off">${icon('clock', { cls: 'inl' })}<span>Readings are old</span></div>` : ''}
      ${facts ? `<div class="dfacts">${facts}</div>` : `<div class="dfacts"><div><span class="fk">Last heard</span><span class="fv">${c.last_seen ? esc(relTime(c.last_seen)) : 'Never'}</span></div></div>`}
      <div class="mut dvia">${icon(linkIcon, { cls: 'inl' })}<span>${esc(c.via)}${seen}</span></div>
      <div class="dact">${primary}${more}</div>
      ${why ? `<p class="dwhy" id="why-${esc(key)}">${icon('info', { cls: 'inl' })}<span>${esc(why)}</span></p>` : ''}</div>
  </article>`;
}

function addCardHtml() {
  return `<button type="button" class="dcard dadd" data-action="open-add"><span class="ring">${icon('plus')}</span><b>Add a device</b><span class="mut">Bluetooth set-up, relay, proxy or Wi-Fi</span></button>`;
}

function skeletonHtml() {
  return '<div class="dcard" aria-hidden="true"><div class="dart sk"></div><div class="dbody"><div class="sk" style="height:22px;width:60%"></div><div class="sk" style="height:14px;width:40%"></div><div class="sk" style="height:36px"></div><div class="sk" style="height:36px;width:50%"></div></div></div>';
}

function bodyHtml() {
  if (!CARDS.length) return `<div class="dgrid">${addCardHtml()}</div>`;
  if (GROUP === 'none')
    return `<div class="dgrid">${CARDS.map(cardHtml).join('')}${addCardHtml()}</div>`;
  return (
    GROUPS.map(([cat, label]) => {
      const g = CARDS.filter(c => c.category === cat);
      return g.length
        ? `<section aria-label="${label}"><div class="group-h"><h2>${label}</h2><span class="mut">${g.length} device${g.length === 1 ? '' : 's'}</span></div><div class="dgrid">${g.map(cardHtml).join('')}</div></section>`
        : '';
    }).join('') + `<div class="dgrid">${addCardHtml()}</div>`
  );
}

function renderCards(list) {
  CARDS = Array.isArray(list) ? list : [];
  // An open drawer's header moves with its device: offline, back online, moved to MQTT, renamed (LPW-178).
  if (SELECTED !== null) paintDrawerHeader(CARDS.find(x => keyOf(x) === SELECTED));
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
      : 'No devices yet · all data stays on your network';
  const grp = document.getElementById('devGroup');
  if (grp) grp.hidden = !CARDS.length;
  // A device's last_seen moves with every message it sends, so comparing the whole list rebuilt the
  // whole grid every few seconds: every image reloaded, and a hover, a focused button or an open
  // menu was thrown away (LPW-177). Rebuild only when the set of cards or their grouping changes.
  const layout = GROUP + '|' + CARDS.map(c => keyOf(c) + ':' + c.category).join(',');
  if (layout !== LAST_LAYOUT || !patchCards(box)) {
    LAST_LAYOUT = layout;
    CARD_SIG.clear();
    for (const c of CARDS) CARD_SIG.set(keyOf(c), JSON.stringify(c));
    box.removeAttribute('aria-busy');
    box.innerHTML = bodyHtml();
  }
}

// Repaint, in place, only the cards whose data changed. Only the parts that move are replaced, so the
// product photo is never reloaded. A card being used (focus inside it, or its menu open) is skipped and
// stays stale until the next update finds it free. False if a card is missing: the caller rebuilds.
function patchCards(box) {
  // An error banner may stand where the grid was; an empty list has nothing to patch it with.
  if (!CARDS.length) return !!box.querySelector('.dadd');
  for (const c of CARDS) {
    const key = keyOf(c);
    const sig = JSON.stringify(c);
    if (CARD_SIG.get(key) === sig) continue;
    const el = box.querySelector('[data-card="' + CSS.escape(key) + '"]');
    if (!el) return false;
    if (el.contains(document.activeElement) || el.querySelector('.more-menu:not([hidden])'))
      continue;
    const tpl = document.createElement('template');
    tpl.innerHTML = cardHtml(c).trim();
    const fresh = tpl.content.firstElementChild;
    el.dataset.st = fresh.dataset.st;
    el.setAttribute('aria-label', fresh.getAttribute('aria-label'));
    for (const sel of ['.dtop', '.dbody']) {
      const from = fresh.querySelector(sel);
      const to = el.querySelector(sel);
      if (!from || !to) return false;
      if (to.innerHTML !== from.innerHTML) to.innerHTML = from.innerHTML;
    }
    CARD_SIG.set(key, sig);
  }
  return true;
}

//: Shown by the first load, before the cards arrive.
function showSkeleton() {
  const box = document.getElementById('devCards');
  // Only before the first answer: shown again on a later refresh it replaced the "No devices" card,
  // and an unchanged answer then left the skeleton standing.
  if (box && LAST_LAYOUT === null) {
    box.setAttribute('aria-busy', 'true');
    box.innerHTML = `<div class="dgrid">${skeletonHtml().repeat(3)}</div>`;
  }
}

onChange('dev-group', el => {
  GROUP = el.value;
  renderCards(CARDS);
  const g = document.getElementById('devGroupSel');
  if (g) g.focus();
});

// ---- the overflow menu -------------------------------------------------------
function closeMore(focus) {
  document.querySelectorAll('.more-menu:not([hidden])').forEach(m => {
    m.hidden = true;
    const b = m.previousElementSibling;
    b.setAttribute('aria-expanded', 'false');
    if (focus) b.focus();
  });
}
onAction('more-menu', btn => {
  const m = btn.nextElementSibling;
  const was = !m.hidden;
  closeMore();
  if (was) return;
  m.hidden = false;
  btn.setAttribute('aria-expanded', 'true');
  const r = btn.getBoundingClientRect();
  const mw = m.offsetWidth;
  const mh = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw)) + 'px';
  m.style.top =
    (r.bottom + 6 + mh > innerHeight - 8 ? Math.max(8, r.top - 6 - mh) : r.bottom + 6) + 'px';
  const f = m.querySelector('button');
  if (f) f.focus({ preventScroll: true });
});
document.addEventListener('click', e => {
  if (!e.target.closest('.more-wrap') || e.target.closest('.more-menu button'))
    setTimeout(closeMore, 0);
});
document.addEventListener(
  'keydown',
  e => {
    const m = document.querySelector('.more-menu:not([hidden])');
    if (!m) return;
    if (e.key === 'Escape') {
      e.stopPropagation();
      closeMore(true);
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const it = [...m.querySelectorAll('button')];
      const i = it.indexOf(document.activeElement);
      it[(i + (e.key === 'ArrowDown' ? 1 : -1) + it.length) % it.length].focus();
    } else if (e.key === 'Tab') closeMore();
  },
  true,
);
window.addEventListener('scroll', () => closeMore(), true);
window.addEventListener('resize', () => closeMore());

// A product photo that loaded turns its art area into a white plate and hides the fallback icon: the
// photos are shot on white (some on off-white), so they are multiplied into the plate. `load` does not
// bubble, so it is caught on the way down.
document.addEventListener(
  'load',
  ev => {
    const t = ev.target;
    if (t && t.classList && t.classList.contains('dimg')) {
      const art = t.closest('.dart, .dr-icon');
      if (art) art.classList.add('has-img');
    }
  },
  true,
);

// ---- the drawer ------------------------------------------------------------
// One drawer for every device, whoever made it: the header is built from the card (icon, name, model,
// state, connection, last heard), the tabs and blocks from what the device reports (devices.js).
let DRAWER_OPEN = false;
let RETURN_TO = null;

function headerState(c) {
  const st = !c.online ? 'offline' : c.alerts && c.alerts.length ? 'attention' : 'online';
  const [linkIcon, linkText, linkKind] = linkOf(c);
  const heard = c.last_seen ? `heard ${esc(relTime(c.last_seen))}` : 'never heard from';
  return `<span class="badge" data-k="${st === 'online' ? 'ok' : st}"><span class="dot" aria-hidden="true"></span>${esc(c.status.text)}</span>
    <span class="linkchip" data-k="${linkKind}">${icon(linkIcon)}<span class="linkchip-t">${linkText}</span></span>
    ${c.kind === 'petlibro' ? '<span class="badge" data-k="exp">Experimental</span>' : ''}
    <span class="mut">${heard}</span>`;
}

// The drawer header's text: name, model, and the status / link / "heard" line. Text only, so it is safe to
// call on every live update without touching focus, scroll or the photo (LPW-178).
function paintDrawerHeader(c) {
  const title = document.getElementById('drTitle');
  if (!title) return;
  title.textContent = c ? c.name : '';
  document.getElementById('drSub').textContent = c ? `${c.type.toUpperCase()} · #${c.id}` : '';
  document.getElementById('drState').innerHTML = c ? headerState(c) : '';
}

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
  document.body.classList.toggle('drawer-open', open);
  const c = CARDS.find(x => keyOf(x) === SELECTED);
  paintDrawerHeader(c);
  // The device's photo when there is one (the icon underneath until it loads, and for good when there is
  // none), as on its card. Rebuilt only for a different device, or it would reload on every repaint.
  const iconBox = document.getElementById('drIcon');
  if (iconBox.dataset.key !== (c ? keyOf(c) : '')) {
    iconBox.dataset.key = c ? keyOf(c) : '';
    iconBox.classList.remove('has-img');
    iconBox.innerHTML = c
      ? `<span class="dicon">${icon(CATEGORY_ICON[c.category] || 'device')}</span><img class="dimg hide-on-error" src="static/devices/${esc(c.image || c.type)}.png" alt="">`
      : '';
  }
  if (open && !DRAWER_OPEN) {
    RETURN_TO = document.activeElement;
    const close = document.getElementById('drClose');
    if (close) requestAnimationFrame(() => close.focus({ preventScroll: true }));
  } else if (!open && DRAWER_OPEN) {
    const card = document.querySelector('[data-card="' + CSS.escape(RETURN_KEY) + '"] .dgear');
    const back = card || (RETURN_TO && document.contains(RETURN_TO) ? RETURN_TO : null);
    if (back) back.focus({ preventScroll: true });
    else document.getElementById('main-top') && document.getElementById('main-top').focus();
  }
  if (open) RETURN_KEY = SELECTED;
  DRAWER_OPEN = open;
}
let RETURN_KEY = '';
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
// Tab and Shift+Tab stay inside the open drawer.
document.addEventListener('keydown', ev => {
  if (ev.key !== 'Tab' || SELECTED === null) return;
  const dr = document.getElementById('devDrawer');
  const f = [
    ...dr.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex="0"]',
    ),
  ].filter(x => x.offsetParent !== null && x.tabIndex !== -1);
  if (!f.length) return;
  const first = f[0];
  const last = f[f.length - 1];
  if (ev.shiftKey && (document.activeElement === first || !dr.contains(document.activeElement))) {
    ev.preventDefault();
    last.focus();
  } else if (
    !ev.shiftKey &&
    (document.activeElement === last || !dr.contains(document.activeElement))
  ) {
    ev.preventDefault();
    first.focus();
  }
});
// Tabs: Left/Right (and Home/End) move to the neighbour and wrap; one tab stop per list.
document.addEventListener('keydown', ev => {
  const tab = ev.target.closest && ev.target.closest('[role="tab"]');
  if (!tab || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(ev.key)) return;
  const tabs = [...tab.parentElement.querySelectorAll('[role="tab"]')];
  const i = tabs.indexOf(tab);
  const next =
    ev.key === 'Home'
      ? 0
      : ev.key === 'End'
        ? tabs.length - 1
        : (i + (ev.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  ev.preventDefault();
  window.__tabKey = true;
  tabs[next].click();
  tabs[next].isConnected && tabs[next].focus();
});
const selectedKey = () => SELECTED;

// A link like `#d3` (or `#a7` for an accessory, `#p<serial>` for a Petlibro device) opens that device's drawer; `#d3/advanced` opens a tab.
{
  const m = /^#([da]\d+|p\w+)(?:\/\w+)?$/.exec(location.hash);
  if (m) SELECTED = m[1];
}

export { renderCards, showSkeleton, applySelection, selectedKey, closeDrawer, openDevice };
