import { icon, outlineIcon } from './icons.js';
import { api, esc, toast, relTime, relUntil, copyText } from './core.js';
import { onAction, onChange, onToggle, renderSection } from './delegate.js';
import { help } from './help.js';
import {
  entityTable,
  controlRow,
  settingRow,
  ENTITY_DESC,
  receiptHtml,
  watchReceipt,
} from './entities.js';
import { fmtEntityValue } from './format.js';
import { canPlan, planHtml, loadPlan } from './petlibro-plan.js';
import { canPair, pairHtml, loadPair } from './petlibro-pair.js';
import {
  timelineHtml as plTimelineHtml,
  loadTimeline as loadPlTimeline,
} from './petlibro-timeline.js';
import { DEVLOG_REASONS } from './log.js';
import { renderCards, applySelection, showSkeleton, whyDisabled } from './cards.js';
import { mountTimeline, unmountTimeline } from './timeline.js';
import { fmtClock, fmtWhen, convertUnit } from './prefs.js';

let DEVICES = [];
let ACCESSORIES = [];
//: The last detail payload per device, so a panel can repaint from memory
//: instead of flashing empty while a refresh is in flight.
const DEV_DETAIL = new Map();
//: Open/closed state, keyed "<deviceId>:<section>". A MAP rather than a Set
//: because the two defaults differ — a device panel starts open, every
//: `<details class="adv">` inside it starts closed — and a set can only say
//: "closed unless listed". Keying by device id is what makes it survive N
//: panels; without it, expanding diagnostics on one device would expand it on
//: all of them.
const DEV_OPEN = new Map();
try {
  for (const [k, v] of JSON.parse(localStorage.getItem('devOpen') || '[]')) DEV_OPEN.set(k, !!v);
} catch (_) {}

function secOpen(id, sec, dflt) {
  const k = id + ':' + sec;
  return DEV_OPEN.has(k) ? DEV_OPEN.get(k) : dflt;
}
function setSecOpen(id, sec, open) {
  DEV_OPEN.set(id + ':' + sec, !!open);
  try {
    localStorage.setItem('devOpen', JSON.stringify([...DEV_OPEN]));
  } catch (_) {}
}

// ---------------- Devices ----------------
function linkBadge(d) {
  // ONE badge, not three. This used to be a dot, an online/offline badge and a
  // separate MQTT badge, all reporting the same axis — and the middle one was
  // pure redundancy, since a device that is offline cannot be on MQTT and one
  // that is on MQTT is by definition online. What actually matters is which
  // transport a command will take, because MQTT is immediate and the heartbeat
  // queue is not.
  if (!d.online) return '<span class="badge off">offline</span>';
  return d.mqtt_connected
    ? '<span class="badge ok">MQTT</span>'
    : '<span class="badge">HTTP heartbeat</span>';
}

// ---------------- Devices ----------------
// One <details> panel per device, all expanded by default. The container is
// rebuilt wholesale ONLY when the set of device ids changes; every other
// refresh writes a single panel's summary and body. That is what keeps a
// WebSocket update on one device from throwing away another device's scroll
// position, open sections and half-typed input.
async function loadDevices() {
  showSkeleton();
  const [ds, bleResp, cardList] = await Promise.all([api('devices'), api('ble'), api('cards')]);
  const box = document.getElementById('devPanels');
  // `/api/devices` answers a bare array, so an `{error}` is not an empty one:
  // the onboarding card below would tell someone whose devices are connected
  // and fine to go and provision one.
  if (ds.error) {
    const grid = document.getElementById('devCards');
    if (grid)
      grid.innerHTML = `<div class="banner" data-k="err" role="alert">${icon('alert-circle')}<div style="flex:1"><b>LocalPaw could not load your devices.</b><div>${esc(ds.error)}</div></div><button type="button" class="act" data-action="reload-devices">Try again</button></div>`;
    return;
  }
  renderCards(cardList);
  DEVICES = ds;
  // An accessory is its own device here, not a row in its parent's card: in
  // Home Assistant it already is one, and a CTW3 carries 21 entities and 8
  // controls — more than a purifier. What it does NOT get is the parent's
  // machinery (counters, queue, patchers, proxy): it has no network of its
  // own, so every one of those would be a zero pretending to be a reading.
  ACCESSORIES = (bleResp && bleResp.accessories) || [];
  if (!box) return;

  // Petlibro devices come with the cards (they have no row in /api/devices), one drawer panel each.
  const plCards = (cardList || []).filter(c => c.kind === 'petlibro');
  if (!ds.length && !plCards.length) {
    box.innerHTML = '';
    applySelection();
    return;
  }

  // Forget open-state for devices that no longer exist, so the stored map does
  // not grow forever across re-registrations.
  const live = new Set([
    ...ds.map(d => String(d.id)),
    ...ACCESSORIES.map(a => String(a.petkit_id)),
  ]);
  let pruned = false;
  for (const k of [...DEV_OPEN.keys()]) {
    if (!live.has(k.split(':')[0])) {
      DEV_OPEN.delete(k);
      pruned = true;
    }
  }
  if (pruned) {
    try {
      localStorage.setItem('devOpen', JSON.stringify([...DEV_OPEN]));
    } catch (_) {}
  }

  // Each accessory follows the device that relays for it, so the relationship
  // reads out of the order rather than out of nesting.
  const order = [];
  for (const d of ds) {
    order.push({ kind: 'dev', d });
    for (const a of ACCESSORIES.filter(a => a.link_with === d.id)) order.push({ kind: 'ble', a });
  }
  for (const a of ACCESSORIES.filter(a => !ds.some(d => d.id === a.link_with)))
    order.push({ kind: 'ble', a });

  for (const c of plCards) order.push({ kind: 'pl', c });

  const rendered = [...box.querySelectorAll('[data-panel-key]')].map(p => p.dataset.panelKey);
  const wanted = order.map(o =>
    o.kind === 'dev' ? 'd' + o.d.id : o.kind === 'pl' ? 'p' + o.c.id : 'a' + o.a.petkit_id,
  );
  if (rendered.join(',') !== wanted.join(',')) {
    box.innerHTML = order
      .map(o =>
        o.kind === 'dev' ? panelShell(o.d) : o.kind === 'pl' ? plShell(o.c) : accShell(o.a),
      )
      .join('');
    // The drawer shows one panel at a time; the rest stay closed and hidden.
    applySelection();
  }
  for (const d of ds) {
    const panel = devPanel(d.id);
    if (!panel) continue;
    panel.querySelector('summary').innerHTML = panelSummary(d);
    if (panel.open) {
      if (DEV_DETAIL.has(d.id)) paintPanelBody(d.id);
      else scheduleDetail(d.id);
    }
  }
  for (const c of plCards) {
    const panel = document.querySelector('.plpanel[data-id="' + CSS.escape(String(c.id)) + '"]');
    if (!panel) continue;
    panel.querySelector('summary').innerHTML = plSummary(c);
    PLCARDS.set(String(c.id), c);
    // Only the open drawer is painted: a hidden one is painted when it opens.
    if (!panel.open) continue;
    if (!typingIn(panel)) paintBody(panel, plBody(c));
    loadPlHistory(c);
    loadPlPets(c);
    loadPlan(c);
    loadPair(c);
    loadPlTimeline(c);
  }
  for (const a of ACCESSORIES) {
    const panel = document.querySelector(
      '.accpanel[data-id="' + CSS.escape(String(a.petkit_id)) + '"]',
    );
    if (!panel) continue;
    // No lazy detail fetch: /api/ble already carries the whole accessory,
    // entities and resolved values included.
    panel.querySelector('summary').innerHTML = accSummary(a);
    if (panel.open && !typingIn(panel)) paintBody(panel, accBody(a));
  }
}

// Put a drawer's markup in its body and carry what a repaint would otherwise lose: the keyboard's place on the
// tab bar and whether the sticky Actions bar is showing.
function paintBody(panel, html) {
  const body = panel.querySelector('.devbody');
  if (!body) return;
  const wasTab = !!document.activeElement.closest('.dtabs');
  const wasStuck = !!body.querySelector('.pin-bar.is-stuck');
  body.innerHTML = html;
  refocusTab(wasTab);
  setupPin(body, wasStuck);
}

const devPanel = id =>
  document.querySelector('.devpanel[data-id="' + CSS.escape(String(id)) + '"]');

function panelShell(d) {
  return `<details class="devpanel" data-panel-key="d${esc(d.id)}" data-toggle="dev-panel" data-id="${esc(d.id)}" data-sec="panel" hidden><summary class="dh"></summary><div class="devbody"></div></details>`;
}

function accShell(a) {
  return `<details class="devpanel accpanel" data-panel-key="a${esc(a.petkit_id)}" data-toggle="acc-panel" data-id="${esc(a.petkit_id)}" data-sec="panel" hidden><summary class="dh"></summary><div class="devbody"></div></details>`;
}
// The stream addresses are the one thing on this page you paste somewhere else,
// and they are too long to select by hand in a scrolling <code>.
onAction('copy-url', el => {
  copyText(el.dataset.url || '');
  toast('Copied');
});

onAction('ble-read-now', async el => {
  // A direct read waits for a Bluetooth connection, which can take half a minute: say so, and say how it ended.
  const label = el.innerHTML;
  el.disabled = true;
  el.textContent = 'Reading…';
  const r = await api('ble/' + el.dataset.id + '/poll', { method: 'POST' });
  el.disabled = false;
  el.innerHTML = label;
  if (r && r.ok)
    toast(
      r.via === 'bluetooth proxy'
        ? 'Read it through the Bluetooth proxy'
        : 'Asked the relay for a reading',
    );
  else toast('Error: ' + ((r && r.error) || '?'));
  loadDevices();
});
onToggle('pl-panel', el => {
  if (!el.open) {
    TAB_OF.delete(el.dataset.id);
    return;
  }
  const c = PLCARDS.get(el.dataset.id);
  if (!c) return;
  paintBody(el, plBody(c));
  loadPlHistory(c);
  loadPlPets(c);
  loadPlan(c);
  loadPair(c);
  loadPlTimeline(c);
});
onToggle('acc-panel', el => {
  const id = Number(el.dataset.id);
  setSecOpen(id, 'panel', el.open);
  if (!el.open) TAB_OF.delete(el.dataset.id);
  if (el.open) {
    const a = ACCESSORIES.find(x => x.petkit_id === id);
    if (a) paintBody(el, accBody(a));
  }
});

// `linkBadge`'s two answers — MQTT or HTTP heartbeat — are both untrue of an
// accessory: it has no session of its own and no heartbeat queue to fall back
// to. Everything reaches it over Bluetooth, through whoever relays for it.
// Offline still wins, because without that parent on the network the accessory
// is not merely idle, it is unaddressable.
// What an ESP32 parent can and cannot do for a Bluetooth accessory. One text, so the
// parent's own panel, the accessory and the add guide never disagree. The server says
// the same in its refusals (devices/ble/relay_policy.py).
const READINGS_ONLY_NOTE =
  'is an ESP32 device. Without modified firmware it talks to this add-on over HTTP only, ' +
  'so it passes on a paired fountain’s readings (battery, filter, water) on its own, ' +
  'but it cannot pass on a command: the fountain’s controls stay unavailable here and in ' +
  'Home Assistant. To control it, reach it through a Bluetooth proxy instead: set the proxy ' +
  'address in the add-on’s Configuration, then Add device, Bluetooth proxy.';

