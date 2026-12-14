// Upload resumes and configure what each one applies for.
import { api, busy, toast } from '../lib/api.js';
import { $ } from '../lib/dom.js';
import { subscribe } from '../lib/store.js';
import { trackUnsaved } from '../lib/unsaved.js';
import { icons } from '../components/icons.js';
import { field } from '../components/controls.js';
import { RoleCard, resumeCheck } from '../components/RoleCard.js';
import { openReview } from '../components/ResumeReview.js';
import { confirmDialog } from '../components/ConfirmDialog.js';

// How recent a job must be to be searched (LinkedIn's "date posted" filter), in hours.
const POSTED = [[24, '1 day'], [168, '1 week'], [720, '1 month'], [2160, '3 months']];
let el, rolesData, lastTask = null;
let unsaved, reloadAfterSave = false;  // edits not saved yet; a reload that waited for them
let autoWords = new Set();  // senior words the search skips on its own (under 3 years); not listed in the box

const template = () => `
  <div id="roles" class="res-grid"></div>
  <section class="card res-add">
    <label class="dropzone" id="drop">
      <input type="file" id="files" data-no-dirty accept=".docx,.pdf" multiple hidden>
      <span class="res-add-ic">${icons.upload}</span>
      <b>Add another resume for a different kind of role</b>
      <span class="muted">AutoApply reads it, suggests job titles, and starts searching for them on the next run. Choose files or drag them here: Word (.docx) or PDF.</span>
      <span class="btn">${icons.upload}Upload .docx or .pdf</span>
    </label>
  </section>
  <section class="card">
    <div class="card-head"><h2>Search filters for all resumes</h2></div>
    <div class="grid">
      ${field('Only jobs posted in the last', `<select id="def-hours">${POSTED.map(([h, l]) => `<option value="${h}">${l}</option>`).join('')}</select>`)}
      ${field('Also skip job titles containing', '<textarea id="def-exclude" rows="2" placeholder="e.g. sales, night shift"></textarea>',
        'optional, comma separated. Senior roles (Senior, Lead, Principal, Director and the like) are skipped automatically while your experience is under 3 years.')}
    </div>
  </section>
  <div class="sticky-actions">
    <button class="btn" id="reparse">Re-read resumes with AI</button>
    <button class="btn btn-primary" id="save">Save</button>
  </div>`;

function withDefaults(role) {
  const d = rolesData.defaults || {};
  role.titles ??= [];
  role.job_types ??= [...(d.job_types || ['full_time'])];
  role.experience ??= { ...(d.experience || { min_years: 0, max_years: 1 }) };
  role.locations ??= structuredClone(d.locations || [{ name: 'India', work_types: ['onsite', 'hybrid', 'remote'] }]);
  return role;
}

async function load(force = false) {
  if (unsaved.isDirty() && !force) {  // never replace edits you have not saved; show the latest after Save
    reloadAfterSave = true;
    return;
  }
  try {
    const data = await api('/api/resumes');
    unsaved.clean();
    reloadAfterSave = false;
    rolesData = data.roles;
    const d = rolesData.defaults || {};
    // An older value (such as 3 days) shows as the nearest choice that is not shorter.
    const hours = d.posted_within_hours ?? 168;
    $('#def-hours', el).value = String((POSTED.find(([h]) => h >= hours) || POSTED[POSTED.length - 1])[0]);
    autoWords = new Set(data.auto_senior_words || []);
    $('#def-exclude', el).value = (d.exclude_title_words || []).filter((w) => !autoWords.has(w)).join(', ');
    const wrap = $('#roles', el);
    wrap.innerHTML = data.resumes.length ? '' : '<section class="card empty">No resumes yet. Upload one below: the AI reads it and suggests job titles.</section>';
    for (const resume of data.resumes) {
      let role = rolesData.roles.find((r) => r.resume === resume.file);
      if (!role) {
        role = { name: resume.file.replace(/\.(pdf|docx)$/i, '').toLowerCase(), enabled: false, resume: resume.file };
        rolesData.roles.push(role);
      }
      wrap.appendChild(RoleCard(withDefaults(role), resume, {
        onReview: (btn) => openReview(resume.file, { onScore: (n) => { btn.innerHTML = resumeCheck(n); } }),
        onDelete: async (btn) => {
          const others = rolesData.roles.filter((r) => r.resume !== resume.file && r.enabled !== false).length;
          const ok = await confirmDialog({
            title: 'Delete this resume?', file: resume.file, confirm: 'Delete resume',
            points: ['The file, its job titles and its search settings are deleted.',
              'Applications already sent with it stay in Jobs and Tracker.', 'This cannot be undone.'],
            warn: role.enabled !== false && !others ? 'It is the only resume switched on: searching stops until you add or switch on another one.' : '',
          });
          if (!ok) return;
          busy(btn, async () => {
            await api(`/api/resumes/${encodeURIComponent(resume.file)}`, { method: 'DELETE' });
            toast(`${resume.file} deleted`);
            load(true);
          });
        },
      }));
    }
  } catch (e) {
    toast(e.message, { error: true });
  }
}

