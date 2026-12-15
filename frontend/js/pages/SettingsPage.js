// Settings: the few choices that matter up front (how much to apply, when, recruiter emails); everything else
// is folded away under Advanced. Submitting is always automatic.
import { api, busy, toast } from '../lib/api.js';
import { sectionNav } from '../components/SectionNav.js';
import { $, $$, esc } from '../lib/dom.js';
import { getState, refresh } from '../lib/store.js';
import { trackUnsaved } from '../lib/unsaved.js';
import { bindSteppers, field, stepper, toggle } from '../components/controls.js';
import { bindTimePicker, timePicker } from '../components/TimePicker.js';

let times, el, settings;

const num = (id, min, max) => `<input id="${id}" type="number" min="${min}" ${max ? `max="${max}"` : ''}>`;

const row = (title, help, control) => `<div class="setrow"><div><b>${title}</b>${help ? `<p>${help}</p>` : ''}</div><div class="setrow-ctl">${control}</div></div>`;

const template = () => `
  <section class="card settings-card">
    <div class="card-head"><h2>Applying</h2></div>
    ${row('Apply automatically', 'On: every run searches, then the extension applies to the best Easy Apply jobs. Off: runs only search, and the jobs wait on the Jobs page for you to apply or remove', toggle('s-auto-apply', '', true))}
    ${row('Skip unpaid jobs', 'Leaves out jobs and internships whose post says unpaid, no stipend or equity only, also when only the first months are unpaid. They are under Not a match on Jobs, where Apply anyway puts one back', toggle('s-skip-unpaid', '', true))}
    ${row('Jobs per day', 'Easy Apply applications by the bot, across all resumes', stepper('s-cap', 10, { min: 1, max: 100 }))}
    ${row('Minimum match score', 'Jobs below this are left out', '<div class="range-row"><input id="s-score" type="range" min="0" max="100" step="1"><output id="s-score-out">65</output></div>')}
    ${row('Company-site jobs per Easy Apply', 'Good company-site matches listed for you to apply yourself; 0 = no limit', num('s-site-ratio', 0, 10))}
    ${row('Remove jobs not applied to after', 'Days after a job is found. They move to Removed, from where you can bring one back; applied jobs never move. 0 = never', `<div class="row"><input id="s-stale" type="number" min="0" max="90" style="width:90px"><span class="muted">days</span></div>`)}
  </section>
  <section class="card settings-card">
    <div class="card-head"><h2>Daily schedule</h2></div>
    ${row('Run every day', 'Searches at these times, even with this site closed', toggle('s-sched', '', false))}
    ${row('Times', 'The extension applies right after each search', timePicker('s-times'))}
    ${row('Check for new jobs every hour', 'From 8:00 to 22:00, a small search for jobs posted since the last check, so you apply soon after they appear. It uses more of your free AI limit', toggle('s-hourly', '', true))}
    <div class="setrow autostart" id="autostart" data-no-dirty hidden>
      <div><b>Start with Windows</b><p>Runs AutoApply in the background when you sign in to this PC.</p></div>
      <div class="setrow-ctl">${toggle('s-autostart', '', false)}</div>
    </div>
  </section>
  <section class="card settings-card">
    <div class="card-head"><h2>Recruiter emails</h2></div>
    ${row('Email recruiters', 'After applying, AutoApply finds the recruiter and sends a short note with your resume. It never guesses addresses.', toggle('s-out', '', true))}
    ${row('Emails per day', 'Above about 20 a day, a personal Gmail account sending to people it has never written to is more likely to land in spam', num('s-outcap', 1, 50))}
    ${row('Follow up after (days)', 'One reminder if nobody answered; 0 = never. Needs reply detection.', num('s-follow', 0, 30))}
  </section>

  <details class="card advanced">
    <summary><div><h2>AI models and advanced</h2><p class="sub">AI models, search size, pacing and contact sources. The defaults work for most people.</p></div></summary>
    <div class="advanced-body">
      <h3>Search and pacing</h3>
      <div class="grid">
        ${field('New jobs to look at per run', num('s-new', 5, 200))}
        ${field('Pause between applications', '<input id="s-delay" placeholder="30-90">', 'seconds, random')}
        ${field('Retries per job', num('s-retries', 1, 5))}
        ${field('Max steps per application', num('s-steps', 10, 80))}
      </div>
      <h3>Finding recruiters</h3>
      <div class="grid">
        <label class="check"><input type="checkbox" id="s-ch-wa"> Prepare a WhatsApp message when a phone number is found</label>
        <label class="check"><input type="checkbox" id="s-site"> Search the company website</label>
        <label class="check"><input type="checkbox" id="s-posts"> Search recent LinkedIn hiring posts (in your Chrome, after applying)</label>
        <label class="check"><input type="checkbox" id="s-hunter"> Use Hunter.io when nothing free was found</label>
        ${field('Use Hunter only from score', num('s-hmin', 0, 100), 'saves monthly credits')}
      </div>
      <h3>AI models and free-tier limits</h3>
      <div class="grid">
        ${field('Model for filling forms', '<input id="s-agent">')}
        ${field('Model for scoring jobs', '<input id="s-scoring">')}
      </div>
      <div class="table-wrap" style="margin-top:12px"><table class="tbl"><thead><tr><th>Model</th><th>Per minute</th><th>Per day</th><th></th></tr></thead>
        <tbody id="limits"></tbody></table></div>
      <button class="btn btn-sm" data-edit id="add-limit" style="margin-top:8px">+ Add model</button>
    </div>
  </details>
  <section class="card danger-zone" data-no-dirty>
    <div class="card-head"><h2>Danger zone</h2></div>
    <div class="setrow"><div><b>Remove all jobs not applied to</b><p id="dz-jobs-text">Jobs waiting in your lists leave them. Applications already sent stay.</p></div>
      <div class="setrow-ctl"><button class="btn btn-danger-outline" id="dz-jobs">Remove jobs</button></div></div>
    <div class="setrow" id="dz-account-row"><div><b>Delete account</b><p>Your resumes, jobs, keys and history are deleted for good. Type your email to confirm.</p></div>
      <div class="setrow-ctl"><button class="btn btn-danger" id="dz-account">Delete account</button></div></div>
  </section>
  <div class="sticky-actions"><button class="btn btn-primary" id="save">Save settings</button></div>`;