// A Petlibro device (experimental, ADR-0013). Everything comes with its card; there is no lazy fetch.
function plShell(c) {
  return `<details class="devpanel plpanel" data-panel-key="p${esc(c.id)}" data-toggle="pl-panel" data-id="${esc(c.id)}" data-sec="panel" hidden><summary class="dh"></summary><div class="devbody"></div></details>`;
}
function plSummary(c) {
  return `<span class="dot ${c.online ? 'on' : 'off'}"></span>
    <b class="dp-name" title="${esc(c.name)}">${esc(c.name)}</b>
    <span class="chip">${esc(c.type.toUpperCase())}</span>
    <span class="badge">${c.online ? 'online' : 'offline'}</span><span class="badge">experimental</span>
    <span class="grow"></span>
    <span class="mut dp-meta">${esc(c.last_seen ? relTime(c.last_seen) : 'never connected')}</span>`;
}
const PLCARDS = new Map();
// The drawer is built from the entities the server lists for the device (`petlibro.entities`): the same table and
// the same state Home Assistant is announced from, so the two cannot show different things. Feeding is the exception:
// Feed now and its portions have their own block below, because the button must never be repeated by accident.
const PL_OWN_BLOCK = new Set(['feed_now', 'feed_portions']);
const plEntities = c => ((c.petlibro || {}).entities || []).filter(e => !PL_OWN_BLOCK.has(e.key));
const plSensors = c => plEntities(c).filter(e => !e.writable && /sensor$/.test(e.component));
const plSettings = c => plEntities(c).filter(e => e.writable && e.component !== 'button');
const plButtons = c => plEntities(c).filter(e => e.writable && e.component === 'button');
// A setting is the same row every device has: the name on the left, the control on the right, and the receipt
// of the last write under the shared rules.
function plSettingRow(c, e) {
  const id = String(c.id);
  const dis = c.online ? '' : ' disabled';
  const dom = 'pl-' + id.replace(/\W/g, '') + '-' + e.key.replace(/\W/g, '');
  const attrs = `data-id="${esc(id)}" data-key="${esc(e.key)}"`;
  let ctl;
  let hint = '';
  if (e.component === 'switch') {
    ctl = `<label class="sw"><input type="checkbox" id="${dom}" ${e.value === true ? 'checked' : ''}${dis} data-change="petlibro-entity-switch" ${attrs}><span class="sl"></span></label>`;
  } else if (e.component === 'select') {
    const opts = (e.options || [])
      .map(o => `<option ${String(o) === String(e.value) ? 'selected' : ''}>${esc(o)}</option>`)
      .join('');
    ctl = `<span class="cn"><select id="${dom}"${dis} data-change="petlibro-entity-select" ${attrs}>${opts}</select></span>`;
  } else if (e.component === 'number') {
    if (e.min != null && e.max != null)
      hint = `${esc(e.min)} to ${esc(e.max)}${e.unit ? ' ' + esc(e.unit) : ''}`;
    ctl = `<span class="cn"><input type="number" id="${dom}" class="inp-num"${dis} value="${esc(e.value ?? '')}" min="${esc(e.min)}" max="${esc(e.max)}" step="${esc(e.step || 1)}">
      <button type="button" class="act set-btn"${dis} data-action="petlibro-entity-set" ${attrs}>Set</button></span>`;
  } else {
    ctl = `<span class="cn"><input type="text" id="${dom}"${dis} value="${esc(e.value ?? '')}" maxlength="${esc(e.max ?? 255)}">
      <button type="button" class="act set-btn"${dis} data-action="petlibro-entity-set" ${attrs}>Set</button></span>`;
  }
  return `<div class="setrow"><div class="od-fill"><label class="t" for="${dom}">${esc(e.name)}</label>${hint ? `<div class="h"><span class="mut">${hint}</span></div>` : ''}</div>
    <div class="ctl">${ctl}${receiptHtml(id, e.key)}</div></div>`;
}
function plControlsBlock(c) {
  const rows = plSettings(c);
  if (!rows.length) return '';
  const sub = c.online
    ? 'A control shows what the device reports, so it follows a moment after a command is accepted.'
    : 'The device is not connected, so nothing is sent.';
  const part = (title, list, note) =>
    list.length
      ? block('p' + c.id, title, list.map(e => plSettingRow(c, e)).join(''), { sub: note })
      : '';
  return (
    part(
      'Controls',
      rows.filter(e => e.category !== 'config'),
      sub,
    ) +
    part(
      'Settings',
      rows.filter(e => e.category === 'config'),
      '',
    )
  );
}
// What can be pressed on a Petlibro device: a feeder's Feed now, in the same Actions block as every device.
function plButtonActions(c) {
  return plButtons(c).map(e => ({
    key: e.key,
    name: e.name,
    icon: 'bowl',
    group: 'Maintenance',
    disabled: !c.online,
    attrs: `data-action="petlibro-entity-press" data-serial="${esc(c.id)}" data-key="${esc(e.key)}"`,
  }));
}
function plActionList(c) {
  const limit = ((c.petlibro || {}).feed_limit || 0) | 0;
  const feed =
    c.category === 'feeder' && limit >= 1
      ? [
          {
            key: 'feed_now',
            name: 'Feed now',
            icon: 'bowl',
            group: 'Feeding',
            primary: true,
            disabled: !c.online,
            attrs: `data-action="petlibro-feed" data-serial="${esc(c.id)}" data-control="feed_now"`,
          },
        ]
      : [];
  return [...feed, ...plButtonActions(c)];
}
function plActionsBlock(c) {
  const list = plActionList(c);
  if (!list.length) return '';
  const limit = ((c.petlibro || {}).feed_limit || 0) | 0;
  const feeds = list.some(a => a.key === 'feed_now');
  const options = Array.from(
    { length: limit },
    (_, i) => `<option value="${i + 1}">${i + 1}</option>`,
  ).join('');
  const extra = feeds
    ? `<div class="setrow"><div class="od-fill"><label class="t" for="pl-por-${esc(c.id)}">Portions</label><div class="h">This model allows 1 to ${limit}.</div></div>
      <div class="ctl"><select id="pl-por-${esc(c.id)}" data-feed-portions="${esc(c.id)}">${options}</select>${receiptHtml(c.id, 'feed_now')}</div></div>`
    : '';
  const sub = !c.online
    ? 'The device is not connected, so nothing is sent.'
    : feeds
      ? 'Feeding is sent once and never repeated: if nothing is confirmed, check the bowl before asking again.'
      : '';
  return actionsBlock({ id: 'p' + c.id, actions: list }, { note: '', sub }).replace(
    '<span class="cmd-out mut"></span>',
    extra + '<span class="cmd-out mut"></span>',
  );
}
// A Petlibro device's recent readings from the shared history (LPW-16). Fetched at most once a minute per device
// and kept here, because the panel body is repainted on every refresh and would otherwise blink empty.
const PL_HISTORY = new Map();
function plHistoryHtml(c) {
  const h = PL_HISTORY.get(String(c.id));
  if (!(c.petlibro || {}).history_id)
    return '<p class="sub">Nothing is kept yet: water and battery are recorded from its next report.</p>';
  if (!h) return '<p class="sub">Loading…</p>';
  if (h.error) return `<p class="sub">History unavailable: ${esc(h.error)}</p>`;
  if (!h.items.length) return '<p class="sub">No readings kept yet.</p>';
  const name = { 'water.level': 'Water', 'device.battery': 'Battery' };
  return `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Time</th><th>Reading</th><th>Value</th></tr></thead><tbody>${h.items
    .map(
      r =>
        `<tr><td>${esc(fmtWhen(r.observed_at))}</td><td>${esc(name[r.reading_type] || r.reading_type)}</td><td>${esc(Math.round(convertUnit(r.value, r.unit).value * 10) / 10)} ${esc(convertUnit(r.value, r.unit).unit || '')}</td></tr>`,
    )
    .join('')}</tbody></table></div>
    <p class="sub" style="margin-top:12px">Changes only, newest first. Missing history is not proof the device was idle.</p>`;
}
// Who drank at an RFID fountain (LPW-103): each tag seen, with the pet that owns it when there is one. Fetched at most
// once a minute and kept, like the history, because the body is repainted on every refresh.
const PL_PETS = { at: 0, data: null, error: '' };
const plHasTags = c => {
  const r = (c.petlibro || {}).readings || {};
  return c.category === 'fountain' && !!(r.last_drink_tag || r.last_drink_by);
};
function plPetsHtml(c) {
  if (PL_PETS.error) return `<p class="sub">Unavailable: ${esc(PL_PETS.error)}</p>`;
  if (!PL_PETS.data) return '<p class="sub">Loading…</p>';
  const f = (PL_PETS.data.fountains || []).find(x => x.serial === String(c.id));
  if (!f || !f.tags.length)
    return '<p class="sub">No drink with a tag at the bowl has been seen yet.</p>';
  const rows = f.tags
    .map(t => {
      const who = t.pet
        ? esc(t.pet.name)
        : `<span class="mut">Not assigned</span> <code>${esc(t.tag)}</code>`;
      const days = (t.history || []).map(d => d.drinks).join(' · ');
      const last = t.last_drink_at
        ? `${esc(fmtWhen(t.last_drink_at))}${t.last_drink_ml ? ` · ${esc(Math.round(t.last_drink_ml * 10) / 10)} mL` : ''}${t.last_drink_s ? ` · ${esc(Math.round(t.last_drink_s))} s` : ''}`
        : '—';
      return `<tr><td>${who}</td><td>${esc(t.drinks_today)}</td><td>${esc(t.water_today_ml)} mL</td><td>${last}</td><td class="mut">${esc(days)}</td></tr>`;
    })
    .join('');
  return `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Pet</th><th>Drinks today</th><th>Water today</th><th>Last drink</th><th>Drinks, last 7 days</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="sub" style="margin-top:12px">A drink with no tag at the bowl is not listed here. Give a tag to a pet in its profile to name it.</p>`;
}
async function loadPlPets(c) {
  if (!plHasTags(c) || Date.now() - PL_PETS.at < 60000) return;
  PL_PETS.at = Date.now();
  const r = await api('petlibro/pets');
  PL_PETS.error = r && r.error ? r.error : '';
  PL_PETS.data = r && !r.error ? r : PL_PETS.data;
  const slot = document.querySelector(
    '.plpanel[data-id="' + CSS.escape(String(c.id)) + '"] .pl-pets',
  );
  if (slot) slot.innerHTML = plPetsHtml(c);
}

async function loadPlHistory(c) {
  const id = (c.petlibro || {}).history_id;
  const key = String(c.id);
  const old = PL_HISTORY.get(key);
  if (!id || (old && Date.now() - old.at < 60000)) return;
  PL_HISTORY.set(key, { ...(old || { items: [] }), at: Date.now() });
  const r = await api('history/readings?limit=20&device=' + encodeURIComponent(id));
  PL_HISTORY.set(key, {
    ...(r.error ? { error: r.error, items: [] } : { items: r.items || [] }),
    at: Date.now(),
  });
  const slot = document.querySelector('.plpanel[data-id="' + CSS.escape(key) + '"] .pl-history');
  if (slot) slot.innerHTML = plHistoryHtml(c);
}

