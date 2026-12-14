// Every job the bot kept, in two tabs: Easy Apply (the bot applies) and Apply yourself (company-site jobs,
// with the link, the best resume and ready-to-paste answers).
import { api, busy, toast } from '../lib/api.js';
import { $, $$, esc, timeAgo } from '../lib/dom.js';
import { icons } from '../components/icons.js';
import { pager } from '../components/Pager.js';
import { refresh } from '../lib/store.js';

const TABS = {
  easy: { note: 'The extension applies to these, up to your daily limit. Or open one and apply yourself.',
    filters: [['', 'All'], ['scored', 'Bot will apply'], ['needs_answer', 'Needs your answer'],
      ['needs_human', 'Needed help'], ['failed', 'Failed'], ['skipped', 'Skipped'], ['filtered', 'Not a match'], ['removed', 'Removed']] },
  site: { note: 'Good matches on company sites, still to apply to. Open and apply counts one as applied; it then moves to Applied.',
    filters: [['', 'All still to do'], ['manual', 'To apply'], ['reserve', 'More matches'], ['skipped', 'Skipped'], ['filtered', 'Not a match'],
      ['removed', 'Removed']] },
  applied: { note: 'Every application sent, newest first: by the bot (Easy Apply) and by you. Find recruiter emails the hiring team.',
    filters: [['', 'All'], ['bot', 'By the bot'], ['you', 'By you']] },
};
const LABEL = { scored: 'Bot will apply', manual: 'To apply', reserve: 'More match', needs_answer: 'Needs your answer',
  needs_human: 'Needed help', failed: 'Failed', skipped: 'Skipped', filtered: 'Not a match', removed: 'Removed', given_up: 'Gave up' };
const FILTERED_NOTE = 'Jobs left out: a score below your minimum (Settings), an unpaid job, or a title, company, place or years rule. '
  + 'Notes says why; click a score for the full explanation. Apply anyway puts one back.';
const REMOVED_NOTE = 'Jobs you removed. They stay off every list and later searches never add them again. Restore puts one back.';
// Jobs that can be removed (matches REMOVABLE in backend/jobbot/core/db.py): never an application already sent.
const REMOVABLE = ['scored', 'manual', 'reserve', 'needs_answer', 'needs_human', 'failed', 'skipped', 'filtered', 'given_up'];
const picked = new Set();  // job ids ticked for Remove; kept across pages of the same list
const statusLabel = (j) => (j.status === 'applied' ? (j.applied_by === 'you' ? 'Applied by you' : 'Applied by the bot') : LABEL[j.status] || j.status);
// Sort choices every tab offers after its own order (values match SORTS in backend/jobbot/api/routes/jobs.py).
// Short labels, so they fit at phone width.
const SORT_OPTIONS = [['score', 'Top score'], ['score_low', 'Low score'], ['company', 'Company A-Z']];
let tab = 'easy';
let autoApply = true;  // Settings > Apply automatically
const EASY_OFF_NOTE = 'Apply automatically is off: open a job and apply on LinkedIn, then Mark as applied; or Let the bot apply on one job. Remove the ones you do not want.';
let shown = {};  // job id -> status as listed, so Skip and Mark as applied can be undone
const RETRY = ['failed', 'needs_human', 'skipped', 'needs_answer'];
let el;
let listed = [], listedQ = '';  // every job the list shows; the pager draws one page of them
const pages = pager('jobs', draw);

// The note on a row: for an application sent, why it matched; otherwise what went wrong, or why it matched
const note = (j) => (j.status === 'applied' ? j.reason || '' : j.error || j.reason || '');

// Resume_SDE.docx -> SDE
const shortResume = (name) => (name || '').replace(/\.(docx|pdf)$/i, '').replace(/^resume[\s_-]*/i, '').replace(/[_-]+/g, ' ') || name || '';

