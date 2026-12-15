// Your profile: the facts the bot may use on forms. Grouped into sections with proper inputs.
import { api, busy, toast } from '../lib/api.js';
import { sectionNav } from '../components/SectionNav.js';
import { $, esc, pretty } from '../lib/dom.js';
import { FormField } from '../components/FormField.js';
import { FIELDS, SECTIONS } from './profileSchema.js';
import { icons } from '../components/icons.js';
import { trackUnsaved } from '../lib/unsaved.js';

let el, profile;
let required = new Set();  // 'personal.phone', 'education.school', ... (from the server)

function sectionCard(title, desc) {
  const card = document.createElement('section');
  card.className = 'card';
  card.innerHTML = `<div class="card-head"><div><h2>${esc(title)}</h2>${desc ? `<p class="sub">${esc(desc)}</p>` : ''}</div></div>`;
  return card;
}

function objectGrid(obj, prefix) {
  const grid = document.createElement('div');
  grid.className = 'grid';
  for (const k of Object.keys(obj)) {
    const spec = FIELDS[`${prefix}.${k}`] || {};
    if (k.startsWith('_') || spec.hidden) continue;
    grid.appendChild(FormField(obj, k, { ...spec, required: required.has(`${prefix}.${k}`) }));
  }
  return grid;
}

function listSection(card, list, key, itemTitle) {
  const reqFirst = (i) => (i === 0 ? required : new Set());  // only the main (first) entry is required
  const body = document.createElement('div');
  card.appendChild(body);
  const draw = () => {
    body.innerHTML = '';
    list.forEach((item, i) => {
      const fs = document.createElement('div');
      fs.className = 'group-card';
      fs.innerHTML = `<div class="entry-head"><b>${esc(itemTitle(item))}</b>
        <button class="btn btn-sm btn-ghost" type="button" data-edit>Remove</button></div>`;
      const saved = required;
      required = reqFirst(i);
      fs.appendChild(objectGrid(item, key));
      required = saved;
      fs.querySelector('button').addEventListener('click', () => { list.splice(i, 1); draw(); });
      body.appendChild(fs);
    });
    const add = document.createElement('button');
    add.className = 'btn btn-sm';
    add.dataset.edit = '';
    add.textContent = `+ Add ${key === 'education' ? 'education' : 'experience'}`;
    add.addEventListener('click', () => {
      const tmpl = list[0] || {};
      list.push(Object.fromEntries(Object.entries(tmpl).map(([k, v]) => [k, typeof v === 'boolean' ? false : ''])));
      draw();
    });
    body.appendChild(add);
  };
  draw();
}

function render() {
  const body = $('#profile-body', el);
  body.innerHTML = '';
  const done = new Set();
  // Optional sections fold away under "More details" so the form stays short.
  const more = document.createElement('details');
  more.className = 'more-details';
  more.innerHTML = '<summary><b>More details</b><span>optional: experience totals, diversity questions, other</span></summary>';
  for (const s of SECTIONS) {
    if (!(s.key in profile)) continue;
    done.add(s.key);
    const card = sectionCard(s.title, s.desc);
    const v = profile[s.key];
    const need = [...required].filter((path) => path.split('.')[0] === s.key);
    if (need.length) {
      const empty = need.filter((path) => {
        let x = profile;
        for (const k of path.split('.')) { x = Array.isArray(x) ? x[0] : x; x = x == null ? x : x[k]; }
        return x == null || x === '' || (Array.isArray(x) && !x.length);
      }).length;
      card.querySelector('.card-head').insertAdjacentHTML('beforeend',
        empty ? `<span class="st st-warn">${empty} to fill</span>` : '<span class="st st-ok">Complete</span>');
    }
    if (s.list) listSection(card, v, s.key, s.itemTitle);
    else if (v && typeof v === 'object') card.appendChild(objectGrid(v, s.key));
    else { const g = document.createElement('div'); g.className = 'grid'; g.appendChild(FormField(profile, s.key, FIELDS[s.key])); card.appendChild(g); }
    (s.optional ? more : body).appendChild(card);
  }
  if (more.children.length > 1) body.appendChild(more);
  // Anything else in profile.json that the schema does not know about.
  for (const [k, v] of Object.entries(profile)) {
    if (done.has(k) || k.startsWith('_')) continue;
    const card = sectionCard(pretty(k));
    if (v && typeof v === 'object' && !Array.isArray(v)) card.appendChild(objectGrid(v, k));
    else { const g = document.createElement('div'); g.className = 'grid'; g.appendChild(FormField(profile, k)); card.appendChild(g); }
    body.appendChild(card);
  }
}

let requiredCount = 0;
let secnav = null;
const PHOTO_LABEL = 'Profile photo';  // as the server lists it among missing fields