function plBody(c) {
  const p = c.petlibro || {};
  const id = 'p' + c.id;
  const dash = '—';
  const facts = [
    ['Serial', c.id],
    ['Firmware', p.software || dash],
    ['Hardware', p.hardware || dash],
    ['Signal', p.rssi === null || p.rssi === undefined ? dash : p.rssi + ' dBm'],
    ['Last heard', c.last_seen ? relTime(c.last_seen) : 'never'],
  ];
  const readings = Object.entries(p.readings || {});
  const note = `<div class="banner" data-k="exp">${icon('info')}<div><b>Experimental.</b> Petlibro support is written from another project's notes and checked so far on one Dockstream 2 Cordless. Expect gaps.</div></div>`;
  const sensors = plSensors(c);
  const state = block(
    id,
    'State',
    sensors.length
      ? `<div class="stats">${sensors
          .map(e =>
            statTile(e.name, fmtEntityValue(e), 'From the device report', {
              unknown: e.value === null || e.value === undefined,
              long: String(e.value).length > 12,
            }),
          )
          .join('')}</div>`
      : '<p class="sub">Nothing yet. It reports a few seconds after it connects.</p>',
  );
  const raw = readings.length
    ? block(
        id,
        'Raw readings',
        `<div class="stats">${readings
          .map(([k, v]) =>
            statTile(
              k,
              v === null || v === undefined ? 'Unknown' : esc(v),
              'As the device sent it',
              {
                unknown: v === null || v === undefined,
                long: String(v).length > 12,
              },
            ),
          )
          .join('')}</div>`,
      )
    : '';
  return withTabs(
    String(c.id),
    `<!--tab:overview-->${note}
    ${plActionsBlock(c)}
    ${state}
    ${block(id, 'Identity', `<dl class="dl">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl>`)}
    ${plHasTags(c) ? block(id, 'Who drank', `<div class="pl-pets">${plPetsHtml(c)}</div>`) : ''}
    ${block(id, 'History', `<div class="pl-history">${plHistoryHtml(c)}</div>`)}
    <!--tab:settings-->${canPlan(c) ? block(id, 'Feeding plan', `<div class="pl-plan">${planHtml(c)}</div>`) : ''}
    ${canPair(c) ? block(id, 'Pair a collar', `<div class="pl-pair">${pairHtml(c)}</div>`) : ''}
    ${plControlsBlock(c)}
    <!--tab:advanced-->${advancedBanner()}
    ${raw}
    ${dangerZone(id, {
      title: 'Forget ' + c.name,
      text: 'Removes it and the login LocalPaw learned for it, so the device is refused until you add it again. Kept history stays.',
      label: 'Forget this device',
      attrs: `data-action="petlibro-forget" data-serial="${esc(c.id)}"`,
    })}`,
    true,
    plTimelineHtml(c),
  );
}
// A Petlibro entity is changed through one endpoint that applies Home Assistant's own rules, so a value the device
// would refuse is refused here with the same words. Returns whether it was accepted.
async function plSetEntity(serial, key, value) {
  const r = await api('petlibro/entity', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial, key, value }),
  });
  if (!r || r.error || r.state === 'rejected') {
    toast('Error: ' + ((r && (r.error || r.detail)) || 'no answer from LocalPaw'));
    return false;
  }
  toast(r.request_id ? 'Sent to the device' : r.detail || 'Saved');
  if (r.request_id) watchReceipt(serial, key, r);
  return true;
}
onChange('petlibro-entity-switch', async el => {
  const { id, key } = el.dataset;
  const on = el.checked;
  if (
    key === 'pump_on' &&
    !on &&
    !confirm('Stop the pump? The fountain stops moving water until you turn it back on.')
  ) {
    el.checked = true;
    return;
  }
  if (!(await plSetEntity(id, key, on))) el.checked = !on;
});
onChange('petlibro-entity-select', async el => {
  if (
    el.dataset.key === 'polar_plate' &&
    !confirm('Move the plate to position ' + el.value + '? Stay near the feeder.')
  ) {
    el.selectedIndex = Math.max(
      0,
      [...el.options].findIndex(o => o.defaultSelected),
    );
    return;
  }
  await plSetEntity(el.dataset.id, el.dataset.key, el.value);
});
onAction('petlibro-entity-set', async el => {
  const input = el.closest('.cn').querySelector('input');
  if (input.value === '') return toast('Enter a value first');
  await plSetEntity(
    el.dataset.id,
    el.dataset.key,
    input.type === 'number' ? Number(input.value) : input.value,
  );
});
onAction('petlibro-entity-press', async el => {
  const { serial, key } = el.dataset;
  if (key === 'reset_filter' && !confirm('Reset the filter? Do this only after fitting a new one.'))
    return;
  if (
    key === 'calibrate_scale' &&
    !confirm(
      'Take the water container off the fountain first, then zero the scale? (Early beta: with the container still on, the fountain refuses.)',
    )
  )
    return;
  // The Polar's plates and lid move real parts (early beta): each press is confirmed, and Stop never is.
  const polarAsk = {
    polar_serve_1: 'Serve plate 1',
    polar_serve_2: 'Serve plate 2',
    polar_serve_3: 'Serve plate 3',
    polar_open: 'Open the lid',
    polar_close: 'Close the lid',
  }[key];
  if (
    polarAsk &&
    !confirm(
      polarAsk +
        '? Stay near the feeder: it is an early beta and nothing has been run on a real Polar by LocalPaw.',
    )
  )
    return;
  await plSetEntity(serial, key, true);
});
onAction('petlibro-feed', async el => {
  const serial = el.dataset.serial;
  const select = document.querySelector('[data-feed-portions="' + CSS.escape(serial) + '"]');
  const portions = Number(select && select.value);
  if (!(portions >= 1)) return;
  if (
    !confirm(
      `Dispense ${portions} portion${portions === 1 ? '' : 's'} now? It is sent once and not repeated, and cannot be taken back.`,
    )
  )
    return;
  el.disabled = true;
  const r = await api('petlibro/command', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial, control: 'feed_now', value: portions }),
  });
  el.disabled = false;
  if (!r || r.error || !r.request_id) {
    toast('Error: ' + ((r && r.error) || 'no answer from LocalPaw'));
    return;
  }
  toast('Sent once. If nothing is confirmed, check the bowl before asking again.');
  watchReceipt(serial, 'feed_now', r);
});
onAction('petlibro-forget', async el => {
  const serial = el.dataset.serial;
  if (
    !confirm(
      'Forget ' +
        serial +
        '? LocalPaw drops its saved login, so the device is refused until you add it again.',
    )
  )
    return;
  const r = await api('petlibro/forget', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial }),
  });
  toast(r && r.ok ? 'Forgotten' : 'Error: ' + ((r && r.error) || 'it was not there'));
  loadDevices();
});

function accSummary(a) {
  const seen = a.last_seen ? relTime(a.last_seen) : 'never reported';
  return `<span class="dot ${a.parent_online ? 'on' : 'off'}"></span>
    <b class="dp-name" title="${esc(a.name)}">${esc(a.name)}</b>
    <span class="chip">${esc(a.ble_type.toUpperCase())} · #${esc(a.petkit_id)}</span>
    ${a.parent_online ? '<span class="badge ble">BLE</span>' : '<span class="badge off">offline</span>'}
    ${a.parent_name ? `<span class="badge">relayed by ${esc(a.parent_name)}</span>` : '<span class="badge bad">no parent</span>'}
    ${a.relay === 'readings_only' ? '<span class="badge">readings only</span>' : ''}
    <span class="grow"></span>
    <span class="mut dp-meta">${esc((a.entities || []).length)} entities · ${esc(seen)}</span>`;
}

// ---------------- Drawer tabs ----------------
// A device's panel is one long list of cards. `renderPanelSections` and
// `accSections` mark where each card belongs with `<!--tab:name-->`, and this
// turns that into a tab bar with one tab showing: Overview (what it is doing,
// what you can press), Settings (what you can change), Advanced (what can break
// it) and Timeline (a hand-off to Activity). A tab with nothing in it is not
// shown, so a model with no settings does not get an empty one.
const TABS = [
  ['overview', 'Overview'],
  ['settings', 'Settings'],
  ['advanced', 'Advanced'],
  ['timeline', 'Timeline'],
];
//: The selected tab, per drawer. It was one value shared by every drawer, so a live update repainting
//: any OTHER device's panel reset it, and the open drawer jumped back to Overview every few seconds
//: (LPW-177). A drawer that is closed forgets its tab, so the next device opened starts on Overview.
const TAB_OF = new Map();
const tabOf = id => TAB_OF.get(String(id)) || 'overview';
// `#d3/settings` in the address opens device 3 on its Settings tab.
{
  const m = /^#(?:[da](\d+)|p(\w+))\/(\w+)$/.exec(location.hash);
  if (m && TABS.some(([k]) => k === m[3])) TAB_OF.set(m[1] !== undefined ? m[1] : m[2], m[3]);
}

// Open a device's drawer on a given tab (the wizard hands off here). Takes effect on the next paint.
function showDeviceTab(id, tab) {
  if (!TABS.some(([k]) => k === tab)) return;
  TAB_OF.set(String(id), tab);
}

function splitTabs(html) {
  const parts = {};
  let tab = 'overview';
  let last = 0;
  const re = /<!--tab:(\w+)-->/g;
  let m;
  while ((m = re.exec(html))) {
    parts[tab] = (parts[tab] || '') + html.slice(last, m.index);
    tab = m[1];
    last = re.lastIndex;
  }
  parts[tab] = (parts[tab] || '') + html.slice(last);
  return parts;
}

// The Timeline tab is the Activity page's own timeline, mounted here (timeline.js) and filtered to this
// device; the slot is where it goes.
function timelineTab(id) {
  return `<div class="tl-slot" data-tl-device="${esc(id)}"></div>`;
}

function withTabs(id, html, hasTimeline, timelineBody) {
  const parts = splitTabs(html);
  const avail = TABS.filter(([k]) => (k === 'timeline' ? hasTimeline : (parts[k] || '').trim()));
  let tab = tabOf(id);
  if (!avail.some(([k]) => k === tab)) tab = avail.length ? avail[0][0] : 'overview';
  const bar = `<div class="dtabs" role="tablist" aria-label="Device sections">${avail
    .map(
      ([k, label]) =>
        `<button type="button" role="tab" id="dtab-${k}" class="${k === tab ? 'on' : ''}" aria-selected="${k === tab}" aria-controls="dtabpanel" tabindex="${k === tab ? 0 : -1}" data-action="drawer-tab" data-tab="${k}">${label}</button>`,
    )
    .join('')}</div>`;
  const body = tab === 'timeline' ? (timelineBody ?? timelineTab(id)) : parts[tab] || '';
  return (
    bar +
    `<div class="dtab-body" id="dtabpanel" role="tabpanel" aria-labelledby="dtab-${tab}">${body}</div>`
  );
}
// Whether a refresh may repaint now: not under a field being typed in, but a focused tab is fine.
const typingIn = body =>
  body.contains(document.activeElement) && !document.activeElement.closest('.dtabs');
