import { icon, outlineIcon } from './icons.js';
import { BASE, api, esc, relTime, toast } from './core.js';
import { onAction, onChange, onInput } from './delegate.js';
import { help } from './help.js';
import { controlRow } from './entities.js';
import { AI_ENTITY_KEYS, block, facesOnDevice, fetchDeviceDetail } from './devices.js';
import { fmtWhen, fmtQuantity } from './prefs.js';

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

//: What each service's link asks for. A Petlibro link is the collar's RFID tag (a tag a fountain or feeder reports is then
//: named after this pet: "Last drink by", the timeline); the others are an id of the service's own.
const LINK_REF = {
  petlibro: {
    label: 'RFID tag on the collar',
    placeholder: 'the tag as the device reports it',
    hint: 'Petlibro fountains and the One RFID feeder name a pet by the tag on its collar. The tag a device last saw is the "Last drink tag" sensor on its page; copy it here to name the pet.',
  },
  tuya: {
    label: 'Its id for this pet',
    placeholder: '',
    hint: 'Tuya support is coming. A link recorded here is kept until it does.',
  },
  other: {
    label: 'Its id for this pet',
    placeholder: '',
    hint: 'The id the other service uses for this animal.',
  },
};

//: Which pet's drawer is open: null (closed), 'new', or a pet id.
let SELECTED = null;
//: Unsaved edits to that pet's profile. A reload (a photo upload, a link) re-renders the drawer, and
//: must not eat what is half typed.
let DRAFT = {};
//: The drawer's open tab: profile, links, photos or unrec. A pet always opens on Profile.
let TAB = 'profile';
let CACHE = { pets: [], ds: [], aiDevices: [], aiNames: [], recognisingIds: [], unbound: [] };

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

// The pet's photo when it has one, else its first letter, as the concept does.
const initialOf = p =>
  esc(
    String(p.name || '?')
      .trim()
      .charAt(0)
      .toUpperCase() || '?',
  );
function avatarHtml(p, big) {
  return `<span class="pavatar${big ? ' big' : ''}">${
    p.avatar_url ? `<img src="${BASE}${esc(p.avatar_url)}" alt="">` : initialOf(p)
  }</span>`;
}