async function upload(files) {
  if (!files?.length) return;
  const form = new FormData();
  [...files].forEach((f) => form.append('files', f));
  let names;
  try {
    names = (await api('/api/resumes', { method: 'POST', body: form })).files;  // the names as saved
    toast('Uploaded. The AI is reading it now (about 10 seconds).');
  } catch (e) {
    toast(e.message, { error: true });
    return;
  }
  // Show the new resumes as soon as the AI has read them (checked every 2 seconds, up to a minute).
  for (let i = 0; i < 30; i += 1) {
    const r = await api('/api/resumes').catch(() => null);
    if (r && names.every((n) => r.resumes.some((x) => x.file === n && (x.role || x.parse_error)))) break;
    await new Promise((done) => setTimeout(done, 2000));
  }
  if (unsaved.isDirty()) toast('The new resume is ready. Save your changes and it shows here.');
  load();
}

async function save(btn) {
  await busy(btn, async () => {
    rolesData.defaults ||= {};
    rolesData.defaults.posted_within_hours = parseInt($('#def-hours', el).value);
    rolesData.defaults.exclude_title_words = $('#def-exclude', el).value.split(',').map((s) => s.trim().toLowerCase())
      .filter((w) => w && !autoWords.has(w));   // senior words are automatic; only your own are kept
    for (const r of rolesData.roles) {
      r.locations = (r.locations || []).filter((l) => l.name.trim());
      if (r.enabled === false) continue;
      if (!r.titles?.length) throw new Error(`${r.resume}: add at least one job title, or switch it off`);
      if (!r.job_types?.length) throw new Error(`${r.resume}: pick at least one job type`);
      if (!r.locations.length) throw new Error(`${r.resume}: add at least one location`);
      if (r.experience.min_years > r.experience.max_years) throw new Error(`${r.resume}: experience "from" is more than "to"`);
    }
    const r = await api('/api/roles', { json: rolesData, method: 'PUT' });
    unsaved.clean();
    if (reloadAfterSave) load();  // something changed in the background while you were editing
    toast(r.dropped ? `Saved. ${r.dropped} waiting job${r.dropped === 1 ? '' : 's'} no longer fit${r.dropped === 1 ? 's' : ''} these settings and left the queue.`
      : 'Saved. Used from the next search.');
  });
}

export default {
  id: 'resumes',
  title: 'Resumes & roles',
  icon: 'resume',
  mount(root) {
    el = root;
    el.innerHTML = template();
    unsaved = trackUnsaved(el, () => load(true));
    const drop = $('#drop', el);
    const actions = el.parentElement?.querySelector('[data-page-actions]');
    if (actions) {
      actions.innerHTML = `<button class="btn btn-primary" id="upload-top">${icons.upload}Upload resume</button>`;
      actions.querySelector('#upload-top').addEventListener('click', () => $('#files', el).click());
    }
    $('#files', el).addEventListener('change', (e) => { upload(e.target.files); e.target.value = ''; });
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files); });
    $('#save', el).addEventListener('click', (e) => save(e.currentTarget));
    $('#reparse', el).addEventListener('click', (e) => busy(e.currentTarget, async () => {
      await api('/api/resumes/reparse', { method: 'POST' });
      toast('Reading your resumes…');
    }));
    // Reload when a background upload or resume reading finishes.
    subscribe((s) => {
      if (lastTask && !s.task && !el.hidden) load();
      lastTask = s.task;
    });
  },
  onShow: () => load(),
};