// A repaint replaces the tab buttons; hand the keyboard back to the selected one.
function refocusTab(wasTab) {
  if (!wasTab) return;
  const t = document.querySelector('#devDrawer .dtabs [aria-selected="true"]');
  if (t) t.focus({ preventScroll: true });
}
onAction('drawer-tab', el => {
  const viaKeyboard = !!window.__tabKey;
  window.__tabKey = false;
  const panel = el.closest('.devpanel');
  if (!panel) return;
  TAB_OF.set(panel.dataset.id, el.dataset.tab);
  const render = () => {
    if (panel.classList.contains('accpanel')) {
      const a = ACCESSORIES.find(x => x.petkit_id === Number(panel.dataset.id));
      if (a) paintBody(panel, accBody(a));
    } else if (panel.classList.contains('plpanel')) {
      const c = PLCARDS.get(panel.dataset.id);
      if (c) {
        paintBody(panel, plBody(c));
        loadPlHistory(c);
        loadPlPets(c);
        loadPlan(c);
        loadPair(c);
        loadPlTimeline(c);
      }
    } else paintPanelBody(Number(panel.dataset.id));
  };
  // paintPanelBody never repaints under a field being typed in; the tab just clicked is not one.
  if (document.activeElement) document.activeElement.blur();
  render();
  if (viaKeyboard) refocusTab(true);
});

const accBody = a => withTabs(a.petkit_id, accSections(a), false);
const renderPanelBody = d => withTabs(d.id, renderPanelSections(d), true);

// How this accessory is reached: through a PetKit device that relays for it (the default), or directly
// through a Bluetooth proxy near it. The switch is the only place the choice is made after adding it.
function directDetail(link) {
  const when = t => (t ? esc(relTime(t)) : '');
  const parts = [];
  parts.push(
    link.last_success_at
      ? `Last read ${when(link.last_success_at)}.`
      : 'It has not been read since LocalPaw started.',
  );
  if (link.heard_via_parent)
    parts.push(
      `It was still heard ${when(link.last_heard_at)}: a PetKit device that relays it keeps reporting, so its values are current.`,
    );
  if (link.last_ok === false) {
    parts.push(
      `<span class="mut">The last attempt ${when(link.last_at)} failed: ${esc(link.summary || link.last_error)}</span>`,
    );
    const n = link.failures || 0;
    if (n) parts.push(`${n} failed attempt${n === 1 ? '' : 's'} in a row.`);
    if (link.next_try_at) parts.push(`LocalPaw tries again ${esc(relUntil(link.next_try_at))}.`);
    if (link.hint) parts.push(`<span class="mut">${esc(link.hint)}</span>`);
    if ((link.proxies || []).length)
      parts.push(
        '<details><summary>What each proxy said</summary><ul>' +
          link.proxies.map(p => `<li><code>${esc(p.proxy)}</code>: ${esc(p.error)}</li>`).join('') +
          '</ul></details>',
      );
  } else if (link.next_try_at) parts.push(`Next reading ${esc(relUntil(link.next_try_at))}.`);
  return ' ' + parts.join(' ');
}

// How this accessory is reached, and the one switch that changes it.
function connectionBlock(a) {
  const direct = a.transport === 'direct';
  const link = a.direct || {};
  const state = direct
    ? `Read directly over Bluetooth (Home Assistant or a proxy).${directDetail(link)}`
    : `Relayed by ${a.parent_name ? esc(a.parent_name) : 'no device'}.`;
  const dat = ` data-id="${esc(a.petkit_id)}"`;
  let action;
  if (direct)
    action = a.link_with
      ? `<button type="button" class="act"${dat} data-action="ble-set-transport" data-transport="relay">Relay through ${esc(a.parent_name || 'its device')} again</button>`
      : '<span class="mut">It was added directly, so there is no device to go back to.</span>';
  else if (a.proxy_configured)
    action = `<button type="button" class="act"${dat} data-action="ble-set-transport" data-transport="direct">Read it directly</button>`;
  else
    action =
      '<span class="mut">To read it directly, turn on "Use Home Assistant\'s Bluetooth" in the add-on\'s Configuration, or set up a Bluetooth proxy (Add device, Bluetooth proxy).</span>';
  return block(
    'a' + a.petkit_id,
    'Connection',
    `<dl class="dl"><dt>${direct ? 'Reached through' : 'Relayed by'}</dt><dd>${
      direct
        ? 'Bluetooth (Home Assistant or a proxy)'
        : a.parent_name
          ? esc(a.parent_name) + ' #' + esc(a.link_with)
          : '—'
    }</dd><dt>Last reading</dt><dd>${a.last_seen ? esc(relTime(a.last_seen)) : 'never'}</dd><dt>Poll interval</dt><dd>${esc(a.interval)}s</dd></dl>
    <div class="setrow"><div class="od-fill"><div class="t">How it is reached</div><div class="h">${state}${help(
      'A fountain accepts one Bluetooth connection at a time, so it is either relayed by a PetKit device or read directly through a proxy, never both. Switching tells the device to stop scanning for it.',
    )}</div></div><div class="ctl">${action}</div></div>`,
  );
}
onAction('ble-set-transport', async el => {
  el.disabled = true;
  const r = await api('ble/' + encodeURIComponent(el.dataset.id) + '/transport', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ transport: el.dataset.transport }),
  });
  el.disabled = false;
  toast(r.error ? 'Error: ' + r.error : 'Switched');
  loadDevices();
});

// The accessory's drawer is the PetKit one with fewer parts: the same blocks, Actions first and sticky, then
// State, with Connection and Identity under them, and Settings for what can be changed. What differs is only
// what an accessory has to show.
function accActions(a, actions, canWrite) {
  const list = [
    {
      key: 'read_now',
      name: a.direct && a.direct.last_ok === false ? 'Retry now' : 'Read now',
      icon: 'refresh',
      group: 'Reading',
      primary: true,
      disabled: !canWrite,
      attrs: `data-action="ble-read-now" data-id="${esc(a.petkit_id)}"`,
    },
    ...actions.map(e => ({
      key: e.key,
      name: e.name,
      icon: 'tune',
      group: 'Device',
      disabled: !canWrite,
      attrs: `data-action="press-entity" data-id="${esc(a.petkit_id)}" data-key="${esc(e.key)}" data-kind="ble" data-name="${esc(e.name)}"`,
    })),
  ];
  return list;
}

function accSections(a) {
  const ents = a.entities || [];
  const sensors = ents.filter(e => e.component === 'sensor' || e.component === 'binary_sensor');
  const controls = ents.filter(e => ['switch', 'number', 'select'].includes(e.component));
  const actions = ents.filter(e => e.component === 'button');
  // Everything below that writes, or asks the parent for a reading, needs a parent on
  // MQTT. Offering it otherwise only produces a refusal.
  const canWrite = a.relay === 'full';
  const id = 'a' + a.petkit_id;
  const adapter = { id, actions: accActions(a, actions, canWrite) };
  const guessed = a.scan_type_is_guessed
    ? `<div class="banner" data-k="exp">${icon('alert')}<div><b>The scan type for this model is a guess.</b> Nobody has captured what a real ${esc(a.ble_type.toUpperCase())} pairing carries, so <code>${esc(a.wire_entry ? a.wire_entry.type : '?')}</code> is borrowed from its product line. If this accessory never reports, that number is the first thing to change: unpair and pair again with a different <b>Scan type</b>, and please say which value worked.</div></div>`
    : '';
  const readOnly =
    a.relay === 'readings_only'
      ? `${esc(a.parent_name)} ${esc(READINGS_ONLY_NOTE)}`
      : !canWrite && a.control_blocked
        ? `${esc(a.control_blocked)}.`
        : '';
  const lock = readOnly
    ? `<div class="banner" data-k="info">${icon('lock')}<div><b>${a.relay === 'readings_only' ? 'Readings only.' : 'Cannot be controlled right now.'}</b> ${readOnly}</div></div>`
    : '';
  const state = sensors.length
    ? stateBlock(
        { id, state: a.state, state_restored: false, state_updated_at: a.last_seen },
        sensors,
        ents,
      )
    : block(
        id,
        'State',
        '<p class="sub">Nothing reported yet. An accessory only speaks when its parent is asked to open a Bluetooth session to it.</p>',
      );
  const rows = [
    ['Bluetooth address', `<code>${esc(a.mac)}</code>`],
    ['Serial', esc(a.serial_number || '—')],
    ['Scan type', esc(a.wire_entry ? a.wire_entry.type : '—')],
    ['Entities', esc(ents.length)],
  ];
  return `<!--tab:overview-->${guessed}${lock}
  ${actionsBlock(adapter, {
    note: offlineNote(a.petkit_id, 'accessory'),
    sub: canWrite
      ? 'Read now is about the relay rather than the accessory: it speaks only when its parent is told to open a Bluetooth session, and otherwise that happens on a timer up to the poll interval away.'
      : 'Nothing can be sent to it until it can be reached; see the note above.',
  })}
  ${state}
  ${connectionBlock(a)}
  ${block(id, 'Identity', `<dl class="dl">${rows.map(([k, x]) => `<dt>${k}</dt><dd>${x}</dd>`).join('')}</dl>`)}
  <!--tab:settings-->${
    controls.length
      ? block(
          id,
          'Controls',
          controls.map(e => settingRow(a.petkit_id, e, 'ble', { disabled: !canWrite })).join(''),
          {
            sub: 'Settings travel as one block, so a change needs a reading first: before the accessory has reported, a write is refused rather than guessed at.',
          },
        )
      : ''
  }
  <!--tab:advanced-->${advancedBanner()}
  ${dangerZone(id, {
    title: 'Unpair this accessory',
    text: 'Its Home Assistant entities stay until you delete the device there.',
    label: 'Unpair',
    attrs: `data-action="ble-unpair" data-id="${esc(a.petkit_id)}" data-name="${esc(a.ble_type.toUpperCase())}"`,
  })}`;
}

// The header stays readable when collapsed, so it carries everything the old
// grid card showed — including the BLE accessory line, which lived ONLY on that
// card and would otherwise have been lost with it.
function panelSummary(d) {
  return `<span class="dot ${d.online ? 'on' : 'off'}"></span>
    <b class="dp-name" title="${esc(d.name)}">${esc(d.name)}</b>
    <span class="chip">${esc(d.type.toUpperCase())} · #${esc(d.id)}</span>
    ${linkBadge(d)}
    ${d.ble.length ? `<span class="badge">+${esc(d.ble.length)} BLE: ${d.ble.map(b => esc(b.type.toUpperCase())).join(', ')}</span>` : ''}
    <span class="grow"></span>
    <span class="mut dp-meta">${esc(d.entities)} entities · ${esc(d.queue)} queued · ${relTime(d.last_heartbeat || d.last_state_report || d.last_seen)}</span>`;
}