// Close any open "more" menu when clicking elsewhere.
document.addEventListener('click', (e) => {
  const picked = e.target.closest('.dd-menu');  // a menu item was chosen: close its menu too
  document.querySelectorAll('details.dd[open]').forEach((d) => { if (!d.contains(e.target) || picked) d.open = false; });
});

// "Find recruiter" (or "Recruiter emailed" once done) for jobs you apply to yourself.
export const recruiterButton = (j) => (j.emailed
  ? '<span class="state state-ok" title="Your note and resume were sent to the recruiter">Recruiter emailed</span>'
  : `<button class="btn btn-sm" data-find="${esc(j.job_id)}" title="Find the recruiter's contact and email them your resume">Find recruiter</button>`);

// One main button per row; everything else sits in the "more" menu next to it.
function actions(j) {
  const id = esc(j.job_id);
  let main = '';
  const more = [];
  if (j.status === 'manual') {
    main = `${recruiterButton(j)}<a class="btn btn-sm btn-primary" target="_blank" rel="noopener" href="${esc(j.external_url || j.url)}"
      data-open-apply="${id}" title="Opens the job; it counts as applied (Undo if you did not apply)">Open and apply</a>`;
    more.push(`<button data-prepare="${id}">${j.prepared ? 'Show prepared answers' : 'Prepare answers'}</button>`,
      `<button data-done="${id}">Mark as applied</button>`);
    if (j.apply_type === 'easy') more.push(`<button data-botapply="${id}">Let the bot apply</button>`);
  } else if (j.status === 'reserve') {
    main = `<button class="btn btn-sm btn-primary" data-list="${id}">Add to my list</button>`;
    more.push(`<a href="${esc(j.external_url || j.url)}" target="_blank" rel="noopener">Open the job</a>`);
  } else if (j.status === 'scored' && j.apply_type === 'easy') {
    // Opening it never starts the bot: you apply on LinkedIn yourself, then mark it as applied.
    main = `${recruiterButton(j)}<a class="btn btn-sm btn-primary" target="_blank" rel="noopener" href="${esc(j.url)}">Open and apply</a>`;
    more.push(`<button data-now="${id}">Let the bot apply next</button>`, `<button data-done="${id}">Mark as applied</button>`,
      `<button data-skip="${id}">Skip this job</button>`);
  } else if (j.status === 'filtered') {
    main = j.apply_type === 'easy' ? `<button class="btn btn-sm" data-botapply="${id}">Apply anyway</button>`
      : `<button class="btn btn-sm" data-list="${id}">Apply anyway</button>`;
  } else if (RETRY.includes(j.status)) {
    main = `<button class="btn btn-sm" data-retry="${id}">Retry</button>`;
  } else if (j.status === 'applied') {
    main = recruiterButton(j);
  } else if (j.status === 'removed') {
    main = `<button class="btn btn-sm" data-restore="${id}">Restore</button>`;
  }
  more.push(`<a href="${esc(j.url)}" target="_blank" rel="noopener">Open on LinkedIn</a>`);
  if (REMOVABLE.includes(j.status)) more.push(`<button class="dd-danger" data-remove="${id}">Remove</button>`);
  return `<div class="row-actions">${main}
    <details class="dd"><summary class="btn btn-sm btn-ghost dd-toggle" aria-label="More actions">${icons.more}</summary>
      <div class="dd-menu">${more.join('')}</div></details></div>`;
}