function drawLimits() {
  const limits = (settings.llm.limits ||= {});
  $('#limits', el).innerHTML = Object.entries(limits).map(([m, l]) => `<tr>
    <td><input data-m value="${esc(m)}"></td><td><input data-rpm type="number" min="1" value="${l.rpm}" style="width:90px"></td>
    <td><input data-rpd type="number" min="1" value="${l.rpd}" style="width:100px"></td>
    <td><button class="btn btn-sm btn-ghost" data-edit data-rm="${esc(m)}">Remove</button></td></tr>`).join('');
  $$('[data-rm]', el).forEach((b) => b.addEventListener('click', () => { readLimits(); delete settings.llm.limits[b.dataset.rm]; drawLimits(); }));
}

function readLimits() {
  const limits = {};
  $$('#limits tr', el).forEach((tr) => {
    const m = $('[data-m]', tr).value.trim();
    if (m) limits[m] = { rpm: parseInt($('[data-rpm]', tr).value) || 1, rpd: parseInt($('[data-rpd]', tr).value) || 1 };
  });
  settings.llm.limits = limits;
}

async function loadAutostart() {
  const box = $('#autostart', el);
  const user = getState()?.user;
  if (user && !user.is_owner) { box.hidden = true; return; }  // starting with this PC is the owner's choice only: never ask
  try {
    const s = await api('/api/system/autostart');
    box.hidden = !s.supported;
    $('#s-autostart', el).checked = s.enabled;
  } catch {
    box.hidden = true;  // only the owner of this PC can change it
  }
}

let unsaved;

async function load() {
  loadAutostart();
  if (unsaved.isDirty()) return;  // coming back to the page keeps the edits you have not saved
  try {
    settings = await api('/api/settings');
    settings.llm ||= {};
    settings.schedule ||= { enabled: false, times: [], mode: 'run' };
    $('#s-cap', el).value = settings.daily_application_cap;
    $('#s-score', el).value = settings.min_match_score;
    $('#s-score-out', el).textContent = settings.min_match_score;
    $('#s-site-ratio', el).value = settings.site_jobs_per_easy ?? 3;
    $('#s-auto-apply', el).checked = settings.auto_apply !== false;
    $('#s-skip-unpaid', el).checked = settings.skip_unpaid !== false;
    $('#s-stale', el).value = settings.remove_after_days ?? 7;
    $('#s-sched', el).checked = !!settings.schedule.enabled;
    times.set(settings.schedule.times);
    $('#s-hourly', el).checked = settings.hourly_check !== false;
    const o = settings.outreach || { enabled: true, daily_cap: 10, channels: ['email', 'whatsapp'], company_website: true };
    $('#s-out', el).checked = o.enabled !== false;
    $('#s-outcap', el).value = o.daily_cap ?? 10;
    $('#s-follow', el).value = o.follow_up_days ?? 6;

    $('#s-new', el).value = settings.max_new_jobs_per_run;
    $('#s-delay', el).value = (settings.delay_between_applications_seconds || [30, 90]).join('-');
    $('#s-retries', el).value = settings.max_retries_per_job;
    $('#s-steps', el).value = settings.agent_max_steps;
    $('#s-ch-wa', el).checked = (o.channels || []).includes('whatsapp');
    $('#s-site', el).checked = o.company_website !== false;
    $('#s-posts', el).checked = o.post_search !== false;
    $('#s-hunter', el).checked = o.hunter !== false;
    $('#s-hmin', el).value = o.hunter_min_score ?? 80;
    $('#s-agent', el).value = settings.llm.agent_model || '';
    $('#s-scoring', el).value = settings.llm.scoring_model || '';
    drawLimits();
  } catch (e) {
    toast(e.message, { error: true });
  }
}

