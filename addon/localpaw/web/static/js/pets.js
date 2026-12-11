import { icon } from './icons.js';
import { BASE, api, esc, toast } from './core.js';
import { onAction, onChange, onInput } from './delegate.js';
import { help } from './help.js';
import { controlRow } from './entities.js';
import { AI_ENTITY_KEYS, facesOnDevice, fetchDeviceDetail } from './devices.js';

onChange('set-ai', el => setAiEnabled(Number(el.dataset.id), el.checked));
async function setAiEnabled(id, on) {
  const r = await api('devices/' + id + '/ai', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ai_enabled: on }),
  });
  toast(r.ok ? 'Saved' : 'Error: ' + (r.error || 'failed'));
  // This toggle decides whether the pets section exists at all, so the view has
  // to be rebuilt — otherwise it saves and nothing visibly happens, which reads
  // as the switch not working.
  loadPets();
}

// ---------------- AI / Pets ----------------
// The device holds at most this many mugshots per pet. Mirrors
// events/store.py::MAX_FACES_PER_PET, and a test asserts the two agree.
const MAX_FACES = 6;

// ---------------- Pets ----------------
// A pet is a profile first: a name, a photo, what kind of animal, when it was born, what the owner wants to
// remember. Recognition on a camera device is one more thing a pet can have, and the identities a pet has in
// PetKit and in other services are links on it. The page works with no camera device at all.

const SPECIES_LABEL = { cat: 'Cat', dog: 'Dog', other: 'Other' };
const SPECIES_ICON = { cat: 'cat', dog: 'dog', other: 'paw' };
//: The services the "other services" row offers by name; anything else is typed.
const OTHER_MAKERS = [
  ['petlibro', 'Petlibro'],
  ['tuya', 'Tuya'],
];

//: Which pet's drawer is open: null (closed), 'new', or a pet id.
let SELECTED = null;
//: Unsaved edits to that pet's profile. A reload (a photo upload, a link) re-renders the drawer, and
//: must not eat what is half typed.
let DRAFT = {};
let CACHE = { pets: [], ds: [], aiDevices: [], recognisingIds: [], unbound: [] };

// "3 y 7 m" from an ISO birthday; '' when there is none or it is not a date.
function ageText(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
  if (!m) return '';
  const now = new Date();
  let months = (now.getFullYear() - +m[1]) * 12 + (now.getMonth() + 1 - +m[2]);
  if (now.getDate() < +m[3]) months -= 1;
  if (months < 0) return '';
  if (months < 1) return 'under a month';
  const y = Math.floor(months / 12);
  const mo = months % 12;
  return y ? `${y} y${mo ? ` ${mo} m` : ''}` : `${mo} m`;
}

function avatarHtml(p, big) {
  const glyph = SPECIES_ICON[p.species] || 'paw';
  return `<span class="pavatar${big ? ' big' : ''}">${
    p.avatar_url ? `<img src="${BASE}${esc(p.avatar_url)}" alt="">` : `${icon(glyph)}`
  }</span>`;
}

function linkBadges(p) {
  const petkit = (p.petkit_ids || []).length;
  const others = p.links || [];
  const chips = [];
  if (petkit) chips.push(`<span class="badge">PetKit${petkit > 1 ? ' ×' + petkit : ''}</span>`);
  for (const l of others)
    chips.push(`<span class="badge">${esc(l.label || l.manufacturer)}</span>`);
  if ((p.faces || []).length)
    chips.push(
      `<span class="badge">${p.faces.length} mugshot${p.faces.length === 1 ? '' : 's'}</span>`,
    );
  return chips.join(' ');
}

function petTile(p) {
  const sub = [SPECIES_LABEL[p.species], p.breed, ageText(p.birthday)].filter(Boolean).join(' · ');
  return `<button class="dcard ptile" data-action="pet-open" data-id="${esc(p.id)}" aria-label="Open ${esc(p.name)}">
    <div class="dart pt-art">${avatarHtml(p, true)}</div>
    <div class="dbody"><div><div class="dname">${esc(p.name)}</div>
      <div class="mut dmodel">${esc(sub || 'No details yet')}</div></div>
      ${p.weight ? `<div class="dfacts"><div class="fact"><small>Weight</small><b>${esc(p.weight)} kg</b></div></div>` : ''}
      <div class="pt-chips">${linkBadges(p)}</div></div></button>`;
}