onToggle('dev-panel', el => {
  const id = Number(el.dataset.id);
  setSecOpen(id, 'panel', el.open);
  if (el.open) {
    if (DEV_DETAIL.has(id)) paintPanelBody(id);
    scheduleDetail(id);
  } else {
    // Drop the markup of a collapsed panel: it is not visible, it would keep
    // refreshing pointlessly, and with several devices it is a lot of DOM.
    TAB_OF.delete(el.dataset.id); // the next time it opens, it opens on Overview
    const body = el.querySelector('.devbody');
    unmountTimeline(); // it may be sitting in this body
    if (body) body.innerHTML = '';
  }
});
onToggle('dev-sec', el => {
  setSecOpen(el.dataset.id, el.dataset.sec, el.open);
});

// One request per device: the sidecars the detail view needs are folded into
// `api_device_detail` server-side. They used to be three extra round trips,
// which with a panel per device refreshing on every tick was four times the
// traffic for data that changes only when the user changes it.
async function fetchDeviceDetail(id) {
  return api('devices/' + id);
}

function paintPanelBody(id) {
  const panel = devPanel(id);
  if (!panel || !panel.open) return;
  const body = panel.querySelector('.devbody');
  const d = DEV_DETAIL.get(id);
  if (!body || !d) return;
  // Never redraw under the user's cursor: with N panels auto-refreshing every
  // ~10s, a repaint would silently wipe a half-typed raw command or schedule.
  if (typingIn(body)) return;
  // The Timeline tab refreshes itself (timeline.js listens to the same events), so a repaint here
  // would only tear it down and make its photos and clips blink.
  if (tabOf(id) === 'timeline' && body.querySelector('#timelineView')) return;
  unmountTimeline(); // before the markup it sits in is replaced
  const wasTab = !!document.activeElement.closest('.dtabs');
  const wasStuck = !!body.querySelector('.pin-bar.is-stuck');
  body.innerHTML = renderPanelBody(d);
  refocusTab(wasTab);
  setupPin(body, wasStuck);
  if (body.querySelector('#deferred-' + id)) loadDeferred(id);
  if (body.querySelector('#sounds-' + id)) loadSounds(id);
  const slot = body.querySelector('.tl-slot');
  if (slot) mountTimeline(slot, slot.dataset.tlDevice);
}

// The device echoes back which mugshots it actually holds, as the
// `discernPic` array of face ids in its state report. That readback is the one
// proof a dev_discern_pic payload was accepted: ids it does not recognise mean
// it is still matching against photos cached from PetKit's cloud.
function facesOnDevice(d, ourFaceIds) {
  const cached = (d.state || {}).discernPic;
  if (!Array.isArray(cached)) return '';
  if (!cached.length)
    return `<p class="sub">No mugshots cached on the device yet. It re-reads them at boot and
      about once an hour; a reboot forces it.</p>`;
  // Comparing against our own ids is the whole value of this readback: matching
  // ids prove the device took OUR mugshots, foreign ones say it is still
  // matching against PetKit's — which is exactly what proxy mode serves it.
  const ours = ourFaceIds || [];
  const foreign = cached.filter(id => !ours.includes(id));
  let verdict = '';
  if (ours.length && !foreign.length) {
    verdict = ' — yours, so the device is matching against your mugshots.';
  } else if (ours.length) {
    verdict = ` — <b>not yours</b>. It is still using photos from PetKit's cloud, which is what
      proxy mode hands it. Turn proxy off and reboot the device to switch it to your
      ${ours.length} mugshot${ours.length === 1 ? '' : 's'}.`;
  }
  return `<p class="sub">Cached on device: ${cached.length} mugshot${
    cached.length === 1 ? '' : 's'
  } <code>${esc(cached.join(', '))}</code>${verdict}</p>`;
}

const CAP_LABELS = {
  fullVideo: 'Recordings',
  eventImage: 'Snapshots',
  highLight: 'Highlights',
  dynamicVideo: 'Motion Clips',
};
onChange('set-capability', el => setCapability(Number(el.dataset.id), el.dataset.cap, el.checked));
async function setCapability(id, ct, on) {
  const r = await api('devices/' + id + '/capabilities', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ [ct]: on }),
  });
  toast(r.ok ? 'Saved' : 'Error: ' + (r.error || 'failed'));
}
onAction('delete-device', async el => {
  if (
    !confirm(
      `Delete ${el.dataset.name}?\n\nThis removes the device from the registry and all its Home Assistant entities. Events and media are kept.`,
    )
  )
    return;
  const r = await api('devices/' + encodeURIComponent(el.dataset.id), { method: 'DELETE' });
  toast(r.ok ? 'Device removed' : 'Error: ' + (r.error || 'failed'));
  loadDevices();
});

// --- deferred feeds ---

async function loadDeferred(deviceId) {
  const id = String(deviceId);
  const r = await api('devices/' + encodeURIComponent(id) + '/deferred-feed');
  if (r.error) return;
  const items = r.deferred || [];
  const before = JSON.stringify(DEFERRED.get(id));
  DEFERRED.set(id, items);
  const el = document.getElementById('deferred-' + id);
  if (el && before !== JSON.stringify(items)) el.innerHTML = deferredList(id);
}

onAction('add-deferred', async el => {
  const form = document.getElementById('deferred-form-' + el.dataset.id);
  if (!form) return;
  const date = form.querySelector('[data-field="date"]').value;
  const time = form.querySelector('[data-field="time"]').value;
  const a1 = parseInt(form.querySelector('[data-field="a1"]').value) || 0;
  const a2 = parseInt(form.querySelector('[data-field="a2"]')?.value) || 0;
  if (!date || !time) {
    toast('Pick a date and time');
    return;
  }
  const r = await api('devices/' + encodeURIComponent(el.dataset.id) + '/deferred-feed', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ date, time, a1, a2 }),
  });
  toast(r.ok ? 'Feed scheduled' : 'Error: ' + (r.error || 'failed'));
  loadDeferred(el.dataset.id);
});

onAction('delete-deferred', async el => {
  const r = await api(
    'devices/' +
      encodeURIComponent(el.dataset.id) +
      '/deferred-feed/' +
      encodeURIComponent(el.dataset.fid),
    { method: 'DELETE' },
  );
  toast(r.ok ? 'Removed' : 'Error: ' + (r.error || 'failed'));
  loadDeferred(el.dataset.id);
});

// --- custom sounds ---

async function loadSounds(deviceId) {
  const id = String(deviceId);
  const r = await api('devices/' + encodeURIComponent(id) + '/sounds');
  if (r.error) return;
  const list = r.sounds || [];
  const before = JSON.stringify(SOUNDS.get(id));
  SOUNDS.set(id, list);
  const el = document.getElementById('sounds-' + id);
  if (el && before !== JSON.stringify(list)) el.innerHTML = soundsList(id);
}

document.addEventListener('change', async e => {
  const el = e.target;
  if (!el.dataset || el.dataset.action !== 'upload-sound') return;
  const file = el.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append('file', file);
  const r = await api('devices/' + encodeURIComponent(el.dataset.id) + '/sounds', {
    method: 'POST',
    body: fd,
  });
  toast(r.ok ? 'Uploaded' : 'Error: ' + (r.error || 'failed'));
  el.value = '';
  loadSounds(el.dataset.id);
});

onAction('play-sound', async el => {
  const r = await api(
    'devices/' + encodeURIComponent(el.dataset.id) + '/sounds/' + el.dataset.sid + '/play',
    { method: 'POST' },
  );
  toast(r.ok ? 'Playing' : 'Error: ' + (r.error || 'failed'));
});

onAction('select-sound', async el => {
  const r = await api(
    'devices/' + encodeURIComponent(el.dataset.id) + '/sounds/' + el.dataset.sid + '/select',
    { method: 'POST' },
  );
  toast(r.ok ? 'Selected' : 'Error: ' + (r.error || 'failed'));
});

onAction('delete-sound', async el => {
  if (!confirm('Delete this sound?')) return;
  const r = await api(
    'devices/' + encodeURIComponent(el.dataset.id) + '/sounds/' + el.dataset.sid,
    { method: 'DELETE' },
  );
  toast(r.ok ? 'Deleted' : 'Error: ' + (r.error || 'failed'));
  loadSounds(el.dataset.id);
});

onAction('ble-unpair', async el => {
  if (
    !confirm(
      `Unpair the ${el.dataset.name}?\n\nIts Home Assistant entities stay until you delete the device there.`,
    )
  )
    return;
  const r = await api('ble/' + encodeURIComponent(el.dataset.id), { method: 'DELETE' });
  toast(r.ok ? 'Unpaired' : 'Error: ' + (r.error || 'failed'));
  loadDevices();
});

// An empty box means "no override", which is a real value here and not a
// missing one — it hands the device back to whatever it reported for itself.
onAction('set-product-key', async el => {
  const key = el
    .closest('.codebox, .ctrl')
    .querySelector('[data-input="product-key"]')
    .value.trim();
  const r = await api('devices/' + el.dataset.id + '/product-key', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ product_key: key }),
  });
  if (!r.ok) return toast('Error: ' + (r.error || 'failed'));
  toast('Product key saved. Restart the device so it requests its MQTT identity again.');
  loadDevices();
});

onAction('set-timezone', el => {
  const box = el.closest('.setrow, .ctrl').querySelector('[data-input="tz-offset"]');
  const raw = (box.value || '').trim();
  setTimezone(Number(el.dataset.id), raw === '' ? null : Number(raw));
});
async function setTimezone(id, offset) {
  const r = await api('devices/' + id + '/timezone', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ timezone: offset }),
  });
  if (!r.ok) return toast('Error: ' + (r.error || 'failed'));
  // "Sent" is not "visible": the device applies it at once but only echoes it
  // back on its next property post, which arrives on its own schedule.
  toast(r.delivered === 'mqtt' ? 'Sent to the device' : 'Saved — applies on its next check-in');
  loadDevices();
}

onChange('set-log-upload', el => setLogUpload(Number(el.dataset.id), el.checked));
async function setLogUpload(id, on) {
  const r = await api('devices/' + id + '/logs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ log_upload_enabled: on }),
  });
  toast(r.ok ? 'Saved' : 'Error: ' + (r.error || 'failed'));
}

// Which card each HA component lands in. Declared rather than implied by a
// chain of filters, so a component that gains no home shows up as a visible
// warning instead of silently vanishing from the panel while still being
// published to Home Assistant — which is exactly what happened to `text`,
// `event`, `camera` and `image`.
const ENTITY_SECTION = {
  sensor: 'state',
  binary_sensor: 'state',
  switch: 'controls',
  number: 'controls',
  select: 'controls',
  // A single time of day — the W7H's drain and flush hours. It sits with the
  // Schedules, because from the owner's side "when does it flush" and "when is
  // it quiet" are one question, and splitting them across two cards described
  // OUR storage rather than their fountain. The split it used to follow is
  // real, but it is a Home Assistant limitation: HA has no entity for a list
  // of ranges, so only the single-point fields can be entities at all. The
  // panel is under no such constraint.
  time: 'schedules',
  button: 'actions',
  text: 'schedules',
  // No card of its own. An event entity is momentary — it fires and keeps no
  // value — so the card that used to list them could only ever print the
  // event_types they declare, never anything that happened. What happened is
  // the Timeline's job. They are still reachable, under "All entities" in the State block.
  event: 'entity-list-only',
  camera: 'camera',
  image: 'camera',
};

