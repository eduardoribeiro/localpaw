import { onAction } from './delegate.js';
import { loadDevices, startCollapsed } from './devices.js';
import { loadDeviceLogs } from './log.js';
import { loadCapture } from './capture.js';
import { loadPatchers } from './patchers.js';
import { loadSetup } from './setup.js';
import { loadProvision } from './provision.js';
import { loadPreferences } from './preferences-settings.js';
import { loadNotifications } from './notifications-settings.js';
import { loadGeneral } from './general-settings.js';
import { loadTimeline } from './timeline.js';
import { loadPets } from './pets.js';
import { initDeviceHistory } from './device-history.js';
import { initFeedingHistory } from './feeding-history.js';

// The top bar has four places; two of them hold several views behind their own menu, so nothing was
// removed, only regrouped:
//   Devices   the card grid and the device drawer
//   Pets      the pet list
//   Activity  Timeline | Logs | History
//   Settings  Connection, Storage, Diagnostics, Cloud proxy, Patchers, Bluetooth set-up
// A view is a name, the `tab-<name>` section element that shows it, and a loader. Several views can
// share one section (the three Setup views are the same element with a different section rendered).
const VIEWS = {
  devices: { tab: 'devices', load: () => loadDevices() },
  pets: { tab: 'pets', load: () => loadPets() },
  timeline: { tab: 'timeline', load: () => loadTimeline() },
  log: { tab: 'log', load: () => loadDeviceLogs() },
  history: {
    tab: 'history',
    load: () => {
      initDeviceHistory();
      initFeedingHistory();
    },
  },
  general: { tab: 'general', load: () => loadGeneral() },
  connection: { tab: 'setup', load: () => loadSetup('connection') },
  storage: { tab: 'setup', load: () => loadSetup('storage') },
  diagnostics: { tab: 'capture', load: () => loadCapture() },
  proxy: { tab: 'setup', load: () => loadSetup('proxy') },
  patchers: { tab: 'patchers', load: () => loadPatchers() },
  provision: { tab: 'provision', load: () => loadProvision() },
  notifications: { tab: 'notifications', load: () => loadNotifications() },
  prefs: { tab: 'prefs', load: () => loadPreferences() },
};
// The Bluetooth page's second block is written in the page's HTML, folded; tell the fold memory so its first click opens it.
startCollapsed('ble:Provide from this page');
const GROUPS = {
  devices: { views: ['devices'] },
  pets: { views: ['pets'] },
  activity: { views: ['timeline', 'log', 'history'], switchId: 'subActivity' },
  settings: {
    views: [
      'general',
      'connection',
      'storage',
      'diagnostics',
      'proxy',
      'patchers',
      'provision',
      'notifications',
      'prefs',
    ],
    switchId: 'subSettings',
    shellId: 'settingsShell',
  },
};
const ALL_TABS = [...new Set(Object.values(VIEWS).map(v => v.tab))];
// The last view opened in each group, so coming back to Settings lands where you were.
const LAST = {};

function show(group, view) {
  const g = GROUPS[group];
  if (!g) return;
  const v = g.views.includes(view) ? view : LAST[group] || g.views[0];
  LAST[group] = v;
  document.querySelectorAll('#mainNav button').forEach(x => {
    const on = x.dataset.tab === group;
    x.classList.toggle('on', on);
    x.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  ALL_TABS.forEach(t =>
    document.getElementById('tab-' + t).classList.toggle('hidden', t !== VIEWS[v].tab),
  );
  Object.entries(GROUPS).forEach(([name, grp]) => {
    if (grp.shellId)
      document.getElementById(grp.shellId).classList.toggle('hidden', name !== group);
    if (!grp.switchId) return;
    const sw = document.getElementById(grp.switchId);
    sw.classList.toggle('hidden', name !== group && !grp.shellId);
    sw.querySelectorAll('button').forEach(b => {
      const on = b.dataset.view === LAST[name];
      b.classList.toggle('on', on);
      b.setAttribute(
        b.getAttribute('role') === 'tab' ? 'aria-selected' : 'aria-pressed',
        on ? 'true' : 'false',
      );
    });
  });
  // Devices needs an entry now: refreshes are skipped while the tab is
  // hidden, so coming back to it has to repaint rather than wait for a tick.
  VIEWS[v].load();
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
const OLD_NAMES = { setup: 'connection', capture: 'diagnostics' };
function gotoTab(t) {
  const view = OLD_NAMES[t] || t;
  for (const [group, g] of Object.entries(GROUPS)) {
    if (g.views.includes(view)) return show(group, view);
  }
}
onAction('goto-tab', el => {
  // The Add device wizard's Bluetooth option is a goto-tab too; close it on the way.
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  gotoTab(el.dataset.tab);
});

export { gotoTab };