async function loadPets() {
  const v = document.getElementById('petsView');
  const [ds, pd, ub, info] = await Promise.all([
    api('devices'),
    api('pets'),
    api('pets/unbound').catch(() => ({})),
    api('info').catch(() => ({})),
  ]);
  const pets = pd.pets || [];
  const unbound = ub.unbound || [];
  const aiDevices = ds.filter(d => d.supports_ai);
  // Full detail per AI device: the summary in /api/devices carries no entities
  // and no ai_enabled. A household has one or two of these, so fetching them
  // together costs nothing.
  const aiDetails = (await Promise.all(aiDevices.map(d => fetchDeviceDetail(d.id)))).filter(
    d => d && !d.error,
  );
  const ourFaceIds = pets.flatMap(p => (p.faces || []).map(f => f.id));

  // Mugshots feed a matcher, so with every matcher off they are configuration for nothing. `ai_enabled`
  // defaults to on when unset, which is what a device that has never been touched reports. Per device,
  // always: one box can be recognising while another is not.
  const recognisingIds = aiDetails
    .filter(d => !d.aiInfo || d.aiInfo.ai_enabled !== false)
    .map(d => d.id);
  const recognising = recognisingIds.length > 0;
  CACHE = { pets, ds, aiDevices, recognisingIds, unbound };

  v.innerHTML = `
    <div class="pets-head">
      <div><h2 class="pagetitle">Pets</h2>
        <p class="mut pagesub">${
          pets.length
            ? `${pets.length} pet${pets.length === 1 ? '' : 's'} · profiles live on your network`
            : 'Profiles live on your network, created here and not copied from any cloud.'
        }</p></div>
      <span class="grow"></span>
      <button class="act primary" data-action="pet-new">${icon('plus', { cls: 'inl' })}Add a pet</button>
    </div>
    <div class="dgrid">
      ${pets.map(petTile).join('')}
      <button class="dcard dadd" data-action="pet-new"><span class="plus">${icon('plus')}</span><b>Add a pet</b>
        <span class="mut">Name, photo, details, and links to PetKit or other services</span></button>
    </div>
    ${
      aiDevices.length
        ? `<details class="card recog" open><summary>Recognition on camera devices</summary>
      ${aiDetails.map(d => deviceAiCard(d, ourFaceIds)).join('')}
      ${recognising ? '' : recognitionOffCard()}
      ${importPetsCard(aiDevices)}
      ${recognising && unbound.length ? unboundCard(unbound, pets) : ''}</details>`
        : `<div class="mut recog-note">${noAiNote(info.ai_device_names || [])}</div>`
    }`;
  paintDrawer();
}

// Without a camera device nothing is wrong: recognition is just not available. One quiet line, not a card.
function noAiNote(names) {
  return `Recognition (matching a pet's face on a camera) needs a device that does it${
    names.length ? `: ${names.map(esc).join(', ')}` : ''
  }. Everything else on this page works without one.`;
}

// ---- the drawer ----------------------------------------------------------------------------------
const draftOr = (p, k) => (DRAFT[k] !== undefined ? DRAFT[k] : (p[k] ?? ''));
const opt = (value, label, cur) =>
  `<option value="${esc(value)}"${String(cur) === String(value) ? ' selected' : ''}>${esc(label)}</option>`;