function answersBlock(a) {
  const copy = (t) => `<button class="btn btn-sm btn-ghost" data-copy="${esc(t)}">${icons.copy} Copy</button>`;
  return `<div class="card" style="margin:8px 0 0;box-shadow:none">
    <div class="row"><b>Why this company / role</b><span class="spacer"></span>${copy(a.why_company || '')}</div>
    <p style="white-space:pre-wrap">${esc(a.why_company || '')}</p>
    <div class="row"><b>Cover note</b><span class="spacer"></span>${copy(a.cover_note || '')}</div>
    <p style="white-space:pre-wrap">${esc(a.cover_note || '')}</p>
    ${(a.key_points || []).length ? `<b>Points to mention</b><ul>${a.key_points.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
    ${(a.watch_out || []).length ? `<b>Requirements you may not meet</b><ul>${a.watch_out.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
  </div>`;
}

function setTab(name, reload = true) {
  tab = name;
  $$('[data-tab]', el).forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  $('#filter', el).innerHTML = TABS[name].filters.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
  $('#tab-note', el).textContent = TABS[name].note;
  // Sort: the tab's own order first (Easy Apply: the order the bot applies in; the others: newest first).
  $('#sort', el).innerHTML = (name === 'easy' ? [['', 'Bot order'], ['newest', 'Newest']]
    : [['', 'Newest']]).concat(SORT_OPTIONS).map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
  // The company search stays as typed when you switch tabs, so you can see a company's jobs in each tab.
  if (reload) load();
}

let loading = 0;

async function load() {
  const mine = ++loading;
  const filter = $('#filter', el).value;
  $('#tab-note', el).textContent = filter === 'filtered' ? FILTERED_NOTE : filter === 'removed' ? REMOVED_NOTE
    : tab === 'easy' && !autoApply ? EASY_OFF_NOTE : TABS[tab].note;
  const q = $('#search', el).value.trim();
  const sort = $('#sort', el).value;
  try {
    const rows = await api(`/api/jobs?kind=${tab}&status=${encodeURIComponent($('#filter', el).value)}`
      + (q ? `&q=${encodeURIComponent(q)}` : '') + (sort ? `&sort=${sort}` : ''));
    if (mine !== loading) return;  // a newer request (another tab, filter or search) will fill the list
    shown = Object.fromEntries(rows.map((j) => [j.job_id, j.status]));
    $('#count', el).textContent = `${rows.length} ${rows.length === 1 ? 'job' : 'jobs'}${q ? ` matching "${q}"` : ''}`;
    listed = rows;
    listedQ = q;
    picked.clear();  // a new list: nothing ticked
    draw();
  } catch (e) {
    toast(e.message, { error: true });
  }
}

// One page of the listed jobs.
function draw() {
  const q = listedQ;
  const rows = pages.slice(listed, [tab, $('#filter', el).value, q, $('#sort', el).value].join('|'));
  $('#rows', el).innerHTML = rows.length ? rows.map((j) => `<tr data-row="${esc(j.job_id)}"${picked.has(j.job_id) ? ' class="picked"' : ''}>
    <td class="score-cell">${REMOVABLE.includes(j.status) ? `<input type="checkbox" class="pick" data-pick="${esc(j.job_id)}"
      ${picked.has(j.job_id) ? 'checked' : ''} aria-label="Select ${esc(j.title || 'job')} at ${esc(j.company || '')}">` : ''}</td>
    <td class="title"><div class="co"><span class="co-tile" aria-hidden="true">${esc((j.company || '?').trim().charAt(0).toUpperCase())}</span><div class="co-text">
      <a href="${esc(j.url)}" data-details="${esc(j.job_id)}" title="See details">${esc(j.title || 'Untitled')}</a>
      <div class="row-meta">${esc(j.company)}${j.location ? ` <span class="dot-sep"></span> ${esc(j.location)}` : ''}
        <span class="dot-sep"></span> ${j.apply_type === 'easy' ? 'Easy Apply' : 'Company site'}</div></div></div>
      <div data-answers="${esc(j.job_id)}"></div></td>
    <td class="match-cell"><a href="#" class="score-badge ${j.score >= 80 ? 'high' : j.score >= 65 ? 'mid' : ''}" data-details="${esc(j.job_id)}"
      title="${esc(j.reason ? `Why this score: ${j.reason}` : 'See why')}">${j.score ?? '-'}</a></td>
    <td class="status-cell"><span class="status status-${esc(j.status)}">${esc(statusLabel(j))}</span>
      <div class="row-meta">${timeAgo(j.applied_at || j.created_at)}</div>
      ${j.resume ? `<div class="resume-inline">${resumeChip(j.resume)}</div>` : ''}</td>
    <td class="resume-col">${j.resume ? resumeChip(j.resume) : '<span class="muted">-</span>'}</td>
    <td class="note-col"><div class="note-cell" title="${esc(note(j))}">${esc(note(j))}</div></td>
    <td>${actions(j)}</td></tr>`).join('')
    : `<tr><td colspan="7" class="empty">${q ? `No jobs here with a company, title or city matching "${esc(q)}".`
      : tab === 'applied' ? 'Nothing applied yet. Every application, by the bot or by you, appears here.'
      : $('#filter', el).value === 'removed' ? 'No removed jobs here.'
      : 'No jobs here yet. Press Find more jobs to search LinkedIn.'}</td></tr>`;
  bind(rows);
  pickBar();
}

// The resume a job is applied with: a chip that downloads it.
const resumeChip = (name) => `<a class="chip nowrap resume-chip" href="/api/resumes/${encodeURIComponent(name)}/file" data-view-resume="${esc(name)}"
  title="Apply with ${esc(name)} (click to read it; Download is inside)">${icons.resume || ''}<span class="chip-text">${esc(shortResume(name))}</span></a>`;

// The jobs on the list that can be removed (every page), and on the page shown.
const removable = (rows) => rows.filter((j) => REMOVABLE.includes(j.status)).map((j) => j.job_id);

// The bar over the list while jobs are ticked: how many, "Select all N", Remove and Clear.
function pickBar() {
  const all = removable(listed);
  const onPage = removable(pages.slice(listed, [tab, $('#filter', el).value, listedQ, $('#sort', el).value].join('|')));
  const head = $('#pick-page', el);
  head.hidden = !onPage.length;
  head.checked = onPage.length > 0 && onPage.every((id) => picked.has(id));
  head.indeterminate = !head.checked && onPage.some((id) => picked.has(id));
  const bar = $('#pick-bar', el);
  bar.hidden = !picked.size;
  if (!picked.size) return;
  $('#pick-count', el).textContent = `${picked.size} selected`;
  const rest = $('#pick-all', el);
  rest.hidden = picked.size >= all.length;
  rest.textContent = `Select all ${all.length}`;
}

// Removes jobs from the lists, with Undo; the tab numbers and badges update at once.
async function removeJobs(ids, btn) {
  await busy(btn, async () => {
    const r = await api('/api/jobs/remove', { json: { ids } });
    const n = r.removed;
    toast(`Removed ${n} ${n === 1 ? 'job' : 'jobs'}`, { action: { label: 'Undo', run: () => busy(null, async () => {
      await api('/api/jobs/restore', { json: { ids } });
      toast('Undone');
      load();
      refresh();
    }) } });
    load();
    refresh();
  });
}

function bind(rows) {
  // Long notes show two lines; "Show more" expands them in place.
  $$('.note-cell', el).forEach((n) => {
    if (n.scrollHeight <= n.clientHeight + 1) return;
    const more = document.createElement('button');
    more.className = 'link note-more';
    more.textContent = 'Show more';
    more.addEventListener('click', () => {
      const open = n.classList.toggle('expanded');
      more.textContent = open ? 'Show less' : 'Show more';
    });
    n.after(more);
  });
  const on = (attr, fn) => $$(`[data-${attr}]`, el).forEach((b) => b.addEventListener('click', () => fn(b.dataset[attr], b)));
  $$('[data-pick]', el).forEach((c) => c.addEventListener('change', () => {
    if (c.checked) picked.add(c.dataset.pick); else picked.delete(c.dataset.pick);
    c.closest('tr').classList.toggle('picked', c.checked);
    pickBar();
  }));
  on('remove', (id, b) => removeJobs([id], b));
  on('restore', (id, b) => busy(b, async () => {
    await api('/api/jobs/restore', { json: { ids: [id] } });
    toast('Restored to its list');
    load();
    refresh();
  }));
  on('retry', (id, b) => setStatus(id, 'scored', b));
  on('skip', (id, b) => setStatus(id, 'skipped', b));
  on('now', (id, b) => busy(b, async () => {
    const r = await api(`/api/jobs/${encodeURIComponent(id)}/apply-next`, { method: 'POST' });
    toast(r.extension ? 'Next in line: the Chrome extension applies to it first'
      : 'Queued first. Connect the Chrome extension on Setup to apply.');
    load();
  }));
  on('done', (id, b) => busy(b, async () => {
    const before = shown[id];
    await api(`/api/jobs/${encodeURIComponent(id)}/done-manually`, { method: 'POST' });
    toast('Marked as applied', { action: undoAction(id, before) });
    load();
  }));
  on('find', (id, b) => findRecruiter(id, b, load));
  $$('[data-open-apply]', el).forEach((a) => a.addEventListener('click', () => markOpened(a.dataset.openApply, load)));
  on('botapply', (id, b) => busy(b, async () => {
    await api(`/api/jobs/${encodeURIComponent(id)}/status`, { json: { status: 'scored' } });
    toast('Moved to the bot: the Chrome extension applies to it with Easy Apply');
    load();
  }));
  on('list', (id, b) => busy(b, async () => {
    await api(`/api/jobs/${encodeURIComponent(id)}/status`, { json: { status: 'manual' } });
    toast('Added to your Apply yourself list');
    load();
  }));
  on('prepare', (id, b) => busy(b, async () => {
    const box = $(`[data-answers="${CSS.escape(id)}"]`, el);
    const label = b.dataset.label ||= b.textContent;
    if (box.innerHTML) { box.innerHTML = ''; b.textContent = label; return; }
    b.textContent = 'Writing…';
    const answers = await api(`/api/jobs/${encodeURIComponent(id)}/prepare`, { method: 'POST' }).finally(() => { b.textContent = label; });
    box.innerHTML = answersBlock(answers);
    b.textContent = 'Hide answers';
    $$('[data-copy]', box).forEach((c) => c.addEventListener('click', () =>
      navigator.clipboard.writeText(c.dataset.copy).then(() => toast('Copied'))));
  }));
}

/** Finds the recruiter for a job and, when an email is found, sends your note and resume from your Gmail.
 *  The button shows each step while it works, then the result; onDone refreshes the list it sits in. */
export async function findRecruiter(id, btn, onDone) {
  const label = btn.textContent;
  const step = document.createElement('span');
  step.className = 'find-step';
  btn.after(step);
  btn.disabled = true;
  btn.textContent = 'Searching…';
  const reset = () => { btn.disabled = false; btn.textContent = label; step.remove(); };
  try {
    await api(`/api/contacts/${encodeURIComponent(id)}/find`, { method: 'POST' });
  } catch (e) {
    reset();
    toast(e.message, { error: true });
    return;
  }
  const url = `/api/contacts/${encodeURIComponent(id)}/find`;
  for (let i = 0; i < 300; i += 1) {  // up to 10 minutes (it may wait for a running search first)
    await new Promise((r) => setTimeout(r, 2000));
    let r;
    try { r = await api(url); } catch { continue; }
    if (r.state === 'running') { step.textContent = r.step || r.message || ''; continue; }
    reset();
    if (r.state === 'done') {
      toast(r.message, { error: !['sent', 'already', 'phone'].includes(r.outcome) });
      if (onDone) onDone();
    }
    return;
  }
  reset();
  toast('Still looking. The result will show on the HR contacts page.');
}

async function setStatus(id, status, btn) {
  await busy(btn, async () => {
    const before = shown[id];
    await api(`/api/jobs/${encodeURIComponent(id)}/status`, { json: { status } });
    toast(status === 'scored' ? 'Queued to apply again' : 'Job skipped', { action: status === 'skipped' ? undoAction(id, before) : null });
    load();
  });
}

// "Undo" puts the job back the way it was listed (onChange refreshes the list it is shown in).
const undoAction = (id, before, onChange = load) => (before ? { label: 'Undo', run: () => busy(null, async () => {
  await api(`/api/jobs/${encodeURIComponent(id)}/undo`, { json: { status: before } });
  toast('Undone');
  onChange();
}) } : null);

/** "Open and apply" on a job you apply to yourself: the company's page opens, and the job counts as applied at
 *  once (Undo puts it back on your list if you did not apply after all). */
export function markOpened(id, onChange) {
  api(`/api/jobs/${encodeURIComponent(id)}/done-manually`, { method: 'POST' })
    .then(() => {
      toast('Marked as applied. Undo if you did not apply.', { action: undoAction(id, 'manual', onChange) });
      onChange();
    })
    .catch((e) => toast(e.message, { error: true }));
}

// Export: the jobs this tab lists (with its filter and search) as a CSV file for a spreadsheet.
function exportCsv() {
  const cols = [['title', 'Job'], ['company', 'Company'], ['location', 'Where'], ['score', 'Match'], ['status', 'Status'],
    ['resume', 'Resume'], ['reason', 'Why it matched'], ['applied_at', 'Applied'], ['url', 'Link']];
  const cell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const csv = [cols.map(([, h]) => cell(h)).join(',')].concat((listed || []).map((j) => cols.map(([k]) => cell(k === 'status' ? statusLabel(j) : j[k])).join(','))).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([`\ufeff${csv}`], { type: 'text/csv' }));
  a.download = `job-bot-${tab}-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  toast(`Exported ${(listed || []).length} jobs`);
}

export default {
  id: 'jobs',
  title: 'Jobs',
  icon: 'jobs',
  mount(root) {
    el = root;
    el.innerHTML = `<section class="card">
      <div class="tabs" role="tablist">
        <button class="tab" role="tab" data-tab="easy">Easy Apply <span class="tab-count" id="easy-count" hidden></span></button>
        <button class="tab" role="tab" data-tab="site">Apply yourself<span class="tab-count" id="site-count" hidden></span></button>
        <button class="tab" role="tab" data-tab="applied">Applied <span class="tab-count" id="bot-count" hidden></span></button>
      </div>
      <div class="card-head"><div class="row"><span class="muted" id="count"></span></div>
        <div class="row jobs-tools"><input type="search" id="search" placeholder="Search company, job title or city"
            aria-label="Search by company, job title or city" autocomplete="off">
          <select id="filter" aria-label="Show"></select>
          <select id="sort" aria-label="Sort by"></select>
          <div class="seg density" role="group" aria-label="Row height"><button type="button" data-density="compact">Compact</button><button type="button" data-density="comfortable">Comfortable</button></div></div></div>
      <p class="sub" id="tab-note" style="margin-bottom:10px"></p>
      <div class="pick-bar" id="pick-bar" role="region" aria-label="Selected jobs" hidden>
        <b id="pick-count"></b><button class="link" id="pick-all"></button>
        <span class="spacer"></span>
        <button class="btn btn-sm" id="pick-clear">Clear</button>
        <button class="btn btn-sm btn-danger" id="pick-remove">Remove</button></div>
      <div class="table-wrap"><table class="tbl tbl-jobs"><thead><tr><th class="score-cell"><input type="checkbox" id="pick-page"
        aria-label="Select every job on this page" hidden></th><th>Job</th><th>Match</th><th>Status</th><th class="resume-col">Resume</th><th>Why it matched</th><th></th></tr></thead>
        <tbody id="rows"></tbody></table></div></section>`;
    $('.table-wrap', el).after(pages.el);
    const actionsBox = el.parentElement?.querySelector('[data-page-actions]');
    if (actionsBox) {
      actionsBox.innerHTML = `<button class="btn" id="jobs-export">${icons.download || ''}Export</button>
        <button class="btn btn-primary" id="jobs-find">${icons.search}Find more jobs</button>`;
      actionsBox.querySelector('#jobs-export').addEventListener('click', exportCsv);
      actionsBox.querySelector('#jobs-find').addEventListener('click', (e) => busy(e.currentTarget, async () => {
        await api('/api/run/start', { json: { mode: 'discover' } });
        toast('Searching LinkedIn in the background. New jobs appear here as they are scored.');
        refresh();
      }));
    }
    $('#pick-page', el).addEventListener('change', (e) => {
      const ids = removable(pages.slice(listed, [tab, $('#filter', el).value, listedQ, $('#sort', el).value].join('|')));
      ids.forEach((id) => (e.target.checked ? picked.add(id) : picked.delete(id)));
      draw();
    });
    $('#pick-all', el).addEventListener('click', () => { removable(listed).forEach((id) => picked.add(id)); draw(); });
    $('#pick-clear', el).addEventListener('click', () => { picked.clear(); draw(); });
    $('#pick-remove', el).addEventListener('click', (e) => {
      const ids = [...picked];
      if (ids.length > 20 && !window.confirm(`Remove ${ids.length} jobs from your lists? You can undo right after, or restore them from Show: Removed.`)) return;
      removeJobs(ids, e.currentTarget);
    });
    $('#filter', el).addEventListener('change', load);
    $('#sort', el).addEventListener('change', load);
    // Row height: compact fits more jobs on the screen; remembered on this device
    const setDensity = (d) => {
      $('.tbl-jobs', el).classList.toggle('compact', d === 'compact');
      el.querySelectorAll('[data-density]').forEach((b) => b.classList.toggle('on', b.dataset.density === d));
      try { localStorage.setItem('jb-density', d); } catch { /* private window */ }
    };
    el.querySelectorAll('[data-density]').forEach((b) => b.addEventListener('click', () => setDensity(b.dataset.density)));
    let saved = 'comfortable';
    try { saved = localStorage.getItem('jb-density') || saved; } catch { /* private window */ }
    setDensity(saved);
    let typing;  // search a moment after the last key, not on every key
    $('#search', el).addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(load, 250); });
    $$('[data-tab]', el).forEach((b) => b.addEventListener('click', () => setTab(b.dataset.tab)));
    setTab('easy', false);
  },
  onOpen() {
    $('#search', el).value = '';
    picked.clear();
    setTab('easy', false);
  },
  onShow: load,
  onState(s) {
    if (s.auto_apply !== undefined && autoApply !== (s.auto_apply !== false)) {
      autoApply = s.auto_apply !== false;
      if (tab === 'easy' && !['filtered', 'removed'].includes($('#filter', el).value)) $('#tab-note', el).textContent = autoApply ? TABS.easy.note : EASY_OFF_NOTE;
    }
    // Each tab's number is what it lists with its default filter, counted by the server the same way.
    const t = s.job_tabs || {};
    [['easy-count', t.easy], ['site-count', t.site ?? s.manual_jobs], ['bot-count', t.applied]].forEach(([id, n]) => {
      $(`#${id}`, el).hidden = !n;
      $(`#${id}`, el).textContent = n || '';
    });
  },
  // show('manual') opens "Apply yourself" filtered to jobs still to apply to.
  show(filter) {
    const name = filter === 'bot' ? 'applied' : filter === 'manual' ? 'site' : 'easy';
    setTab(name, false);
    $('#filter', el).value = filter;  // "bot": the bot's applications; "manual": jobs still to apply to
    load();
  },
};
