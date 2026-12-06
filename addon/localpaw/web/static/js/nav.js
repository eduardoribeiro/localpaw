import { onAction } from './delegate.js';
import { loadDevices } from './devices.js';
import { loadDeviceLogs } from './log.js';
import { loadCapture } from './capture.js';
import { loadPatchers } from './patchers.js';
import { loadSetup } from './setup.js';
import { loadProvision } from './provision.js';
import { loadTimeline, tlSetDevice } from './timeline.js';
import { closeDrawer } from './cards.js';
import { loadPets } from './pets.js';

// The top bar has four places; the older tabs live behind two of them as a view
// switch, so nothing was removed, only regrouped:
//   Devices   the card grid and the device drawer
//   Pets      the pet list
//   Activity  Timeline | Logs
//   Settings  Setup | Capture | Patchers | Bluetooth set-up
// Each section element keeps the `tab-<name>` id it always had.
const GROUPS = {
  devices: { views: ['devices'], first: 'devices' },
  pets: { views: ['pets'], first: 'pets' },
  activity: { views: ['timeline', 'log'], first: 'timeline', switchId: 'subActivity' },
  settings: {
    views: ['setup', 'capture', 'patchers', 'provision'],
    first: 'setup',
    switchId: 'subSettings',
  },
};
const ALL_VIEWS = Object.values(GROUPS).flatMap(g => g.views);
const LOADERS = {
  devices: loadDevices,
  log: loadDeviceLogs,
  capture: loadCapture,
  patchers: loadPatchers,
  setup: loadSetup,
  provision: loadProvision,
  timeline: loadTimeline,
  pets: loadPets,
};
// The last view opened in each group, so coming back to Settings lands where you were.
const LAST = {};

function show(group, view) {
  const g = GROUPS[group];
  if (!g) return;
  const v = g.views.includes(view) ? view : LAST[group] || g.first;
  LAST[group] = v;
  document.querySelectorAll('#mainNav button').forEach(x => {
    const on = x.dataset.tab === group;
    x.classList.toggle('on', on);
    x.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  ALL_VIEWS.forEach(t => document.getElementById('tab-' + t).classList.toggle('hidden', t !== v));
  Object.entries(GROUPS).forEach(([name, grp]) => {
    if (!grp.switchId) return;
    const sw = document.getElementById(grp.switchId);
    sw.classList.toggle('hidden', name !== group);
    sw.querySelectorAll('button').forEach(b => {
      const on = b.dataset.view === LAST[name];
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  });
  // Devices needs an entry now: refreshes are skipped while the tab is
  // hidden, so coming back to it has to repaint rather than wait for a tick.
  if (LOADERS[v]) LOADERS[v]();
}

document
  .querySelectorAll('#mainNav button')
  .forEach(b => b.addEventListener('click', () => show(b.dataset.tab, null)));
document
  .querySelectorAll('.viewswitch button')
  .forEach(b =>
    b.addEventListener('click', () => show(b.closest('.viewswitch').dataset.group, b.dataset.view)),
  );

// Old tab names still work for every link that says "go to the Provision tab".
function gotoTab(t) {
  for (const [group, g] of Object.entries(GROUPS)) {
    if (g.views.includes(t)) return show(group, t);
  }
}
onAction('goto-tab', el => {
  // The Add device dialog's Bluetooth option is a goto-tab too; close it on the way.
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  gotoTab(el.dataset.tab);
});

// The drawer's Timeline tab: close it and show this device's day in Activity.
onAction('show-device-activity', el => {
  closeDrawer();
  tlSetDevice(String(el.dataset.id));
  gotoTab('timeline');
});

export { gotoTab };