function drawerHtml(p, isNew) {
  const f = k => esc(draftOr(p, k));
  const neutered = draftOr(p, 'neutered');
  const age = ageText(draftOr(p, 'birthday'));
  const profile = `<div class="card">
    <h3>Profile</h3>
    <div class="pf-grid">
      <label>Name<input data-input="pet-field" data-field="name" value="${f('name')}" autocomplete="off"></label>
      <label>Kind<select data-input="pet-field" data-field="species">${opt('', 'Not set', draftOr(p, 'species'))}${Object.entries(
        SPECIES_LABEL,
      )
        .map(([k, l]) => opt(k, l, draftOr(p, 'species')))
        .join('')}</select></label>
      <label>Breed<input data-input="pet-field" data-field="breed" value="${f('breed')}" autocomplete="off"></label>
      <label>Sex<select data-input="pet-field" data-field="sex">${opt('', 'Not set', draftOr(p, 'sex'))}${opt('female', 'Female', draftOr(p, 'sex'))}${opt('male', 'Male', draftOr(p, 'sex'))}${opt('unknown', 'Unknown', draftOr(p, 'sex'))}</select></label>
      <label><span>Birthday${age ? ` <span class="mut">(${esc(age)})</span>` : ''}</span><input type="date" data-input="pet-field" data-field="birthday" value="${f('birthday')}"></label>
      <label>Spayed / neutered<select data-input="pet-field" data-field="neutered">${opt('', 'Not set', neutered === null ? '' : neutered)}${opt('1', 'Yes', neutered)}${opt('0', 'No', neutered)}</select></label>
      <label>Weight (kg)<input data-input="pet-field" data-field="weight" inputmode="decimal" value="${f('weight')}" placeholder="for example 4.2"></label>
    </div>
    <label class="pf-notes">Notes<textarea rows="3" data-input="pet-field" data-field="notes" placeholder="Vet details, food, anything worth remembering">${f('notes')}</textarea></label>
    <div class="form-actions"><button class="act primary" data-action="pet-save">${isNew ? 'Add pet' : 'Save'}</button>
      ${isNew ? '' : '<button class="act danger" data-action="pet-delete">Delete pet</button>'}</div>
  </div>`;

  const photo = `<div class="card pet-photo">
    ${avatarHtml(p, true)}
    <div>${
      isNew
        ? '<p class="mut" style="margin:0">Add the pet first, then give it a photo.</p>'
        : `<button class="act" data-action="pet-photo-choose">Choose a photo</button>
           ${p.avatar_url ? '<button class="act ghost" data-action="pet-photo-remove">Remove</button>' : ''}
           <input type="file" id="petPhotoInput" accept="image/*" hidden data-change="pet-photo">
           <p class="mut" style="margin:6px 0 0;font-size:12px">Shown on this page and in the Timeline. It is never sent to a device.</p>`
    }</div></div>`;
  if (isNew) return photo + profile;
  return (
    photo +
    profile +
    petkitSection(p) +
    servicesSection(p) +
    (CACHE.aiDevices.length ? mugshotsSection(p) : '')
  );
}

// PetKit identifies a pet by a number. Linking the number a device reports names that pet's past events too.
function petkitSection(p) {
  const bound = p.petkit_ids || [];
  const free = CACHE.unbound;
  return `<div class="card"><h3>PetKit${help(
    'PetKit refers to a pet by a number. When a device reports a number this app has no pet for, it shows up here. Linking it names every past event that carries it, and the future ones.',
  )}</h3>
    ${
      bound.length
        ? `<div class="pt-links">${bound
            .map(
              id => `<span class="badge">PetKit pet #${esc(id)}
          <a class="danger-link" data-action="pet-unlink-petkit" data-ref="${esc(id)}" title="Unlink">unlink</a></span>`,
            )
            .join(' ')}</div>`
        : '<p class="mut" style="margin:0 0 8px">Not linked to a PetKit pet.</p>'
    }
    ${
      free.length
        ? `<div class="row unbound"><select data-role="petkit-ref">${free
            .map(
              u =>
                `<option value="${esc(u.pet_ref)}">#${esc(u.pet_ref)} · ${esc(u.count)} event${u.count === 1 ? '' : 's'}</option>`,
            )
            .join('')}</select>
          <button class="act" data-action="pet-link-petkit">Link to ${esc(p.name)}</button></div>`
        : '<p class="mut" style="margin:0;font-size:12px">No unrecognised PetKit pet right now. One appears here when a device reports a pet this app does not know.</p>'
    }</div>`;
}

