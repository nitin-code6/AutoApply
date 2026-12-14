// A notice on every page when Chrome runs an older AutoApply extension than this AutoApply hands out. Chrome keeps
// running an unpacked extension's old copy until it is reloaded, so the notice says exactly how to update.
// "Later" hides it for a day (in this browser only); a newer version brings it back at once.
import { toast } from '../lib/api.js';
import { $, esc } from '../lib/dom.js';
import { icons } from './icons.js';

const LATER_KEY = 'jobbot-extension-update-later';
const DAY = 24 * 60 * 60 * 1000;
let shown = null;

function laterFor(key) {
  try {
    const saved = JSON.parse(localStorage.getItem(LATER_KEY) || 'null');
    return saved && saved.key === key && Date.now() - saved.at < DAY;
  } catch {
    return false;
  }
}

export function renderExtensionUpdate(el, state) {
  const ext = state?.extension;
  const key = ext?.outdated ? `${ext.version || 'old'}>${ext.latest_version}` : null;
  if (!key || laterFor(key)) { el.innerHTML = ''; shown = null; return; }
  if (key === shown) return;
  shown = key;

  const current = ext.version ? `version ${esc(ext.version)}` : 'an older version';
  el.innerHTML = `<section class="update-bar" role="status" aria-live="polite">
    <span class="ub-icon">${icons.alert}</span>
    <div class="ub-body">
      <b>An update to the AutoApply extension is ready</b>
      <p>Chrome is running ${current} of the extension. Version ${esc(ext.latest_version)} includes the latest fixes for
        applying, and Chrome keeps using the older version until you reload it.</p>
      <ol class="ub-steps" hidden>
        <li>Open <code>chrome://extensions</code> in a new Chrome tab
          <button class="link" data-copy>Copy address</button></li>
        <li>Find <b>AutoApply</b> and click its reload button.</li>
        <li>Installed from the zip file? Download the latest version, replace the old folder with it, then reload.</li>
      </ol>
    </div>
    <div class="ub-actions">
      <button class="btn btn-sm btn-primary" data-steps>How to update</button>
      <a class="btn btn-sm" href="/api/extension.zip" download>Download</a>
      <button class="btn btn-sm btn-ghost" data-later>Later</button>
    </div>
  </section>`;
  $('[data-steps]', el).addEventListener('click', (e) => {
    const steps = $('.ub-steps', el);
    steps.hidden = !steps.hidden;
    e.currentTarget.textContent = steps.hidden ? 'How to update' : 'Hide steps';
  });
  $('[data-copy]', el).addEventListener('click', () =>
    navigator.clipboard.writeText('chrome://extensions').then(() => toast('Copied. Paste it into a new Chrome tab.')));
  $('[data-later]', el).addEventListener('click', () => {
    try { localStorage.setItem(LATER_KEY, JSON.stringify({ key, at: Date.now() })); } catch { /* shown again next load */ }
    el.innerHTML = '';
  });
}
