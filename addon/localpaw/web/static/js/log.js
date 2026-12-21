import { BASE, api, esc, toast, fmtTs, fmtBytes, copyText, deviceLabeler } from './core.js';
import { outlineIcon } from './icons.js';
import { onAction, onChange, onInput, onToggle } from './delegate.js';

async function loadServiceDiagnostics() {
  const view = document.getElementById('serviceDiagnostics');
  view.textContent = 'Loading…';
  const response = await api('diagnostics');
  if (response.error) {
    view.textContent = response.error;
    return;
  }
  view.textContent = response.records.length
    ? response.records
        .map(
          r =>
            `${new Date(r.ts * 1000).toLocaleString()} ${r.level} ${r.logger}:${r.line} ${r.template || r.function}${r.exception_type ? ' (' + r.exception_type + ')' : ''}`,
        )
        .join('\n')
    : 'No persistent diagnostics recorded yet.';
}
onToggle('service-diagnostics-open', el => {
  if (el.open) loadServiceDiagnostics();
});
onAction('service-diagnostics-load', loadServiceDiagnostics);

// ---------------- Live log ----------------
const LOG = { rows: [] };
function logDetailText(dt) {
  // Not every log entry is an HTTP exchange — a redaction detail has no method
  // or status, and rendering "undefined undefined → undefined" for it is worse
  // than showing the object.
  if (dt && dt.topic) return mqttDetailText(dt);
  if (!dt || !dt.method) return JSON.stringify(dt, null, 2);
  const L = [];
  L.push(dt.method + ' ' + dt.path + ' → ' + dt.status);
  if (dt.headers && Object.keys(dt.headers).length) {
    L.push('');
    L.push('── Request headers ──');
    for (const k in dt.headers) L.push(k + ': ' + dt.headers[k]);
  }
  if (dt.query && Object.keys(dt.query).length) {
    L.push('');
    L.push('── Query ──');
    for (const k in dt.query) L.push(k + ' = ' + dt.query[k]);
  }
  if (dt.req_body) {
    L.push('');
    L.push('── Request body ──');
    L.push(pretty(dt.req_body));
  }
  if (dt.proxy) {
    const p = dt.proxy;
    L.push('');
    L.push('── Proxied to the real cloud ──');
    L.push(p.upstream);
    L.push(
      'status ' +
        p.status +
        (p.error ? '  ·  error ' + p.error.code + ' ' + (p.error.msg || '') : ''),
    );
    L.push(
      'served to the device: ' +
        (p.served === 'upstream' ? 'the cloud’s reply' : 'OUR reply (upstream unusable)'),
    );
    if (p.redactions && p.redactions.length) L.push('redacted: ' + p.redactions.join(', '));
    if (p.upstream_body) {
      L.push('');
      L.push('── What the cloud sent ──');
      L.push(pretty(p.upstream_body));
    }
  }
  if (dt.resp_body) {
    L.push('');
    L.push('── Sent to the device ──');
    L.push(pretty(dt.resp_body));
  }
  return L.join('\n');
}
// An MQTT frame: who it was between, which way it went, and what was in it.
// The summary line only has room for the tail of the topic, so the full one is
// repeated here.
function mqttDetailText(dt) {
  const L = [dt.direction || ''];
  if (dt.client) L.push('client: ' + dt.client);
  if (dt.origin) L.push('origin: ' + dt.origin);
  L.push(dt.topic);
  if (dt.payload) {
    L.push('');
    L.push('── Payload ──');
    L.push(pretty(dt.payload));
  }
  return L.join('\n');
}
function pretty(s) {
  try {
    return JSON.stringify(JSON.parse(s), null, 2);
  } catch (e) {
    return s;
  }
}
// A heartbeat is not its own event kind — it is an `http` row whose summary
// names the endpoint. Both the row renderer and the download filter have to
// agree on that, so the test lives here and they share it.
const isHeartbeat = e => e.kind === 'http' && /heartbeat/.test(e.summary || '');