// Offline warns here and does not disable: the watchdog can be wrong, and this drawer is the
// escape hatch for sending a command anyway. The cards grey out (LPW-171); same sentence.
function offlineNote(id, kind) {
  const why = whyDisabled(id, kind);
  return why
    ? `<p class="dwhy">${icon('info', { cls: 'inl' })}<span>${esc(why)} You can still send it from here.</span></p>`
    : '';
}

// ---------------- Blocks ----------------
// One concept per block (the concept's drawer.js `block`): a title, an optional sentence under it, and a
// chevron that folds it. What is folded is remembered per device and title, because the body is repainted
// from the device's own state every few seconds and would otherwise unfold itself.
const COLLAPSED = new Set();
const blockDomId = key => 'bb-' + key.replace(/\W/g, '');
/** Mark a block, by its key, as folded before it is first drawn (for blocks written in the page's HTML). */
export const startCollapsed = key => COLLAPSED.add(key);
function block(id, title, body, { sub = '', cls = '', attr = '' } = {}) {
  const key = id + ':' + title;
  const col = COLLAPSED.has(key);
  const bid = blockDomId(key);
  return `<section class="card block${cls ? ' ' + cls : ''}${col ? ' is-collapsed' : ''}" ${attr}>
    <div class="block-h"><h3 class="blk-h"><button type="button" class="blk-t" data-action="toggle-block" data-key="${esc(key)}" aria-expanded="${!col}" aria-controls="${bid}">${esc(title)}<span class="blk-chev">${outlineIcon('chevron-down')}</span></button></h3></div>
    <div class="block-body" id="${bid}"${col ? ' hidden' : ''}>${sub ? `<p class="sub">${sub}</p>` : ''}${body}</div></section>`;
}
onAction('toggle-block', el => {
  const key = el.dataset.key;
  const col = !COLLAPSED.has(key);
  if (col) COLLAPSED.add(key);
  else COLLAPSED.delete(key);
  el.setAttribute('aria-expanded', String(!col));
  el.closest('.block').classList.toggle('is-collapsed', col);
  const body = document.getElementById(el.getAttribute('aria-controls'));
  if (body) body.hidden = col;
});

// ---------------- Actions ----------------
// Grouped by what an action does (the server says which group and icon: web/api/devices.py), so a row of
// eleven buttons reads as Cleaning, Maintenance, Device. The cleaning and feeding ones are the filled ones.
const PRIMARY_ACTIONS = new Set(['cleaning_start', 'feed']);
const actionAttrs = (d, a) =>
  a.attrs ||
  `data-action="send-action" data-id="${esc(d.id)}" data-key="${esc(a.key)}" data-destructive="${a.destructive ? 1 : 0}" data-name="${esc(a.name)}"${a.prompt ? ` data-prompt="${esc(a.prompt)}"` : ''}`;
const actionBtn = (d, a) =>
  `<button type="button" class="act${a.destructive ? ' danger' : ''}${PRIMARY_ACTIONS.has(a.key) || a.primary ? ' primary' : ''}"${a.disabled ? ' disabled' : ''} ${actionAttrs(d, a)}>${outlineIcon(a.icon || 'tune')}${esc(a.name)}</button>`;

// What sticks to the top of the drawer once the Actions block has scrolled away: the first two actions and a
// menu for the rest (the concept's `pin-bar`). Three or fewer all fit, so they all go in the bar.
function pinBar(d) {
  const all = d.actions;
  const shown = all.length > 3 ? all.slice(0, 2) : all;
  const rest = all.length > 3 ? all.slice(2) : [];
  const more = rest.length
    ? `<span class="more-wrap"><button type="button" class="act" data-action="more-menu" aria-haspopup="menu" aria-expanded="false" aria-label="More actions">${icon('dots-v')}</button><div class="more-menu" role="menu" hidden>${rest
        .map(
          a =>
            `<button type="button" role="menuitem" class="fm-item${a.destructive ? ' danger' : ''}"${a.disabled ? ' disabled' : ''} ${actionAttrs(d, a)}>${outlineIcon(a.icon || 'tune')}${esc(a.name)}</button>`,
        )
        .join('')}</div></span>`
    : '';
  return `<div class="pin-bar" data-pinbar><div class="pin-bar-in" role="group" aria-label="Actions">${shown.map(a => actionBtn(d, a)).join('')}${more}</div></div>`;
}

function actionsBlock(d, { sub, note } = {}) {
  if (!d.actions.length) return '';
  const groups = [];
  for (const a of d.actions) {
    let g = groups.find(x => x.name === a.group);
    if (!g) groups.push((g = { name: a.group || 'Other', items: [] }));
    g.items.push(a);
  }
  // Only the destructive actions ask (web/api/devices.py DESTRUCTIVE_ACTIONS), so that is all it says.
  const via = d.mqtt_connected
    ? 'It has a live MQTT session, so a command reaches it at once.'
    : 'It is not on MQTT, so a command waits for its next HTTP heartbeat, about 10 seconds.';
  const body = `${note === undefined ? offlineNote(d.id, 'device') : note}<div class="pin-body">${groups
    .map(
      g =>
        `<div class="pin-grp"><span class="eyebrow">${esc(g.name)}</span><div class="pin-acts">${g.items.map(a => actionBtn(d, a)).join('')}</div></div>`,
    )
    .join('')}</div><span class="cmd-out mut"></span>`;
  return (
    pinBar(d) +
    block(d.id, 'Actions', body, {
      sub: sub || `Actions that cannot be undone ask before they run. ${via}`,
      attr: 'data-pincard',
    })
  );
}

// Show the bar only while the Actions block is out of sight above the top. The tab bar is sticky over the
// top of the scroller, so it counts as outside the viewport (the rootMargin).
let PIN_IO = null;
function setupPin(panel, wasStuck) {
  if (PIN_IO) {
    PIN_IO.disconnect();
    PIN_IO = null;
  }
  const bar = panel.querySelector('[data-pinbar]');
  const card = panel.querySelector('[data-pincard]');
  const root = panel.closest('.drawer-body');
  if (!bar || !card || !root || !('IntersectionObserver' in window)) return;
  // A repaint replaces the bar, so carry its state over rather than fading it in again every few seconds.
  if (wasStuck) bar.classList.add('is-stuck');
  const tabs = panel.querySelector('.dtabs');
  const margin = -((tabs ? tabs.offsetHeight : 45) + 1);
  PIN_IO = new IntersectionObserver(
    es =>
      bar.classList.toggle(
        'is-stuck',
        !es[0].isIntersecting && es[0].boundingClientRect.top < es[0].rootBounds.top + 1,
      ),
    { root, threshold: 0, rootMargin: `${margin}px 0px 0px 0px` },
  );
  PIN_IO.observe(card);
}

// ---------------- State and Identity ----------------
// State is a grid of small tiles, one reading each: its name, the value large, and where it came from.
// The pieces every kind of device shares. A card looks the same for a PetKit box, a Petlibro fountain and a
// Bluetooth accessory; only what is in it changes.
function statTile(name, shown, src, { unknown = false, long = false } = {}) {
  return `<div class="stat"${unknown ? ' data-k="unknown"' : ''}><div class="stat-k">${esc(name)}</div><div class="stat-v${long ? ' long' : ''}">${shown}</div><div class="stat-s">${esc(src)}</div></div>`;
}
const advancedBanner = () =>
  `<div class="banner" data-k="warn">${icon('alert')}<div><b>Advanced.</b> These tools talk to the device directly. A wrong value can stop it from working until it is reset.</div></div>`;
// "Danger zone": one row per destructive thing, the same block and the same red button for every device.
function dangerZone(id, { title, text, label, attrs }) {
  return block(
    id,
    'Danger zone',
    `<div class="setrow"><div class="od-fill"><div class="t">${esc(title)}</div><div class="h">${esc(text)}</div></div>
      <div class="ctl"><button type="button" class="act danger" ${attrs}>${esc(label)}</button></div></div>`,
    { cls: 'danger' },
  );
}

function stateBlock(d, sensors, ents) {
  if (!sensors.length) return '';
  const src = d.state_restored
    ? `Last reading ${relTime(d.state_updated_at)} (cached)`
    : 'From the device report';
  const tiles = sensors
    .map(e => {
      const unknown = e.value === null || e.value === undefined;
      const shown = unknown ? 'Unknown' : fmtEntityValue(e);
      const long = !unknown && String(e.value).length > 12;
      return statTile(e.name, shown, src, { unknown, long });
    })
    .join('');
  const open = key => (secOpen(d.id, key, false) ? 'open' : '');
  return block(
    d.id,
    'State',
    `<div class="stats">${tiles}</div>
    <details class="adv" data-toggle="dev-sec" data-id="${esc(d.id)}" data-sec="rawstate" ${open('rawstate')}><summary>Raw JSON</summary><pre>${esc(JSON.stringify(d.state, null, 2))}</pre></details>
    <details class="adv" data-toggle="dev-sec" data-id="${esc(d.id)}" data-sec="allents" ${open('allents')}><summary>All entities (${esc(ents.length)})</summary><p class="sub">The full list Home Assistant has, controls and buttons included, with each one's path in the state, so you can check the two agree.</p>${entityTable(d, ents, true)}</details>`,
  );
}

function identityBlock(d) {
  const dash = '<span class="mut">—</span>';
  const v = (x, code) =>
    x === null || x === undefined || x === '' ? dash : code ? `<code>${esc(x)}</code>` : esc(x);
  const rows = [
    ['Serial', v(d.sn)],
    ['MAC', v(d.mac)],
    ['Firmware', v(d.firmware)],
    ['Last heartbeat', d.last_heartbeat ? esc(relTime(d.last_heartbeat)) : 'never'],
    [
      'Last telemetry',
      d.state_updated_at
        ? `${esc(relTime(d.state_updated_at))}${d.state_restored ? ' (cached, restored after a restart)' : ''}`
        : 'never',
    ],
    ['Queued commands', esc(d.queue)],
    ['HTTP messages', esc(d.http_count)],
    ['MQTT messages', esc(d.mqtt_count)],
    ['Product key', v(d.pk, true)],
    ['Device name', v(d.dn, true)],
  ];
  return block(
    d.id,
    'Identity',
    `<dl class="dl">${rows.map(([k, x]) => `<dt>${k}</dt><dd>${x}</dd>`).join('')}</dl>`,
  );
}

// ---------------- Advanced ----------------
// Same blocks as the rest of the drawer, in the concept's order: a warning that these tools talk to the device
// directly, the product key, debug logging, diagnostics, what the panel does not understand, a raw command and,
// last and in the error colour, the one thing that cannot be undone.
function advancedTab(d, unrouted) {
  return [
    advancedBanner(),
    productKeyBlock(d),
    debugBlock(d),
    renderSection('raw-schedules', d),
    diagnosticsBlock(d),
    notShownBlock(d, unrouted),
    rawCommandBlock(d),
    dangerBlock(d),
  ].join('\n');
}