// One pet, as a card: the photo beside the name and details, the quick facts under it, and the last device
// the pet used (what its latest recognised visit came from).
function petTile(p) {
  const sub = [SPECIES_LABEL[p.species], p.breed].filter(Boolean).join(' · ');
  const lv = p.last_visit;
  const used = lv
    ? `Last used ${esc(lv.device_name || 'a device')} · ${esc(relTime(lv.ts))}`
    : 'No visits recorded yet';
  return `<button type="button" class="pcard" data-action="pet-open" data-id="${esc(p.id)}" aria-label="Open ${esc(p.name)}">
    <div class="pc-top">${avatarHtml(p)}<div class="pc-id"><div class="dname">${esc(p.name)}</div>
      <div class="mut pc-sub">${esc(sub || 'No details yet')}</div></div></div>
    <div class="dfacts"><div><span class="fk">Last weight</span><span class="fv">${p.weight ? esc(fmtQuantity(p.weight, 'kg')) : '—'}</span></div>
      <div><span class="fk">Age</span><span class="fv">${esc(ageText(p.birthday) || '—')}</span></div></div>
    <div class="mut pc-dev">${icon('devices')}<span>${used}</span></div></button>`;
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
  CACHE = { pets, ds, aiDevices, aiNames: info.ai_device_names || [], recognisingIds, unbound };

  v.innerHTML = `
    <div class="page-h">
      <div><p class="eyebrow">Pets</p><h2 class="pagetitle">Who lives <span class="serif-i">here</span></h2>
        <p class="mut pagesub">Profiles help LocalPaw match visits and meals to the right pet.</p></div>
      <button type="button" class="act primary" data-action="pet-new">${icon('plus', { cls: 'inl' })}Add pet</button>
    </div>
    <div class="dgrid pgrid">
      ${pets.map(petTile).join('')}
      <button type="button" class="dcard dadd" data-action="pet-new"><span class="plus">${icon('plus')}</span><b>Add a pet</b>
        <span class="mut">Name, photo, details, and links to PetKit or other services</span></button>
    </div>
    ${
      aiDevices.length
        ? `<details class="card recog" open><summary>Recognition on camera devices</summary>
      ${aiDetails.map(d => deviceAiCard(d, ourFaceIds)).join('')}
      ${recognising ? '' : recognitionOffCard()}
      ${importPetsCard(aiDevices)}</details>`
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
// The concept's four tabs: Profile, Links, Recognition photos and Unrecognised. Every card in them is a
// collapsible `block`, as in the device drawer.
const draftOr = (p, k) => (DRAFT[k] !== undefined ? DRAFT[k] : (p[k] ?? ''));
const opt = (value, label, cur) =>
  `<option value="${esc(value)}"${String(cur) === String(value) ? ' selected' : ''}>${esc(label)}</option>`;
const field = (label, inner, hint) =>
  `<label class="field">${label}${inner}${hint ? `<span class="hint">${hint}</span>` : ''}</label>`;

function profileTab(p, isNew) {
  const f = k => esc(draftOr(p, k));
  const neutered = draftOr(p, 'neutered');
  const spayed = neutered === true || String(neutered) === '1';
  const age = ageText(draftOr(p, 'birthday'));
  const photo = isNew
    ? '<p class="hint">Add the pet first, then give it a photo.</p>'
    : `<button type="button" class="act" data-action="pet-photo-choose">${p.avatar_url ? 'Change photo' : 'Upload photo'}</button>
       ${p.avatar_url ? '<button type="button" class="act ghost" data-action="pet-photo-remove">Remove</button>' : ''}
       <input type="file" id="petPhotoInput" accept="image/*" hidden data-change="pet-photo">
       <p class="hint">JPG or PNG. Shown on this page and in the Timeline; it is never sent to a device.</p>`;
  const sex = draftOr(p, 'sex');
  const profile = block(
    'pet' + (p.id || 'new'),
    'Profile',
    `<div class="pf-photo">${avatarHtml(p, true)}<div>${photo}</div></div>
    <div class="pf-grid">
      ${field('<span>Name <span class="req" aria-hidden="true">*</span></span>', `<input data-input="pet-field" data-field="name" value="${f('name')}" autocomplete="off">`)}
      ${field(
        'Kind',
        `<select data-input="pet-field" data-field="species">${opt('', 'Not set', draftOr(p, 'species'))}${Object.entries(
          SPECIES_LABEL,
        )
          .map(([k, l]) => opt(k, l, draftOr(p, 'species')))
          .join('')}</select>`,
      )}
      ${field('Breed', `<input data-input="pet-field" data-field="breed" value="${f('breed')}" autocomplete="off">`)}
      ${field('Sex', `<select data-input="pet-field" data-field="sex">${opt('', 'Not set', sex)}${opt('female', 'Female', sex)}${opt('male', 'Male', sex)}${opt('unknown', 'Unknown', sex)}</select>`)}
      ${field('Birthday', `<input type="date" data-input="pet-field" data-field="birthday" value="${f('birthday')}">`, age ? 'Age: ' + esc(age) : '')}
      ${field('Weight (kg)', `<input data-input="pet-field" data-field="weight" inputmode="decimal" value="${f('weight')}" placeholder="for example 4.2">`, 'You can correct it here.')}
    </div>
    <div class="setrow"><div class="od-fill"><div class="t">Spayed or neutered</div></div>
      <div class="ctl"><label class="sw"><input type="checkbox" ${spayed ? 'checked' : ''} data-change="pet-neutered" aria-label="Spayed or neutered"><span class="sl"></span></label></div></div>
    ${field('Notes', `<textarea rows="3" data-input="pet-field" data-field="notes" placeholder="Vet details, food, anything worth remembering">${f('notes')}</textarea>`)}`,
  );
  const points = [60, 52, 58, 48, 54, 46, 50];
  const history = isNew
    ? ''
    : block(
        'pet' + p.id,
        'Weight history',
        `<div class="sample-chart"><svg viewBox="0 0 320 110" width="100%" height="110" role="img" aria-label="Sample weight chart, not real data"><line x1="0" y1="100" x2="320" y2="100" stroke="var(--lp-line)"/><polyline fill="none" stroke="var(--lp-accent-text)" stroke-width="2" stroke-dasharray="5 4" points="${points.map((y, i) => 10 + i * 50 + ',' + y).join(' ')}"/>${points
          .map(
            (y, i) =>
              `<circle cx="${10 + i * 50}" cy="${y}" r="3" fill="var(--lp-surface)" stroke="var(--lp-accent-text)" stroke-width="2"/>`,
          )
          .join('')}</svg></div>`,
        { sub: 'Planned. Layout preview with sample points, not real readings.' },
      );
  const foot = `<div class="pet-actions">${
    isNew
      ? ''
      : `<button type="button" class="act danger" data-action="pet-delete">${outlineIcon('trash')}Delete pet</button>`
  }<span class="grow"></span><button type="button" class="act primary" data-action="pet-save">${isNew ? 'Add pet' : 'Save changes'}</button></div>`;
  return profile + history + foot;
}

// PetKit identifies a pet by a number; linking the number a device reports names that pet's past events too.
// Other services are a recorded fact: nothing reads them until that service has an adapter.
function linksTab(p) {
  const bound = p.petkit_ids || [];
  const free = CACHE.unbound.length;
  const links = p.links || [];
  const petkit = block(
    'pet' + p.id,
    'PetKit identity',
    `<dl class="dl"><dt>PetKit pet ID</dt><dd>${
      bound.length
        ? bound
            .map(
              id => `<span class="badge">#${esc(id)}
          <a class="danger-link" data-action="pet-unlink-petkit" data-ref="${esc(id)}" title="Unlink">unlink</a></span>`,
            )
            .join(' ')
        : '<span class="mut">Not linked</span>'
    }</dd></dl>
    <p class="hint">${
      free
        ? `${free} PetKit pet${free === 1 ? '' : 's'} not matched to anyone yet. <button type="button" class="mini" data-action="pet-tab" data-tab="unrec">See Unrecognised</button>`
        : 'A PetKit pet this app has no profile for appears under Unrecognised when a device reports it.'
    }</p>`,
    {
      sub: 'Matches this profile to the pet PetKit recognises at the litter box.',
    },
  );
  const row = (ico, name, detail, end) =>
    `<li>${ico}<div class="od-fill"><b>${name}</b><div class="small mut">${detail}</div></div>${end}</li>`;
  const services = block(
    'pet' + p.id,
    'Other services',
    `<ul class="plist">
      ${row(icon('paw'), 'PetKit', bound.length ? bound.map(id => '#' + esc(id)).join(', ') : 'Not linked', bound.length ? '<span class="badge" data-k="ok"><span class="dot"></span>Linked</span>' : '<span class="badge">Not linked</span>')}
      ${links
        .map((l, i) =>
          row(
            icon('devices'),
            esc(l.label || l.manufacturer),
            `<code>${esc(l.ref)}</code>`,
            `<a class="danger-link" data-action="pet-unlink-service" data-i="${i}" title="Remove">remove</a>`,
          ),
        )
        .join('')}
      ${row(icon('devices'), 'Tuya and others', 'Support is coming. Links recorded here are kept until it does.', '<span class="badge">Coming soon</span>')}
    </ul>
    <div class="pf-grid pf-link">
      <label class="field">Service<select id="plMaker" data-input="pet-link-maker">${OTHER_MAKERS.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}<option value="__other">Other…</option></select></label>
      <label id="plOtherWrap" class="field hidden">Service name<input id="plOther" placeholder="for example whisker" autocomplete="off"></label>
      <label class="field"><span id="plRefLabel">${esc(LINK_REF[OTHER_MAKERS[0][0]].label)}</span><input id="plRef" autocomplete="off" placeholder="${esc(LINK_REF[OTHER_MAKERS[0][0]].placeholder)}"></label>
      <label class="field">Label (optional)<input id="plLabel" autocomplete="off"></label>
    </div>
    <p id="plRefHint" class="hint">${esc(LINK_REF[OTHER_MAKERS[0][0]].hint)}</p>
    <div class="pet-actions"><button type="button" class="act" data-action="pet-link-add">Add link</button></div>`,
    {
      sub: 'A Petlibro collar tag, a Tuya group, anything else that knows this animal by its own id.',
    },
  );
  return petkit + services;
}

// The reference photos a camera device matches against, and which devices should use them.
function photosTab(p) {
  let devIds = [];
  try {
    devIds = JSON.parse(p.device_ids_json || '[]');
  } catch (e) {
    /* a pet linked to nothing reads better than a broken section */
  }
  const faces = p.faces || [];
  const full = faces.length >= MAX_FACES;
  const off = id => !CACHE.recognisingIds.includes(id);
  const names = CACHE.aiDevices.map(d => esc(d.name)).join(', ');
  return `<div class="banner" data-k="info">${icon('camera')}<div>Shown because a camera device is set up (${names}). Good photos help LocalPaw tell pets apart.</div></div>
  ${block(
    'pet' + p.id,
    'Recognition photos',
    `${CACHE.aiDevices
      .map(
        d => `<div class="setrow"><div class="od-fill"><div class="t">${esc(d.name)}</div>
          <div class="h">${off(d.id) ? 'Recognition is off on this device.' : 'Use these photos on this device.'}</div></div>
          <div class="ctl"><label class="sw"><input type="checkbox" ${devIds.includes(d.id) ? 'checked' : ''} data-change="pet-device" data-device="${esc(d.id)}"><span class="sl"></span></label></div></div>`,
      )
      .join('')}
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
          : `<button type="button" class="tile tile-add" data-action="crop-open"
                     data-id="${esc(p.id)}" data-name="${esc(p.name)}">
               <span class="plus">${icon('plus')}</span><span>Add photo</span>
             </button>`
      }
    </div>
    <div class="pet-foot mut">${faces.length} of ${MAX_FACES} photos${full ? ' · full' : ''}</div>`,
    {
      sub: `Up to ${MAX_FACES} photos. The camera device downloads them and matches against them itself: more angles, better recognition.`,
    },
  )}`;
}

// Identities a device reported that match no pet, almost always ids a box cached from PetKit's cloud before the
// takeover. We show them and let the user say who they are, rather than guessing: with one pet in the table a
// guess would even look right, and be wrong the day a second animal appears.
function unrecTab(p) {
  const list = CACHE.unbound;
  const pets = CACHE.pets;
  const banner = `<div class="banner" data-k="info">${icon('info')}<div>These pets were reported by a device but match no profile. Attach one to ${esc(p.name)} or another pet to name its past events.</div></div>`;
  if (!list.length)
    return `${banner}<div class="empty mut"><b>Nothing to attach</b><p>Every identity LocalPaw has seen is matched to a pet.</p></div>`;
  return `${banner}<ul class="plist">${list
    .map(
      u => `<li class="unbound">${icon('paw')}
      <div class="od-fill"><b>Unknown pet #${esc(u.pet_ref)}</b>
        <div class="small mut">Seen ${esc(u.count)} time${u.count === 1 ? '' : 's'}${
          u.last_ts ? ', last ' + esc(fmtWhen(u.last_ts)) : ''
        }</div></div>
      <select data-role="bind-pet" aria-label="Attach to">${pets
        .map(q => opt(q.id, q.name, p.id))
        .join('')}</select>
      <button type="button" class="act" data-action="bind-pet-ref" data-ref="${esc(u.pet_ref)}">Attach</button></li>`,
    )
    .join('')}</ul>`;
}

// The tab bar and the open tab. Recognition photos is disabled, with the reason on hover, when no device here can
// recognise a pet; it is never just missing, so it is clear the feature exists.
function petBody(p, isNew) {
  if (isNew) return profileTab(p, true);
  const hasCam = CACHE.aiDevices.length > 0;
  const tabs = [
    ['profile', 'Profile'],
    ['links', 'Links'],
    ['photos', 'Recognition photos'],
    ['unrec', 'Unrecognised'],
  ];
  if (TAB === 'photos' && !hasCam) TAB = 'profile';
  const bar = `<div class="dtabs" role="tablist" aria-label="${esc(p.name)} sections">${tabs
    .map(([k, label]) => {
      const n = k === 'unrec' ? CACHE.unbound.length : 0;
      const count = n ? `<span class="count">${n}</span>` : '';
      if (k === 'photos' && !hasCam)
        return `<button type="button" role="tab" class="dis" aria-disabled="true" aria-selected="false" tabindex="-1" title="Recognition photos need a camera device that recognises pets${
          CACHE.aiNames.length ? ' (' + esc(CACHE.aiNames.join(', ')) + ')' : ''
        }. None is set up.">${label}</button>`;
      return `<button type="button" role="tab" class="${k === TAB ? 'on' : ''}" aria-selected="${k === TAB}" data-action="pet-tab" data-tab="${k}">${label}${count}</button>`;
    })
    .join('')}</div>`;
  const content = { profile: profileTab, links: linksTab, photos: photosTab, unrec: unrecTab }[TAB](
    p,
    false,
  );
  return bar + `<div class="dtab-body" role="tabpanel">${content}</div>`;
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
  const mark = document.getElementById('petDrIcon');
  mark.classList.toggle('has-img', !!pet.avatar_url);
  mark.innerHTML = pet.avatar_url
    ? `<img class="dimg" src="${BASE}${esc(pet.avatar_url)}" alt="">`
    : `<span class="ini">${isNew ? icon('plus') : initialOf(pet)}</span>`;
  const body = document.getElementById('petDrBody');
  // never redraw under the cursor
  const a = document.activeElement;
  if (a && body.contains(a) && a.matches('input:not([type=file]), textarea, select')) return;
  body.innerHTML = petBody(pet, isNew);
}
function openPet(id) {
  SELECTED = id;
  DRAFT = {};
  TAB = 'profile';
  paintDrawer();
}
function closePet() {
  SELECTED = null;
  DRAFT = {};
  TAB = 'profile';
  paintDrawer();
}
onAction('pet-tab', el => {
  TAB = el.dataset.tab;
  paintDrawer();
});
onChange('pet-neutered', el => {
  DRAFT.neutered = el.checked ? '1' : '0';
});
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
  const ask = LINK_REF[el.value === '__other' ? 'other' : el.value] || LINK_REF.other;
  document.getElementById('plRefLabel').textContent = ask.label;
  document.getElementById('plRef').placeholder = ask.placeholder;
  document.getElementById('plRefHint').textContent = ask.hint;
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