// Which device the Activity dropdown narrowed the live log to ('' = all). Rows without a device (a
// proxy note, a service line) are hidden while one device is chosen, like the other filters.
let LOG_DEV = '';
const logRowShown = e => !LOG_DEV || String(e.device_id) === LOG_DEV;
function applyLogDevice() {
  const v = document.getElementById('logView');
  if (!v) return;
  v.querySelectorAll('.l').forEach(n => {
    n.hidden = !!LOG_DEV && n.dataset.dev !== LOG_DEV;
  });
}
function setLogDevice(id) {
  LOG_DEV = id ? String(id) : '';
  const pick = document.getElementById('logDevice');
  if (pick && pick.value !== LOG_DEV) pick.value = LOG_DEV;
  applyLogDevice();
}
// Names for the device column and the picker inside Live traffic. The Activity page learns the
// device list when the Timeline loads, so a row that arrived before it shows `#id` until then.
const LOG_NAMES = {};
let LOG_DEVS = [];
function setLogDevices(ds) {
  LOG_DEVS = ds;
  for (const d of ds) LOG_NAMES[String(d.id)] = d.name;
  const pick = document.getElementById('logDevice');
  if (pick) {
    const label = deviceLabeler(ds);
    const opts =
      '<option value="">All devices</option>' +
      ds.map(d => `<option value="${esc(d.id)}">${esc(label(d))}</option>`).join('');
    if (pick.dataset.shape !== opts) {
      pick.innerHTML = opts;
      pick.dataset.shape = opts;
    }
    pick.value = LOG_DEV;
  }
  fillDevLogDevices();
  document.querySelectorAll('#logView .l .d').forEach(n => {
    const name = LOG_NAMES[n.closest('.l').dataset.dev];
    if (name) n.textContent = name;
  });
}
// 24-hour, like the concept's console, and the same width on every row.
const logTime = ts => (ts ? new Date(ts * 1000).toLocaleTimeString([], { hourCycle: 'h23' }) : '—');
const logName = id => (id == null ? '' : LOG_NAMES[String(id)] || '#' + id);

function makeLogNode(e) {
  const hb = isHeartbeat(e);
  const dt = e.detail ? logDetailText(e.detail) : '';
  return (
    `<div class="l ${dt ? 'exp' : ''}${OPEN_ROWS.has(e._n) ? ' open' : ''}" data-n="${e._n}" data-hb="${hb ? 1 : 0}" data-dev="${e.device_id != null ? esc(e.device_id) : ''}"${logRowShown(e) ? '' : ' hidden'}${dt ? ' data-action="toggle-log"' : ''}>` +
    `<div class="lh"><span class="t">${logTime(e.ts)}</span>${e.device_id != null ? `<span class="d">${esc(logName(e.device_id))}</span>` : ''}` +
    `<span class="x k-${esc(e.kind)}">${esc(e.kind)}</span><span class="lsum">${esc(e.summary)}</span>` +
    // Inside the row, which also carries data-action="toggle-log". `delegate`
    // resolves the innermost [data-action], so this swallows the click instead
    // of expanding the row on the way past — no stopPropagation needed.
    `${dt ? '<button class="mini logcopy" data-action="copy-log" title="Copy this entry">Copy</button>' : ''}` +
    `${dt ? `<span class="chev">${outlineIcon('chevron-right')}</span>` : ''}</div>` +
    `${dt ? `<pre class="ld">${esc(dt)}</pre>` : ''}</div>`
  );
}
// Which rows are expanded, by arrival number, so a redraw (Resume) does not fold them.
const OPEN_ROWS = new Set();
onAction('toggle-log', el => {
  el.classList.toggle('open');
  if (el.classList.contains('open')) OPEN_ROWS.add(Number(el.dataset.n));
  else OPEN_ROWS.delete(Number(el.dataset.n));
});
// The whole entry, header included: a pasted detail with no timestamp or
// endpoint on it is hard to place once it is out of the list.
onAction('copy-log', el => {
  const row = el.closest('.l');
  const head = row && row.querySelector('.lh');
  const body = row && row.querySelector('pre.ld');
  const headText = head
    ? Array.from(head.children)
        .filter(c => c !== el && !c.classList.contains('chev'))
        .map(c => c.textContent.trim())
        .filter(Boolean)
        .join(' ')
    : '';
  copyText([headText, body ? body.textContent : ''].filter(Boolean).join('\n'));
});
//: How many rows this browser keeps. The cap is the reason the count is worth
//: showing at all: "Device logs" reports its line count off the server's whole
//: file, while this list silently drops its oldest row past the limit — so the
//: one that needed saying was the one that never said it.
const LOG_CAP = 600;

function showLogCount() {
  const el = document.getElementById('logCount');
  if (!el) return;
  el.textContent = !LOG.rows.length
    ? ''
    : LOG.rows.length >= LOG_CAP
      ? `last ${LOG_CAP} messages`
      : `${LOG.rows.length} messages`;
}