// Identities in other manufacturers' systems. A recorded fact: nothing reads it until that service has an adapter.
function servicesSection(p) {
  const links = p.links || [];
  return `<div class="card"><h3>Other services${help(
    'A Petlibro pet profile, a Tuya device group, anything else that knows this animal by its own name or id. LocalPaw records the link now, so that when it supports that service the history lines up. Nothing uses these yet.',
  )}</h3>
    ${
      links.length
        ? `<div class="pt-links">${links
            .map(
              (
                l,
                i,
              ) => `<span class="badge">${esc(l.label || l.manufacturer)}: <code>${esc(l.ref)}</code>
          <a class="danger-link" data-action="pet-unlink-service" data-i="${i}" title="Remove">remove</a></span>`,
            )
            .join(' ')}</div>`
        : '<p class="mut" style="margin:0 0 8px">No links yet.</p>'
    }
    <div class="pf-grid pf-link">
      <label>Service<select id="plMaker" data-input="pet-link-maker">${OTHER_MAKERS.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}<option value="__other">Other…</option></select></label>
      <label id="plOtherWrap" class="hidden">Service name<input id="plOther" placeholder="for example whisker" autocomplete="off"></label>
      <label>Its id for this pet<input id="plRef" autocomplete="off"></label>
      <label>Label (optional)<input id="plLabel" autocomplete="off"></label>
    </div>
    <div class="form-actions"><button class="act" data-action="pet-link-add">Add link</button></div></div>`;
}

// The reference photos a camera device matches against, and which devices should use them.
function mugshotsSection(p) {
  let devIds = [];
  try {
    devIds = JSON.parse(p.device_ids_json || '[]');
  } catch (e) {
    /* a pet linked to nothing reads better than a broken section */
  }
  const faces = p.faces || [];
  const full = faces.length >= MAX_FACES;
  const off = id => !CACHE.recognisingIds.includes(id);
  return `<div class="card"><h3>Recognition photos${help(
    `Give a pet up to ${MAX_FACES} photos. The camera device downloads them and matches against them itself: more angles, better recognition.`,
  )}</h3>
    <div class="ctrls">${CACHE.aiDevices
      .map(
        d => `<label class="ctrl"><span>${esc(d.name)}${off(d.id) ? ' <span class="badge off">recognition off</span>' : ''}</span>
        <span class="sw"><input type="checkbox" ${devIds.includes(d.id) ? 'checked' : ''} data-change="pet-device" data-device="${esc(d.id)}"><span class="sl"></span></span></label>`,
      )
      .join('')}</div>
    <div class="tiles">
      ${faces
        .map(
          f => `<div class="tile">
        <img src="${BASE}${esc(f.url)}" alt="Mugshot ${esc(f.id)}">
        <button class="tile-x" title="Remove this photo"
                data-action="delete-face" data-id="${esc(p.id)}" data-face="${esc(f.id)}">${icon('close')}</button>
      </div>`,
        )
        .join('')}
      ${
        full
          ? ''
          : `<button class="tile tile-add" data-action="crop-open"
                     data-id="${esc(p.id)}" data-name="${esc(p.name)}">
               <span class="plus">${icon('plus')}</span><span>Add mugshot</span>
             </button>`
      }
    </div>
    <div class="pet-foot mut">${faces.length} of ${MAX_FACES} mugshots${full ? ' · full' : ''}</div></div>`;
}

function paintDrawer() {
  const dr = document.getElementById('petDrawer');
  if (!dr) return;
  const open = SELECTED !== null;
  dr.classList.toggle('open', open);
  dr.setAttribute('aria-hidden', open ? 'false' : 'true');
  document.getElementById('petScrim').classList.toggle('hidden', !open);
  if (!open) return;
  const isNew = SELECTED === 'new';
  const pet = isNew ? {} : CACHE.pets.find(p => p.id === SELECTED);
  if (!isNew && !pet) {
    // deleted from somewhere else
    SELECTED = null;
    DRAFT = {};
    return paintDrawer();
  }
  document.getElementById('petDrTitle').textContent = isNew ? 'New pet' : pet.name;
  document.getElementById('petDrSub').textContent = isNew
    ? 'Name, photo and details'
    : [SPECIES_LABEL[pet.species], pet.breed, ageText(pet.birthday)].filter(Boolean).join(' · ');
  const body = document.getElementById('petDrBody');
  // never redraw under the cursor
  const a = document.activeElement;
  if (a && body.contains(a) && a.matches('input:not([type=file]), textarea, select')) return;
  body.innerHTML = drawerHtml(pet, isNew);
}
function openPet(id) {
  SELECTED = id;
  DRAFT = {};
  paintDrawer();
}
function closePet() {
  SELECTED = null;
  DRAFT = {};
  paintDrawer();
}
onAction('pet-open', el => openPet(Number(el.dataset.id)));
onAction('pet-new', () => openPet('new'));
onAction('pet-close', closePet);
document.addEventListener('keydown', ev => {
  if (ev.key === 'Escape' && SELECTED !== null) closePet();
});
onInput('pet-field', el => {
  DRAFT[el.dataset.field] = el.value;
});

