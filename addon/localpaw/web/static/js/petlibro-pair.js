// Pairing a collar to a One RFID feeder without the Petlibro app (LPW-223, early beta).
//
// Pick a pet (or none), press Pair a collar, hold the collar flat against the front of the feeder. The server does the
// pairing and keeps its state, so this only starts it, shows it and cancels it; leaving the drawer and coming back shows
// the same pairing. Pairing a new collar makes the feeder stop opening for a collar paired before, so the owner is asked first.
import { api, esc, toast } from './core.js';
import { onAction, onChange } from './delegate.js';

const POLL_MS = 1500;
// serial -> { pets, pet, status, error, polling }.
const STATE = new Map();
const CARDS = new Map();

const canPair = c => c.kind === 'petlibro' && c.type === 'plaf301';
const stateOf = c => STATE.get(String(c.id));
const running = st =>
  !!st && st.status && (st.status.state === 'waiting' || st.status.state === 'pairing');

function slotOf(serial) {
  return document.querySelector('.plpanel[data-id="' + CSS.escape(String(serial)) + '"] .pl-pair');
}
function repaint(c) {
  const slot = slotOf(c.id);
  if (slot) slot.innerHTML = pairHtml(c);
}

function outcome(s) {
  if (!s || s.state === 'none' || s.state === 'waiting' || s.state === 'pairing') return '';
  if (s.state === 'done') {
    const last = s.tag ? ' ending ' + esc(String(s.tag).slice(-4)) : '';
    const link = s.pet_linked
      ? 'It is linked to the pet, so its drinks and meals are named.'
      : s.pet_note === 'tag_taken'
        ? 'Another pet took this tag meanwhile, so it was not linked.'
        : s.pet_note === 'pet_removed'
          ? 'That pet was removed, so it was not linked.'
          : s.pet_note === 'save_failed'
            ? 'The pet could not be updated, so it was not linked.'
            : 'It was not linked to a pet.';
    return `<p class="sub" data-k="ok"><b>Paired${last}.</b> ${esc(link)}</p>`;
  }
  return `<p class="sub"><b>${s.state === 'cancelled' ? 'Cancelled' : 'Not paired'}.</b> ${esc(s.message || '')}</p>`;
}

function pairHtml(c) {
  CARDS.set(String(c.id), c);
  const st = stateOf(c) || { pets: [], pet: '', status: null };
  const id = esc(c.id);
  const busy = running(st);
  const s = st.status || {};
  const options = [
    `<option value="">Don’t link to a pet</option>`,
    ...st.pets.map(
      p =>
        `<option value="${esc(p.id)}"${String(p.id) === String(st.pet) ? ' selected' : ''}>${esc(p.name)}</option>`,
    ),
  ].join('');
  const doing =
    s.state === 'waiting'
      ? `<p class="sub" role="status"><b>Waiting for a collar.</b> Hold it flat against the front of the feeder. It waits up to a minute.</p>`
      : s.state === 'pairing'
        ? `<p class="sub" role="status"><b>Pairing the collar…</b></p>`
        : '';
  return `<p class="sub">Early beta. Pairing here replaces the collar paired before: <b>a collar paired in the Petlibro app stops opening the lid</b> once this pairs another.</p>
    <div class="setrow"><div class="od-fill"><label class="t" for="pl-pair-pet-${id}">Pet</label>
      <div class="h">The pet gets the collar’s tag as a Petlibro link. Pick none to pair without linking.</div></div>
      <div class="ctl"><select id="pl-pair-pet-${id}" data-change="pl-pair-pet" data-serial="${id}"${busy ? ' disabled' : ''}>${options}</select></div></div>
    ${doing}${st.error ? `<p class="sub">${esc(st.error)}</p>` : outcome(s)}
    <div class="actrow">
      <button type="button" class="act primary" data-action="pl-pair-start" data-serial="${id}"${busy || !c.online ? ' disabled' : ''} title="${c.online ? '' : 'The feeder is not connected'}">Pair a collar</button>
      ${s.state === 'waiting' ? `<button type="button" class="act ghost" data-action="pl-pair-cancel" data-serial="${id}" data-attempt="${esc(s.attempt || '')}">Cancel</button>` : ''}</div>`;
}

async function loadPair(c) {
  if (!canPair(c)) return;
  const key = String(c.id);
  const old = STATE.get(key) || { pets: [], pet: '', status: null, error: '', polling: false };
  STATE.set(key, old);
  if (!old.pets.length) {
    const r = await api('pets').catch(() => ({}));
    old.pets = (r.pets || []).map(p => ({ id: p.id, name: p.name }));
  }
  const s = await api('petlibro/pair?serial=' + encodeURIComponent(key)).catch(() => null);
  if (s && !s.error) old.status = s;
  repaint(c);
  if (running(old)) poll(key);
}

// Ask until the pairing is over. One loop per feeder; a repaint of the drawer does not start a second.
async function poll(key) {
  const st = STATE.get(key);
  const c = CARDS.get(key);
  if (!st || !c || st.polling) return;
  st.polling = true;
  try {
    while (running(st)) {
      await new Promise(r => setTimeout(r, POLL_MS));
      const s = await api('petlibro/pair?serial=' + encodeURIComponent(key)).catch(() => null);
      if (s && !s.error) st.status = s;
      repaint(c);
    }
  } finally {
    st.polling = false;
  }
}

onChange('pl-pair-pet', el => {
  const st = STATE.get(el.dataset.serial);
  if (st) st.pet = el.value;
});
onAction('pl-pair-start', async el => {
  const key = el.dataset.serial;
  const st = STATE.get(key);
  const c = CARDS.get(key);
  if (!st || !c) return;
  if (
    !confirm(
      'Pair a new collar to this feeder? A collar paired before (for example in the Petlibro app) will stop opening the lid. Early beta.',
    )
  )
    return;
  st.error = '';
  const r = await api('petlibro/pair', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial: key, pet_id: st.pet ? Number(st.pet) : null }),
  });
  if (!r || r.error) {
    st.error = (r && r.error) || 'No answer from LocalPaw.';
    toast('Error: ' + st.error);
  } else st.status = r;
  repaint(c);
  if (running(st)) poll(key);
});
onAction('pl-pair-cancel', async el => {
  const key = el.dataset.serial;
  const st = STATE.get(key);
  const c = CARDS.get(key);
  const r = await api('petlibro/pair/cancel', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serial: key, attempt: el.dataset.attempt }),
  });
  if (r && r.error) toast('Error: ' + r.error);
  if (st && c) {
    const s = await api('petlibro/pair?serial=' + encodeURIComponent(key)).catch(() => null);
    if (s && !s.error) st.status = s;
    repaint(c);
  }
});

export { canPair, pairHtml, loadPair };