// Paused: rows are still kept, so nothing is lost, but the view stops moving until Resume.
let LOG_PAUSED = false;
function redrawLog() {
  const v = document.getElementById('logView');
  if (!v) return;
  v.innerHTML = LOG.rows.map(makeLogNode).join('');
  if (document.getElementById('autoscroll').checked) v.scrollTop = v.scrollHeight;
  showLogCount();
}
onAction('pause-log', el => {
  LOG_PAUSED = !LOG_PAUSED;
  el.querySelector('#logPauseTxt').textContent = LOG_PAUSED ? 'Resume' : 'Pause';
  el.firstElementChild.innerHTML = outlineIcon(LOG_PAUSED ? 'play' : 'pause');
  el.setAttribute('aria-pressed', String(LOG_PAUSED));
  if (!LOG_PAUSED) redrawLog();
});

let LOG_SEQ = 0;
function pushLog(e) {
  if (e.kind === 'ping') return;
  e._n = ++LOG_SEQ;
  LOG.rows.push(e);
  if (LOG.rows.length > LOG_CAP) OPEN_ROWS.delete(LOG.rows.shift()._n);
  const v = document.getElementById('logView');
  if (!v) return;
  if (LOG_PAUSED) return showLogCount();
  const nearBottom = v.scrollHeight - v.scrollTop - v.clientHeight < 60;
  v.insertAdjacentHTML('beforeend', makeLogNode(e));
  while (v.children.length > LOG_CAP) v.removeChild(v.firstChild);
  if (document.getElementById('autoscroll').checked && nearBottom) v.scrollTop = v.scrollHeight;
  showLogCount();
}
function clearLog() {
  LOG.rows = [];
  OPEN_ROWS.clear();
  document.getElementById('logView').innerHTML = '';
  showLogCount();
}
onAction('clear-log', () => clearLog());

// Save what is on screen, in the same shape the expanded rows show — the point
// of the download is attaching it to a bug report, and a second format nobody
// has read would defeat that. Honours "hide heartbeats" so the file matches
// what the user was actually looking at when they hit download; that used to
// test `e.kind === 'heartbeat'`, which no event ever is, so the checkbox was
// silently ignored.
function downloadLog() {
  const hideHb = document.getElementById('hideHb').checked;
  const rows = LOG.rows.filter(e => !(hideHb && isHeartbeat(e)) && logRowShown(e));
  if (!rows.length) return toast('Nothing to download yet');
  const text = rows
    .map(e => {
      const head = `[${logTime(e.ts)}] ${e.kind}${e.device_id != null ? ' #' + e.device_id : ''} — ${e.summary || ''}`;
      const body = e.detail ? logDetailText(e.detail) : '';
      return body ? head + '\n' + body : head;
    })
    .join('\n\n' + '─'.repeat(70) + '\n\n');
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `localpaw-traffic-${stamp}.log`;
  a.click();
  // Revoking immediately can cancel the download in some browsers; one tick is
  // enough for the navigation to have been started.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`Saved ${rows.length} rows`);
}
onAction('download-log', () => downloadLog());
document
  .getElementById('hideHb')
  .addEventListener('change', e => document.body.classList.toggle('hidehb', e.target.checked));
document.body.classList.toggle('hidehb', document.getElementById('hideHb').checked);

// ---------------- Device logs (uploaded by the device itself) ----------------
// Filtering is server-side: a devRun.log runs to a few thousand lines, and
// shipping the whole file on every keystroke costs more than shipping the
// matches. The input is debounced so a fast typist queues one request, not ten.
const DEVLOG = { files: [], dev: '', sel: '', q: '', reason: '', enabled: false };
let _devlogT = null;

const DEVLOG_REASONS = {
  no_log_root: 'no log directory is configured',
  no_bucket_endpoint: 'this app has no bucket address, so there is nowhere to send the device',
  authority_not_splittable:
    'the bucket address cannot be split into a host the device can build — it needs a dotted name or IP',
};

// The concept's Device logs has a Device picker. A device can have uploaded several files, so a second
// "Log file" picker appears only then; the newest is shown until one is chosen.
const filesOf = dev => DEVLOG.files.filter(f => String(f.device) === String(dev));

function fillDevLogDevices() {
  const pick = document.getElementById('devLogDevice');
  if (!pick) return;
  const label = deviceLabeler(LOG_DEVS);
  const known = new Set(LOG_DEVS.map(d => String(d.id)));
  // A device that uploaded a file but is no longer registered is still readable.
  const extra = [...new Set(DEVLOG.files.map(f => String(f.device ?? '')))].filter(
    id => id && !known.has(id),
  );
  const options = [
    ...LOG_DEVS.map(d => [String(d.id), label(d)]),
    ...extra.map(id => [id, '#' + id]),
  ];
  if (!options.some(([id]) => id === DEVLOG.dev)) {
    // Default to a device that has something to read.
    const withFiles = options.find(([id]) => filesOf(id).length);
    DEVLOG.dev = (withFiles || options[0] || [''])[0];
  }
  pick.innerHTML = options.length
    ? options
        .map(
          ([id, l]) =>
            `<option value="${esc(id)}"${id === DEVLOG.dev ? ' selected' : ''}>${esc(l)}</option>`,
        )
        .join('')
    : '<option value="">No devices</option>';
  showDeviceLog();
}