function productKeyBlock(d) {
  return block(
    d.id,
    'MQTT product key',
    `<div class="codebox"><input type="text" maxlength="64" value="${esc(d.pk)}" aria-label="MQTT product key" data-input="product-key">
      <button type="button" class="act" data-action="copy-url" data-url="${esc(d.pk)}">Copy</button>
      <button type="button" class="act primary" data-action="set-product-key" data-id="${esc(d.id)}">Save</button></div>`,
    {
      sub: 'If your device requires its original product key, enter the value observed from PetKit. Disconnect it from MQTT first, then restart it after saving.',
    },
  );
}

function debugBlock(d) {
  if (!d.logInfo) return '';
  const why = d.logInfo.reason
    ? ` <b>Cannot collect right now:</b> ${esc(DEVLOG_REASONS[d.logInfo.reason] || d.logInfo.reason)}.`
    : '';
  return block(
    d.id,
    'Debug logging',
    `<div class="setrow"><div class="od-fill"><label class="t" for="dbg-${esc(d.id)}">Collect debug logs for this device</label>
      <div class="h">The firmware's own view of what it was doing, in the <a data-action="goto-tab" data-tab="log">Log</a> tab.${why}${help(
        'Lets the device upload its own devRun.log here instead of to PetKit. Needs the cacert patcher, since the upload is HTTPS to our self-signed bucket. The device decides when to send one — a reboot is the usual trigger.',
      )}</div></div>
      <div class="ctl"><label class="sw"><input type="checkbox" id="dbg-${esc(d.id)}" ${d.logInfo.log_upload_enabled ? 'checked' : ''} data-change="set-log-upload" data-id="${esc(d.id)}"><span class="sl"></span></label></div></div>`,
  );
}

function diagnosticsBlock(d) {
  const j = v => esc(JSON.stringify(v, null, 2));
  return block(
    d.id,
    'Diagnostics',
    `<div class="diag-grid">
      <div><b>Last HTTP state_report</b><pre>${j(d.diag.last_state_report || { note: 'none yet' })}</pre></div>
      <div><b>Last MQTT property.post</b><pre>${j(d.diag.last_property || { note: 'none yet' })}</pre></div></div>
    <b>MQTT connection</b><pre>${j(d.diag.last_connect || { note: 'no MQTT connect seen — device is on HTTP heartbeat' })}</pre>`,
    { sub: 'The last messages the device sent, as received.' },
  );
}

function notShownBlock(d, unrouted) {
  if (!unrouted.length) return '';
  return block(
    d.id,
    'Not shown above',
    `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Field</th><th>Kind</th><th>Key</th></tr></thead><tbody>${unrouted
      .map(
        e =>
          `<tr><td>${esc(e.name)}</td><td class="mono">${esc(e.component)}</td><td class="mono">${esc(e.key)}</td></tr>`,
      )
      .join('')}</tbody></table></div>`,
    {
      sub: 'Entities published to Home Assistant that this panel has no card for, which means <code>ENTITY_SECTION</code> in <code>devices.js</code> is missing an entry. Please report it.',
      cls: 'warn-block',
    },
  );
}

function rawCommandBlock(d) {
  return block(
    d.id,
    'Raw command',
    `<div class="field"><label for="raw-${esc(d.id)}">Command JSON</label>
      <textarea class="cmd-raw" id="raw-${esc(d.id)}" rows="4" spellcheck="false"></textarea>
      <span class="hint">Publishes VERBATIM — nothing is added. The firmware dispatches on <code>method</code>, so an envelope without one does nothing at all. Sent over MQTT if the device has a session, else queued for its heartbeat.</span></div>
    <div class="blk-foot"><button type="button" class="act" data-action="send-raw" data-id="${esc(d.id)}">Send</button></div>
    <p class="sub" style="margin-top:12px">Examples — click one to load it:</p>
    <div class="blk-foot" style="flex-wrap:wrap;margin-top:4px">${RAW_EXAMPLES.map(
      x =>
        `<button type="button" class="act" data-action="load-raw-example" data-body="${esc(JSON.stringify(x.body))}">${esc(x.label)}</button>`,
    ).join('')}</div>`,
  );
}

function dangerBlock(d) {
  return dangerZone(d.id, {
    title: 'Remove this device',
    text: 'Deletes it from the registry and removes all its Home Assistant entities. Events and media are kept.',
    label: 'Remove device',
    attrs: `data-action="delete-device" data-id="${esc(d.id)}" data-name="${esc((d.type || '').toUpperCase() + ' ' + (d.serial_number || d.id))}"`,
  });
}

// ---------------- Settings ----------------
// Every card here is a `block` (collapsible, same spacing as the Overview) and every setting in it is a row:
// its name and what it does on the left, the control on the right.
function controlsBlock(d, controls) {
  if (!controls.length) return '';
  return block(
    d.id,
    'Controls',
    offlineNote(d.id, 'device') + controls.map(e => settingRow(d.id, e)).join(''),
    {
      sub: 'Each change is sent to the device. It is marked confirmed only once the device’s own report shows it.',
    },
  );
}

function capRow(id, ct, on) {
  return `<div class="setrow"><div class="od-fill"><label class="t" for="cap-${esc(id)}-${esc(ct)}">${esc(CAP_LABELS[ct] || ct)}</label><div class="h">${esc(ENTITY_DESC[ct] || '')}</div></div>
    <div class="ctl"><label class="sw"><input type="checkbox" id="cap-${esc(id)}-${esc(ct)}" ${on ? 'checked' : ''} data-change="set-capability" data-id="${esc(id)}" data-cap="${esc(ct)}"><span class="sl"></span></label></div></div>`;
}
function mediaBlock(d) {
  if (!(d.is_camera && d.capInfo)) return '';
  return block(
    d.id,
    'Media',
    Object.entries(d.capInfo.capabilities)
      .map(([ct, on]) => capRow(d.id, ct, on))
      .join(''),
    {
      sub: "Turns an upload off at the source: the device stops sending that media at all, so there is nothing to prune and no bandwidth spent. Takes effect on the device's next STS poll.",
    },
  );
}

const TZ_SOURCE = {
  override: 'this override',
  device: 'what the device reported',
  server: "this server's clock",
};
function timezoneBlock(d) {
  const z = d.timezoneInfo;
  if (!z) return '';
  const eff = `UTC${z.effective >= 0 ? '+' : ''}${esc(z.effective)}`;
  const why = `${TZ_SOURCE[z.source] || esc(z.source)}${z.locale ? ` · ${esc(z.locale)}` : ''}${z.reported != null ? ` · device said ${esc(z.reported)}` : ''}`;
  return block(
    d.id,
    'Timezone',
    `<div class="setrow"><div class="od-fill"><label class="t" for="tz-${esc(d.id)}">Offset from UTC</label>
      <div class="h">Effective <b>${eff}</b>, from ${why}. Leave it empty to follow the device.${help(
        'The device has no clock of its own: it is given an offset once, over Bluetooth, and burns it into its video watermarks. Setting one here pushes it to a device that is already paired, so a box provisioned before this field existed can be corrected without re-provisioning. The device reports back to one decimal, so 5.75 reads as 5.8.',
      )}</div></div>
      <div class="ctl"><span class="cn"><input type="number" id="tz-${esc(d.id)}" class="inp-num" min="-12" max="14" step="0.25" placeholder="auto"
        value="${z.override == null ? '' : esc(z.override)}" data-input="tz-offset" data-id="${esc(d.id)}">
      <button type="button" class="act" data-action="set-timezone" data-id="${esc(d.id)}">Set</button></span></div></div>`,
    { sub: 'Used for schedules and for the times in the timeline.' },
  );
}

// ---- Sounds and deferred feeds (feeders) ----
// Fetched once per device and drawn from this cache on every repaint, so the lists do not flash back to
// "Loading" each time the panel redraws; a fetch that changes nothing repaints nothing.
const SOUNDS = new Map();
const DEFERRED = new Map();

function soundsList(id) {
  const sounds = SOUNDS.get(String(id));
  if (!sounds) return '<p class="sub">Loading…</p>';
  if (!sounds.length) return '';
  return `<ul class="rtl">${sounds
    .map(
      s => `<li>${outlineIcon('volume')}<div class="od-fill"><b>${esc(s.name || 'Sound ' + s.id)}</b><div class="xs mut">${(s.size / 1024).toFixed(0)} KB</div></div>
      <button type="button" class="act" data-action="play-sound" data-id="${esc(id)}" data-sid="${s.id}">Play</button>
      <button type="button" class="act" data-action="select-sound" data-id="${esc(id)}" data-sid="${s.id}">Select</button>
      <button type="button" class="act danger" data-action="delete-sound" data-id="${esc(id)}" data-sid="${s.id}">Delete</button></li>`,
    )
    .join('')}</ul>`;
}
function soundsBlock(d) {
  if (!(d.is_camera && d.is_feeder)) return '';
  return block(
    d.id,
    'Sounds',
    `<div class="setrow"><div class="od-fill"><div class="t">Custom sounds</div><div class="h">Upload an audio file for the device to play. It downloads the file itself.</div></div>
      <div class="ctl"><label class="act" style="cursor:pointer">${icon('upload')}Upload sound
        <input type="file" accept="audio/*" style="display:none" data-action="upload-sound" data-id="${esc(d.id)}"></label></div></div>
      <div id="sounds-${esc(d.id)}">${soundsList(d.id)}</div>`,
  );
}

function isDualFeeder(id) {
  return !!DEVICES.find(x => String(x.id) === String(id))?.is_dual_feeder;
}

function deferredList(id) {
  const items = DEFERRED.get(String(id));
  if (!items) return '<p class="sub">Loading…</p>';
  if (!items.length)
    return '<p class="sub">No feeds are waiting. A feed you set for a date and time is held here until it is due.</p>';
  return `<ul class="rtl">${items
    .map(x => {
      const dt = new Date(x.fire_at * 1000);
      const when = `${dt.toLocaleDateString()} ${fmtClock(x.fire_at)}`;
      const dual = isDualFeeder(id);
      // A single hopper has no second amount to show, even though the stored feed carries an `a2` of 0.
      const amounts = [x.a1 != null || x.a2 != null ? (dual ? [x.a1, x.a2] : [x.a1]) : [x.a]]
        .flat()
        .map(Number)
        .map((n, i, all) => (all.length > 1 ? `Hopper ${i + 1}: ${n || 0}` : `Portions: ${n || 0}`))
        .join(' · ');
      return `<li>${outlineIcon('pause')}<div class="od-fill"><b>${esc(when)}</b><div class="xs mut">${esc(amounts)}</div></div>
        <button type="button" class="act" data-action="delete-deferred" data-id="${esc(id)}" data-fid="${esc(x.id)}">Cancel</button></li>`;
    })
    .join('')}</ul>`;
}
function deferredBlock(d) {
  if (!d.is_feeder) return '';
  const dual = !!d.is_dual_feeder;
  return block(
    d.id,
    'Deferred feeds',
    `<div id="deferred-${esc(d.id)}">${deferredList(d.id)}</div>
    <div class="setrow-form" id="deferred-form-${esc(d.id)}">
      <label>Date <input type="date" data-field="date"></label>
      <label>Time <input type="time" data-field="time"></label>
      <label>${dual ? 'Hopper 1' : 'Portions'} <input type="number" data-field="a1" min="0" max="20" value="1"></label>
      ${dual ? '<label>Hopper 2 <input type="number" data-field="a2" min="0" max="20" value="0"></label>' : ''}
      <button type="button" class="act" data-action="add-deferred" data-id="${esc(d.id)}">${icon('plus')}Schedule a feed</button>
    </div>`,
    { sub: 'One-off feeds for a date and time. Cancel one to stop it being sent.' },
  );
}