async function postPet(path, body) {
  return api(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

onAction('pet-save', async () => {
  const isNew = SELECTED === 'new';
  const body = { ...DRAFT };
  if ('neutered' in body && body.neutered !== '') body.neutered = body.neutered === '1';
  if (isNew && !String(body.name || '').trim()) return toast('A name is required');
  if (!isNew && !Object.keys(body).length) return toast('Nothing to save');
  const r = isNew ? await postPet('pets', body) : await postPet('pets/' + SELECTED, body);
  if (r.error) return toast('Error: ' + r.error);
  DRAFT = {};
  SELECTED = r.pet.id;
  toast(isNew ? 'Pet added' : 'Saved');
  loadPets();
});

onAction('pet-delete', async () => {
  const p = CACHE.pets.find(x => x.id === SELECTED);
  if (!p || !confirm(`Delete ${p.name}, and every photo it has?\n\nIts past events are kept.`))
    return;
  await api('pets/' + encodeURIComponent(p.id), { method: 'DELETE' });
  closePet();
  loadPets();
});

// ---- the profile photo: shrunk in the browser first, so a phone photo is not megabytes ------------------
async function shrink(file) {
  const bmp = await createImageBitmap(file);
  const scale = Math.min(1, 640 / Math.max(bmp.width, bmp.height));
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(bmp.width * scale));
  c.height = Math.max(1, Math.round(bmp.height * scale));
  c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
  return new Promise((res, rej) =>
    c.toBlob(b => (b ? res(b) : rej(new Error('could not encode'))), 'image/jpeg', 0.88),
  );
}
onAction('pet-photo-choose', () => {
  const i = document.getElementById('petPhotoInput');
  if (i) i.click();
});
onChange('pet-photo', async el => {
  const file = el.files && el.files[0];
  if (!file || typeof SELECTED !== 'number') return;
  let blob;
  try {
    blob = await shrink(file);
  } catch (e) {
    return toast('This browser cannot read that image. Try a JPEG or PNG.');
  }
  const r = await api('pets/' + SELECTED + '/avatar', { method: 'POST', body: blob });
  toast(r.pet ? 'Photo saved' : 'Error: ' + (r.error || 'failed'));
  loadPets();
});
onAction('pet-photo-remove', async () => {
  if (typeof SELECTED !== 'number') return;
  await api('pets/' + SELECTED + '/avatar', { method: 'DELETE' });
  loadPets();
});

// ---- links ------------------------------------------------------------------------------------------------
onAction('pet-link-petkit', el => {
  const sel = el.closest('.card').querySelector('[data-role=petkit-ref]');
  if (sel && typeof SELECTED === 'number') bindPetRef(sel.value, SELECTED);
});
onAction('pet-unlink-petkit', async el => {
  const p = CACHE.pets.find(x => x.id === SELECTED);
  if (!p || !confirm('Unlink this PetKit pet? Its past events stop being named after this pet.'))
    return;
  const keep = (p.petkit_ids || []).filter(id => String(id) !== el.dataset.ref);
  const r = await postPet('pets/' + p.id, { device_pet_ids: keep });
  toast(r.pet ? 'Unlinked' : 'Error: ' + (r.error || 'failed'));
  loadPets();
});
onInput('pet-link-maker', el => {
  document.getElementById('plOtherWrap').classList.toggle('hidden', el.value !== '__other');
});
onAction('pet-link-add', async () => {
  const p = CACHE.pets.find(x => x.id === SELECTED);
  if (!p) return;
  const sel = document.getElementById('plMaker').value;
  const manufacturer = sel === '__other' ? document.getElementById('plOther').value : sel;
  const ref = document.getElementById('plRef').value;
  const label = document.getElementById('plLabel').value;
  const r = await postPet('pets/' + p.id, {
    links: [...(p.links || []), { manufacturer, ref, label }],
  });
  toast(r.pet ? 'Link added' : 'Error: ' + (r.error || 'failed'));
  loadPets();
});
onAction('pet-unlink-service', async el => {
  const p = CACHE.pets.find(x => x.id === SELECTED);
  if (!p) return;
  const links = (p.links || []).filter((_, i) => String(i) !== el.dataset.i);
  const r = await postPet('pets/' + p.id, { links });
  toast(r.pet ? 'Link removed' : 'Error: ' + (r.error || 'failed'));
  loadPets();
});
onChange('pet-device', async el => {
  const p = CACHE.pets.find(x => x.id === SELECTED);
  if (!p) return;
  let ids = [];
  try {
    ids = JSON.parse(p.device_ids_json || '[]');
  } catch (e) {
    /* replaced rather than extended */
  }
  const id = Number(el.dataset.device);
  ids = el.checked ? [...new Set([...ids, id])] : ids.filter(x => x !== id);
  const r = await postPet('pets/' + p.id, { device_ids: ids });
  toast(r.pet ? 'Saved' : 'Error: ' + (r.error || 'failed'));
  loadPets();
});

// One button per recognising device. PetKit's account holds the reference
// photos its NPU matches against, and the pet id it reports them under.
//
// Asked only when pressed — this reaches out to PetKit and downloads
// photographs, which is not something a page load gets to do.
function importPetsCard(aiDevices) {
  return `<div class="card">
    <h3>Import from PetKit${help(
      'Asks PetKit which pets this device recognises and downloads their reference photos. Each pet arrives under a new local id with PetKit’s own id bound to it, so events the box already recorded under that id get named too. Nothing is sent until you press the button.',
    )}</h3>
    <p class="sub">Brings the mugshots across and names the history already recorded under PetKit's pet ids. Imported pets are called <code>PetKit pet &lt;id&gt;</code> — the name is not in the data a device receives, so rename them afterwards.</p>
    ${aiDevices
      .map(
        d => `<div class="unbound">
      <b>${esc(d.name || '#' + d.id)}</b>
      <span class="grow"></span>
      <button class="mini" data-action="pets-cloud-import" data-id="${esc(d.id)}">Import from PetKit</button>
    </div>`,
      )
      .join('')}
  </div>`;
}

// Recognition is off everywhere. The pets are still stored — this only hides a
// section that would be configuring a matcher nobody is running, and the toggle
// that changes it is the card directly above.
function recognitionOffCard() {
  return `<div class="card empty">
    <div class="big">\u{1F634}</div>
    <b>Pet recognition is off</b>
    <p class="sub" style="margin:6px 0 0">Your mugshots are kept, but nothing is matching
      against them. Turn <b>Recognise pets</b> back on above to manage them.</p>
  </div>`;
}

// The per-device AI settings. They sit here rather than on the device page
// because they are about the pets: recognition, whether the box listens for
// yowling, whether it reads urine pH. The device page keeps a pointer.
function deviceAiCard(d, ourFaceIds) {
  const ents = (d.entities || []).filter(e => AI_ENTITY_KEYS.includes(e.key));
  const enabled = d.aiInfo ? d.aiInfo.ai_enabled : true;
  return `<div class="card">
    <div class="row" style="align-items:baseline">
      <h3 style="flex:1;margin:0">On-device AI</h3>
      <span class="mut">${esc(d.name)}</span>
    </div>
    <p class="sub" style="margin-top:8px">What this device's camera watches and listens for.</p>
    <div class="ctrls">
      <label class="ctrl"><span>Recognise pets</span><span class="sw"><input type="checkbox" ${
        enabled ? 'checked' : ''
      } data-change="set-ai" data-id="${esc(d.id)}"><span class="sl"></span></span></label>
      ${ents.map(e => controlRow(d.id, e)).join('')}
    </div>
    ${facesOnDevice(d, ourFaceIds)}
  </div>`;
}

// Identities the device reports that match no pet. Almost always ids a box
// cached from PetKit's cloud before the takeover — we show them and let the
// user say who they are, rather than guessing (with one pet in the table a
// guess would even look right, and be wrong the day a second animal appears).
function unboundCard(unbound, pets) {
  if (!pets.length) return '';
  return `<div class="card">
    <h3>Unrecognized identities</h3>
    <p class="sub">Your box reported these pet ids, but they are not ours — it is still matching
      against mugshots cached from PetKit's cloud. Bind one to name its past events. Once the
      device picks up your own photos it reports our ids instead and this list empties by itself.</p>
    ${unbound
      .map(
        u => `<div class="unbound">
      <code>#${esc(u.pet_ref)}</code>
      <span class="mut">${esc(u.count)} event${u.count === 1 ? '' : 's'}${
        u.last_ts ? ', last ' + esc(new Date(u.last_ts * 1000).toLocaleString()) : ''
      }</span>
      <span class="grow"></span>
      <select data-role="bind-pet">${pets
        .map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`)
        .join('')}</select>
      <button class="mini" data-action="bind-pet-ref" data-ref="${esc(u.pet_ref)}">Bind</button>
    </div>`,
      )
      .join('')}
  </div>`;
}

onAction('delete-face', el => deleteFace(el.dataset.id, el.dataset.face));

onAction('bind-pet-ref', el =>
  bindPetRef(el.dataset.ref, el.closest('.unbound').querySelector('[data-role=bind-pet]').value),
);

onAction('pets-cloud-import', async el => {
  el.disabled = true;
  toast('Asking PetKit and fetching the photos…');
  const r = await api('pets/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_id: Number(el.dataset.id) }),
  });
  el.disabled = false;
  if (r.error) return toast('Error: ' + r.error);
  const imported = (r.results || []).filter(x => x.outcome === 'imported');
  // Both numbers matter and neither is obvious: a photo can be refused after
  // it downloads (it has to be a real JPEG), and the bound count is history
  // that just got named.
  const photos = imported.reduce((n, x) => n + x.faces_imported, 0);
  const offered = imported.reduce((n, x) => n + x.faces_offered, 0);
  const named = imported.reduce((n, x) => n + x.bound_events, 0);
  toast(
    imported.length
      ? `Imported ${imported.length} pet${imported.length === 1 ? '' : 's'}, ` +
          `${photos} of ${offered} photo${offered === 1 ? '' : 's'}` +
          (named ? `, named ${named} past event${named === 1 ? '' : 's'}` : '')
      : 'Nothing new — PetKit lists no pets this device does not already have',
  );
  loadPets();
});

async function deleteFace(petId, faceId) {
  // Confirmed like delete-pet: this unlinks a file, and the device keeps
  // matching against it until its next poll, so it is not trivially undone.
  if (!confirm('Remove this mugshot?')) return;
  await api('pets/' + encodeURIComponent(petId) + '/faces/' + encodeURIComponent(faceId), {
    method: 'DELETE',
  });
  loadPets();
}

async function bindPetRef(ref, petId) {
  // Additive: read the pet's current aliases first, or binding a second
  // identity would silently drop the first.
  const cur = (await api('pets/' + encodeURIComponent(petId))).pet || {};
  let ids = [];
  try {
    ids = JSON.parse(cur.device_pet_ids_json || '[]');
  } catch (e) {
    /* an unreadable alias list is replaced, not extended */
  }
  if (!ids.includes(Number(ref))) ids.push(Number(ref));
  const r = await api('pets/' + encodeURIComponent(petId), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_pet_ids: ids }),
  });
  toast(
    r.pet
      ? `Bound — ${r.bound_events} past event${r.bound_events === 1 ? '' : 's'} attributed`
      : 'Error: ' + (r.error || 'failed'),
  );
  loadPets();
}

export { loadPets };