function showDeviceLog() {
  const pick = document.getElementById('devLogPick');
  const field = document.getElementById('devLogFileField');
  if (!pick) return;
  const files = filesOf(DEVLOG.dev).sort((a, b) => b.mtime - a.mtime);
  field.hidden = files.length < 2;
  if (!files.length) {
    DEVLOG.sel = '';
    pick.innerHTML = '';
    const why = DEVLOG.reason
      ? `Cannot collect: ${DEVLOG_REASONS[DEVLOG.reason] || esc(DEVLOG.reason)}.`
      : DEVLOG.enabled
        ? 'Collection is on. The device uploads on its own schedule — a reboot is the usual trigger.'
        : 'No device has debug log collection turned on.';
    document.getElementById('devLogView').innerHTML =
      `<p class="mut" style="padding:14px">No log from this device yet. ${esc(why)}</p>`;
    document.getElementById('devLogDl').style.display = 'none';
    document.getElementById('devLogCount').textContent = '';
    return;
  }
  if (!files.some(f => f.rel === DEVLOG.sel)) DEVLOG.sel = files[0].rel;
  pick.innerHTML = files
    .map(
      f =>
        `<option value="${esc(f.rel)}" ${f.rel === DEVLOG.sel ? 'selected' : ''}>${esc(fmtTs(f.mtime))} · ${esc(fmtBytes(f.size))}</option>`,
    )
    .join('');
  readDeviceLog();
}

async function loadDeviceLogs() {
  const r = await api('devicelogs');
  DEVLOG.files = r.files || [];
  DEVLOG.reason = r.reason || '';
  DEVLOG.enabled = (r.enabled_devices || []).length > 0;
  fillDevLogDevices();
}

function devlogUrl(rel, extra) {
  return 'devicelogs/' + rel.split('/').map(encodeURIComponent).join('/') + (extra || '');
}

async function readDeviceLog() {
  if (!DEVLOG.sel) return;
  const q = DEVLOG.q;
  const r = await api(devlogUrl(DEVLOG.sel, '?q=' + encodeURIComponent(q)));
  if (q !== DEVLOG.q) return; // a newer keystroke already won
  const view = document.getElementById('devLogView');
  const dl = document.getElementById('devLogDl');
  dl.style.display = '';
  dl.title = 'Export as received';
  dl.href = BASE + 'api/' + devlogUrl(DEVLOG.sel, '?download=1');
  document.getElementById('devLogCount').textContent = q
    ? `${r.matched} of ${r.total} lines`
    : `${r.total} lines`;
  if (!r.lines.length) {
    view.innerHTML = `<p class="mut" style="padding:14px">No line matches.</p>`;
    return;
  }
  view.innerHTML = r.lines
    .map(
      ([n, text]) =>
        `<div class="dl"><span class="ln">${n}</span><span>${hl(text, q)}</span></div>`,
    )
    .join('');
}

// Highlight without ever emitting unescaped input: the raw line is split around
// each match and EVERY fragment is escaped, so `<mark>` is the only markup that
// reaches the DOM. Single-term queries only — with several terms there is no
// one span to mark.
function hl(text, q) {
  const terms = q.split(/\s+/).filter(Boolean);
  if (terms.length !== 1) return esc(text);
  const needle = terms[0].toLowerCase();
  const low = text.toLowerCase();
  let out = '',
    i = 0,
    j;
  while ((j = low.indexOf(needle, i)) !== -1) {
    out += esc(text.slice(i, j)) + '<mark>' + esc(text.slice(j, j + needle.length)) + '</mark>';
    i = j + needle.length;
  }
  return out + esc(text.slice(i));
}

onChange('devlog-device', el => {
  DEVLOG.dev = el.value;
  DEVLOG.sel = '';
  showDeviceLog();
});
onChange('devlog-pick', el => {
  DEVLOG.sel = el.value;
  readDeviceLog();
});
onInput('devlog-grep', el => {
  DEVLOG.q = el.value;
  clearTimeout(_devlogT);
  _devlogT = setTimeout(readDeviceLog, 200);
});

export { DEVLOG_REASONS, pushLog, loadDeviceLogs, setLogDevice, setLogDevices };