// ---- Bluetooth accessories ----
function bleBlock(d) {
  const paired = d.ble || [];
  return block(
    d.id,
    'Bluetooth accessories',
    `${
      d.ble_relay === 'readings_only'
        ? `<div class="banner" data-k="warn"><div><b>Readings only through this device.</b> This ${esc(d.name || d.type.toUpperCase())} ${esc(READINGS_ONLY_NOTE)}</div></div>`
        : ''
    }${
      paired.length
        ? `<ul class="rtl">${paired
            .map(
              b => `<li>${icon('bluetooth')}<div class="od-fill"><b>${esc(b.type.toUpperCase())}</b> <span class="mut">#${esc(b.id)}</span><div class="xs mut"><code>${esc(b.mac)}</code></div></div>
        <button type="button" class="act danger" data-action="ble-unpair" data-id="${esc(b.id)}" data-name="${esc(b.type.toUpperCase())}">Unpair</button>
        <button type="button" class="act icon-btn" data-action="open-device" data-key="a${esc(b.id)}" aria-label="Open ${esc(b.type.toUpperCase())}" title="Open details">${icon('chevron-right')}</button></li>`,
            )
            .join('')}</ul>`
        : '<p class="sub">Nothing paired.</p>'
    }
    <div class="blk-foot"><button type="button" class="act" data-action="wiz-relay-from" data-id="${esc(d.id)}">${icon('plus')}Add an accessory through this device</button>${help(
      'Opens the Add device wizard on this device: import from your PetKit account, move one you already added, or enter its Bluetooth address and pairing secret.',
    )}</div>`,
    {
      sub: `A Pura Air spray or an EverSweet fountain has no network of its own. This device relays for it over Bluetooth.${help(
        "The device never goes looking for accessories: it asks us for a list of Bluetooth addresses and scans for exactly those, and no firmware can report a new one back. Pairing normally happens in PetKit's app, so with the app gone it is added through the Add device wizard.",
      )}`,
    },
  );
}

function renderPanelSections(d) {
  const ents = d.entities || [];
  const section = e => ENTITY_SECTION[e.component];
  // Capability toggles get their own card below, and the AI detections live on
  // the AI / Pets tab next to the pets they are about — same underlying
  // entities/API, friendlier grouping. Both excluded here or they appear twice.
  //
  // The AI half is conditional on this device HAVING that card: a feeder shares
  // `pet_detection` with the fountain but has no on-device AI, so relocating it
  // there would delete the control rather than move it.
  const relocated = e =>
    e.value_path.startsWith('capabilities.') || (d.supports_ai && AI_ENTITY_KEYS.includes(e.key));
  // `config`/`diagnostic` sort last within their card, the way HA groups them.
  // Grouping only — filtering any of it out would re-create the divergence in
  // the other direction.
  const byCategory = (a, b) => (a.entity_category ? 1 : 0) - (b.entity_category ? 1 : 0);

  const sensors = ents
    .filter(e => section(e) === 'state' && !e.key.startsWith('hall_'))
    .sort(byCategory);
  const controls = ents.filter(e => section(e) === 'controls' && !relocated(e)).sort(byCategory);
  const schedules = ents.filter(e => section(e) === 'schedules');
  const media = ents.filter(e => section(e) === 'camera');
  const unrouted = ents.filter(e => !section(e));
  return `
  <!--tab:overview-->
  ${
    !d.actions.length && !controls.length && !sensors.length
      ? `<div class="card">
    <p class="sub" style="margin:0">This device type (<code>${esc(d.type.toUpperCase())}</code>) isn\'t recognized, so no Home Assistant entities are defined for it. It still connects, appears here, and its traffic is logged — you can send raw commands below.</p></div>`
      : ''
  }

  ${actionsBlock(d)}

  <!--tab:overview-->${stateBlock(d, sensors, ents)}

  <!--tab:settings-->${controlsBlock(d, controls)}
  ${renderSection('schedules', d, schedules)}
  ${mediaBlock(d)}
  ${timezoneBlock(d)}
  ${soundsBlock(d)}
  ${deferredBlock(d)}
  ${bleBlock(d)}

  <!--tab:overview-->${
    media.length
      ? `<div class="card"><h3>Camera &amp; media${help(
          'Live view comes from this app’s own go2rtc, which reads the device and republishes it as RTSP. It only pulls from the device while somebody is watching. Recordings arrive whether or not any of this is set up.',
        )}</h3>
    <p class="sub">Recorded clips and snapshots are in the <a data-action="goto-tab" data-tab="timeline">Timeline</a> and in Home Assistant's media browser.</p>
    ${
      // The stream addresses live HERE and not on the Patchers tab: that card is
      // about applying and undoing a change to the firmware, and once it is
      // applied the address is just another fact about the device.
      d.streams && d.streams.rtsp
        ? `<div style="margin:6px 0 10px"><label class="mut">Live view — give this one to Home Assistant${help(
            'Add it as a Generic Camera. Do NOT use the device’s own address below for that: Home Assistant opens a stream with PyAV, and the device’s FLV segfaults libav and restarts the whole of HA. go2rtc stands between the two.',
          )}</label>
      <div style="display:flex;gap:6px;margin-top:4px;align-items:center"><code style="flex:1;overflow-x:auto">${esc(d.streams.rtsp)}</code><button class="mini" data-action="copy-url" data-url="${esc(d.streams.rtsp)}">Copy</button></div>
      <details class="adv" style="margin-top:6px"><summary>Straight from the device (VLC, ffmpeg — not Home Assistant)</summary>
        ${Object.entries(d.streams)
          .filter(([k]) => k !== 'rtsp')
          .map(
            ([k, url]) =>
              `<div style="display:flex;gap:6px;margin-top:4px;align-items:center"><span class="mut" style="min-width:56px">${esc(k)}</span><code style="flex:1;overflow-x:auto">${esc(url)}</code><button class="mini" data-action="copy-url" data-url="${esc(url)}">Copy</button></div>`,
          )
          .join('')}</details></div>`
        : `<p class="sub mut">No live stream. The device is only checked for one every few minutes, and it answers with a stream once <b>Local Camera Streaming</b> is applied on the <a data-action="goto-tab" data-tab="patchers">Patchers</a> tab${d.state && d.state.ip ? '' : ' — and it has not reported an IP yet either'}.</p>`
    }
    <table class="stbl"><tbody>${
      // The camera/image entities themselves are deliberately NOT listed with a
      // value: they carry no `value_path` (their bytes go to their own topic),
      // so every row read "—" and the table said nothing. What is worth showing
      // is where the media actually is.
      d.state && d.state.lastClipPath
        ? `<tr><td>Last clip</td><td colspan="2"><code>${esc(d.state.lastClipPath)}</code></td></tr>`
        : ''
    }<tr><td>Entities</td><td colspan="2" class="mut">${media.map(e => `<code>${esc(e.key)}</code>`).join(' ')}</td></tr></tbody></table></div>`
      : ''
  }

  ${identityBlock(d)}

  <!--tab:advanced-->${advancedTab(d, unrouted)}`;
}

//: Worked examples for the raw-command box. They were a `placeholder` before,
//: which vanishes the moment you type and cannot be got back — so the one
//: reference for the envelope shape disappeared exactly when it was needed.
//: Every one of these is a shape this add-on really sends (see ha/commands.py).
const RAW_EXAMPLES = [
  {
    label: 'Change a setting',
    body: {
      suffix: 'property/set',
      payload: {
        method: 'thing.service.property.set',
        id: '1',
        version: '1.0.0',
        params: { autoWork: 1 },
      },
    },
  },
  {
    label: 'Start an action',
    body: {
      suffix: 'start',
      payload: {
        method: 'thing.service.start',
        id: '1',
        version: '1.0.0',
        params: { start_action: 0 },
      },
    },
  },
  {
    label: 'Reset the N60 deodorant',
    body: {
      suffix: 'start',
      payload: {
        method: 'thing.service.start',
        id: '1',
        version: '1.0.0',
        params: { start_action: 10 },
      },
    },
  },
];

onAction('load-raw-example', el => {
  const box = el.closest('.block');
  const ta = box && box.querySelector('.cmd-raw');
  if (!ta) return;
  try {
    ta.value = JSON.stringify(JSON.parse(el.dataset.body), null, 2);
  } catch (_) {
    return;
  }
  ta.focus();
});

// Settings the AI card owns. They are ordinary entities — the card just gives
// them a home next to the recognition toggle they belong with, the way
// capability switches get their own card.
//
// The three detections are what the NPU is asked to look for, not settings of
// the machine around it: each one decides whether a class of event is raised at
// all. `pet_detection` gates `pet_detect` and the `pet_time` stamp,
// `drink_detection` gates `drink_start` and `drink_time`, and
// `vomit_detection` fills the `vomit_info` array a `pet_discern` result
// carries. Sitting in Controls they read like Auto Flush and Heater, which are
// plumbing.
//
// `relocate` GUARDS ON supports_ai, and must. `pet_detection` also belongs to
// the feeders (D4H/D4SH), which have a camera but no on-device AI and so get no
// AI card — moving it unconditionally took the switch out of Controls and gave
// it nowhere to go, removing it from the panel entirely.
const AI_ENTITY_KEYS = [
  'yowling_detection',
  'ph_detection',
  'pet_detection',
  'drink_detection',
  'vomit_detection',
];

let _refreshT = null,
  _detailT = null;
//: Device ids with a refresh pending. One shared timer coalesces a burst of
//: WebSocket messages into a single round of fetches, and only expanded panels
//: on the visible tab actually cost anything.
const DIRTY = new Set();
function scheduleRefresh() {
  clearTimeout(_refreshT);
  _refreshT = setTimeout(loadDevices, 300);
}
function scheduleDetail(id) {
  if (id == null) DEVICES.forEach(d => DIRTY.add(d.id));
  else DIRTY.add(id);
  clearTimeout(_detailT);
  _detailT = setTimeout(flushDetail, 350);
}
async function flushDetail() {
  const tab = document.getElementById('tab-devices');
  if (!tab || tab.classList.contains('hidden')) {
    DIRTY.clear(); // nobody is looking; loadDevices() repaints on the way back
    return;
  }
  const ids = [...DIRTY];
  DIRTY.clear();
  await Promise.all(ids.map(refreshDevice));
}
async function refreshDevice(id) {
  const panel = devPanel(id);
  if (!panel || !panel.open) return; // a collapsed panel costs nothing
  const d = await fetchDeviceDetail(id);
  if (d.error) return;
  DEV_DETAIL.set(id, d);
  paintPanelBody(id);
}

export {
  showDeviceTab,
  DEV_DETAIL,
  devPanel,
  ENTITY_SECTION,
  AI_ENTITY_KEYS,
  loadDevices,
  fetchDeviceDetail,
  facesOnDevice,
  scheduleRefresh,
  scheduleDetail,
  block,
};

onAction('reload-devices', () => loadDevices());