async function save(btn) {
  await busy(btn, async () => {
    const int = (id) => parseInt($(id, el).value);
    const delay = $('#s-delay', el).value.split('-').map((x) => parseInt(x));
    Object.assign(settings, {
      daily_application_cap: int('#s-cap'), min_match_score: int('#s-score'), max_new_jobs_per_run: int('#s-new'),
      site_jobs_per_easy: Math.max(0, int('#s-site-ratio') || 0),
      auto_apply: $('#s-auto-apply', el).checked,
      skip_unpaid: $('#s-skip-unpaid', el).checked,
      hourly_check: $('#s-hourly', el).checked,
      remove_after_days: Math.min(90, Math.max(0, int('#s-stale') || 0)),
      delay_between_applications_seconds: [delay[0] || 30, delay[1] || delay[0] || 90],
      max_retries_per_job: int('#s-retries'), agent_max_steps: int('#s-steps'),
      review_before_submit: false, easy_apply_only: true,
    });
    settings.schedule = {
      ...settings.schedule, enabled: $('#s-sched', el).checked,
      times: times.get(),
    };
    settings.outreach = {
      ...(settings.outreach || {}), enabled: $('#s-out', el).checked, daily_cap: int('#s-outcap') || 10,
      company_website: $('#s-site', el).checked, post_search: $('#s-posts', el).checked,
      hunter: $('#s-hunter', el).checked, hunter_min_score: int('#s-hmin') || 80,
      follow_up_days: Number.isNaN(int('#s-follow')) ? 6 : int('#s-follow'),
      channels: ['email', ...[['#s-ch-wa', 'whatsapp']].filter(([id]) => $(id, el).checked).map(([, c]) => c)],
    };
    settings.llm.agent_model = $('#s-agent', el).value.trim();
    settings.llm.scoring_model = $('#s-scoring', el).value.trim();
    readLimits();
    settings = await api('/api/settings', { json: settings, method: 'PUT' });
    unsaved.clean();
    toast('Settings saved');
    refresh();
  });
}

// Danger zone: remove every job not applied to (with the count first), and delete your own account.
const REMOVABLE_KINDS = ['easy', 'site'];
function bindDanger() {
  $('#dz-jobs', el).addEventListener('click', (e) => busy(e.currentTarget, async () => {
    const lists = await Promise.all(REMOVABLE_KINDS.map((k) => api(`/api/jobs?kind=${k}&limit=1000`)));
    const ids = [...new Set(lists.flat().filter((j) => j.status !== 'applied' && j.status !== 'removed').map((j) => j.job_id))];
    if (!ids.length) { toast('There are no jobs to remove.'); return; }
    if (!window.confirm(`Remove ${ids.length} jobs not applied to from your lists? Applications already sent stay. You can restore them from Jobs, Show: Removed.`)) return;
    const r = await api('/api/jobs/remove', { json: { ids } });
    toast(`Removed ${r.removed ?? ids.length} jobs. Restore them from Jobs, Show: Removed.`);
    refresh();
  }));
  $('#dz-account', el).addEventListener('click', (e) => {
    const me = getState()?.user;
    const typed = window.prompt(`This deletes your AutoApply account and everything in it, for good.\n\nType your email (${me?.email || ''}) to confirm:`);
    if (typed == null) return;
    busy(e.currentTarget, async () => {
      await api('/api/auth/delete-account', { json: { email: typed } });
      location.assign('/');
    });
  });
}

export default {
  id: 'settings',
  title: 'Settings',
  icon: 'settings',
  mount(root) {
    el = root;
    el.innerHTML = template();
    unsaved = trackUnsaved(el, () => load());
    times = bindTimePicker($('#s-times', el));
    sectionNav(el, '.settings-card h2, details h2, .danger-zone h2').refresh();
    el.querySelectorAll('[data-step]').forEach((b) => { b.dataset.edit = ''; });  // + and - are edits to save
    bindSteppers(el, () => {});
    $('#s-score', el).addEventListener('input', (e) => { $('#s-score-out', el).textContent = e.target.value; });
    bindDanger();
    $('#add-limit', el).addEventListener('click', () => { readLimits(); settings.llm.limits['model-name'] = { rpm: 5, rpd: 100 }; drawLimits(); });
    $('#save', el).addEventListener('click', (e) => save(e.currentTarget));
    $('#s-autostart', el).addEventListener('change', async (e) => {
      const on = e.target.checked;
      try {
        await api('/api/system/autostart', { json: { enabled: on } });
        toast(on ? 'AutoApply will start in the background when you sign in to Windows.' : 'AutoApply will no longer start with Windows.');
      } catch (err) {
        e.target.checked = !on;
        toast(err.message, { error: true });
      }
    });
  },
  onShow() {
    load();
    $('#dz-account-row', el).hidden = !!getState()?.user?.is_owner;  // the owner's account is never deleted here
  },
};