// A completion bar, and which required fields are still empty.
function showMissing(missing) {
  const box = $('#profile-missing', el);
  const fields = missing.filter((m) => m !== PHOTO_LABEL);
  const filled = Math.max(0, requiredCount - missing.length);
  const pct = requiredCount ? Math.round((100 * filled) / requiredCount) : 100;
  box.hidden = false;
  box.className = 'profile-progress' + (missing.length ? '' : ' complete');
  box.innerHTML = `
    <div class="pp-top"><div class="pp-ring" style="--p:${pct}"><b>${filled}</b></div><div class="pp-words"><b>${filled} of ${requiredCount}</b>
      <span>required filled</span></div></div>
    <div class="pp-bar"><i style="width:${pct}%"></i></div>
    ${fields.length ? `<p class="pp-missing"><span class="st st-warn">Missing</span> ${fields.map(esc).join(', ')}. The bot searches without them but applies only once they are filled.</p>` : ''}
    ${missing.includes(PHOTO_LABEL) ? '<p class="pp-missing"><span class="st st-warn">Missing: profile photo</span> Forms that ask for a photo wait until it is added.</p>' : ''}`;
}

// The profile photo: sent only when a job form asks for one. Required, so those forms never stop.
function renderPhoto(has) {
  const card = $('#photo-card', el);
  card.innerHTML = `<div class="photo-row">
      <div class="photo-frame">${has ? `<img src="/api/profile/photo?v=${Date.now()}" alt="Your profile photo">` : icons.profile}</div>
      <div class="photo-text">
        <h2>Profile photo<span class="req" aria-label="required" title="Required">*</span></h2>
        <p class="sub">Some job forms ask for a photo; AutoApply attaches this one when they do. Use a clear, recent
          headshot: face the camera, plain background, professional clothes. JPG or PNG, up to 5 MB.</p>
        <div class="row">
          <label class="btn btn-sm ${has ? '' : 'btn-primary'}">${has ? 'Replace photo' : 'Upload photo'}
            <input type="file" accept="image/jpeg,image/png" hidden></label>
          ${has ? '<button class="btn btn-sm btn-ghost" data-remove-photo>Remove</button>' : ''}
        </div>
      </div>
    </div>`;
  const input = $('input[type=file]', card);
  input.addEventListener('change', () => busy(input.closest('label'), async () => {
    const file = input.files[0];
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    const r = await api('/api/profile/photo', { method: 'POST', body: form });
    showMissing(r.missing);
    renderPhoto(true);
    toast(r.retried ? `Photo saved. ${r.retried} job${r.retried === 1 ? '' : 's'} waiting for a photo will be tried again.`
      : 'Photo saved. AutoApply attaches it when a form asks for a photo.');
  }));
  const remove = $('[data-remove-photo]', card);
  if (remove) remove.addEventListener('click', () => busy(remove, async () => {
    if (!window.confirm('Remove your profile photo? Forms that ask for one will wait until you add it again.')) return;
    const r = await api('/api/profile/photo', { method: 'DELETE' });
    showMissing(r.missing);
    renderPhoto(false);
  }));
}

let unsaved;

async function load() {
  if (unsaved.isDirty()) return;  // coming back to the page keeps the edits you have not saved
  try {
    const [p, meta] = await Promise.all([api('/api/profile'), api('/api/profile/meta')]);
    profile = p;
    required = new Set(meta.required.map((path) => path.replace(/\[\d+\]/g, '')));
    requiredCount = meta.required.length;
    showMissing(meta.missing);
    renderPhoto(!meta.missing.includes(PHOTO_LABEL));
    render();
    secnav?.refresh();
  } catch (e) {
    toast(e.message, { error: true });
  }
}

export default {
  id: 'profile',
  title: 'Profile',
  icon: 'profile',
  mount(root) {
    el = root;
    el.innerHTML = `
      <div class="notice" id="profile-missing" hidden></div>
      <section class="card photo-card" id="photo-card" data-no-dirty></section>
      <div id="profile-body"></div>
      <div class="sticky-actions"><button class="btn btn-primary" id="save">Save profile</button></div>`;
    unsaved = trackUnsaved(el, () => load());
    secnav = sectionNav(el, '#photo-card h2, #profile-body .card h2');
    // Left column: the completion summary above the section menu
    const aside = document.createElement('aside');
    aside.className = 'secaside';
    el.prepend(aside);
    aside.append($('#profile-missing', el), el.querySelector('.secnav'));
    const actions = el.parentElement?.querySelector('[data-page-actions]');
    if (actions) {
      actions.innerHTML = '<button class="btn btn-primary" id="save-top">Save profile</button>';
      actions.querySelector('#save-top').addEventListener('click', () => $('#save', el).click());
    }
    $('#save', el).addEventListener('click', (e) => busy(e.currentTarget, async () => {
      const r = await api('/api/profile', { json: profile, method: 'PUT' });
      unsaved.clean();
      showMissing(r.missing);
      const fields = r.missing.filter((m) => m !== PHOTO_LABEL);
      toast(fields.length ? `Saved. ${fields.length} required ${fields.length === 1 ? 'field is' : 'fields are'} still empty.`
        : r.missing.length ? 'Profile saved. Add your profile photo too.' : 'Profile saved');
    }));
  },
  onShow: load,
};
