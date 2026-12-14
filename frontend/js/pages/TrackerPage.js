// Application tracker: what happened after each application. Drag a job between columns (or pick its stage
// from the menu on the card) when a recruiter replies, invites you to interview, rejects you or makes an offer.
import { activityChart, bindActivityChart } from '../components/ActivityChart.js';
import { api, busy, toast } from '../lib/api.js';
import { $, $$, esc, timeAgo } from '../lib/dom.js';

const STAGE_LABEL = { applied: 'Applied', replied: 'Replied', interview: 'Interview', offer: 'Offer', rejected: 'Rejected' };
const STAGE_HINT = { applied: 'Waiting for a reply', replied: 'Recruiter got back to you', interview: 'Interview scheduled or done',
  offer: 'Offer received', rejected: 'Not moving forward' };

let el;
let data = { stages: [], jobs: [], by_resume: [], total: {} };
let resumeFilter = '';

const shortResume = (name) => (name || '').replace(/\.(docx|pdf)$/i, '').replace(/^resume[\s_-]*/i, '').replace(/[_-]+/g, ' ') || name || '';

function card(j) {
  return `<article class="track-card" draggable="true" data-id="${esc(j.job_id)}">
    <div class="co"><span class="co-tile" aria-hidden="true">${esc((j.company || '?').trim().charAt(0).toUpperCase())}</span><div class="co-text">
      <a class="track-title" href="${esc(j.url)}" data-details="${esc(j.job_id)}" title="${esc(j.title)}">${esc(j.title)}</a>
      <div class="track-company" title="${esc(j.company)}">${esc(j.company)}</div></div></div>
    <div class="track-when"><span title="${esc(j.applied_at || '')}">Applied ${timeAgo(j.applied_at)}</span>
      ${j.resume ? `<span title="Resume used: ${esc(j.resume)}">· ${esc(shortResume(j.resume))}</span>` : ''}</div>
    ${j.emailed || j.stage_source === 'email' ? `<div class="track-meta">
      ${j.emailed ? '<span class="chip" title="The recruiter was emailed">HR emailed</span>' : ''}
      ${j.stage_source === 'email' ? '<span class="chip chip-email" title="Moved automatically from an email">From email</span>' : ''}
    </div>` : ''}
    <div class="track-actions">
      <select data-stage aria-label="Stage">${data.stages.map((s) => `<option value="${s}" ${s === j.stage ? 'selected' : ''}>${STAGE_LABEL[s]}</option>`).join('')}</select>
      ${j.stage === 'interview' ? `<button class="btn btn-sm" data-details="${esc(j.job_id)}" title="Likely questions, what to revise and a company brief">Interview prep</button>` : ''}
      <button class="btn btn-sm btn-ghost" data-notes title="${j.notes ? 'Show notes' : 'Add a note'}">${j.notes ? 'Notes' : 'Note'}</button>
    </div>
    <textarea class="track-notes" placeholder="Interview date, contact person, next step..." hidden>${esc(j.notes || '')}</textarea>
  </article>`;
}

let view = 'board';
try { view = localStorage.getItem('jb-track-view') || 'board'; } catch { /* private window */ }

// List: the same applications as a table, newest first; the stage can be changed on each row.
function renderList(jobs) {
  const rows = [...jobs].sort((a, b) => (b.applied_at || '').localeCompare(a.applied_at || ''));
  $('#track-list', el).innerHTML = `<div class="table-wrap"><table class="tbl track-tbl"><thead><tr><th>Job</th><th>Stage</th><th>Resume</th><th>Applied</th></tr></thead><tbody>
    ${rows.map((j) => `<tr><td><div class="co"><span class="co-tile" aria-hidden="true">${esc((j.company || '?').trim().charAt(0).toUpperCase())}</span><div class="co-text">
        <a href="${esc(j.url)}" data-details="${esc(j.job_id)}"><b>${esc(j.title)}</b></a><div class="row-meta">${esc(j.company)}</div></div></div></td>
      <td><select data-row-stage="${esc(j.job_id)}" aria-label="Stage">${data.stages.map((st) => `<option value="${st}" ${st === j.stage ? 'selected' : ''}>${STAGE_LABEL[st]}</option>`).join('')}</select></td>
      <td>${j.resume ? `<span class="chip nowrap">${esc(shortResume(j.resume))}</span>` : '<span class="muted">-</span>'}</td>
      <td class="muted">${timeAgo(j.applied_at)}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No applications yet.</td></tr>'}
    </tbody></table></div>`;
  $$('[data-row-stage]', el).forEach((sel) => sel.addEventListener('change', () => moveTo(sel.dataset.rowStage, sel.value)));
}

function renderBoard() {
  const jobs = data.jobs.filter((j) => !resumeFilter || j.resume === resumeFilter);
  $('#board-wrap', el).hidden = view !== 'board';
  $('#track-list', el).hidden = view !== 'list';
  el.parentElement?.querySelectorAll('[data-view]').forEach((b) => b.classList.toggle('on', b.dataset.view === view));
  if (view === 'list') { renderList(jobs); return; }
  $('#board', el).innerHTML = data.stages.map((s) => {
    const list = jobs.filter((j) => j.stage === s);
    return `<section class="track-col" data-stage-col="${s}">
      <header><b>${STAGE_LABEL[s]}</b><span class="track-count">${list.length}</span></header>
      <p class="track-hint">${STAGE_HINT[s]}</p>
      <div class="track-list">${list.map(card).join('') || '<div class="track-empty">No jobs yet</div>'}</div>
    </section>`;
  }).join('');
  bindBoard();
}

function renderDetection() {
  const r = data.replies || {};
  const box = $('#detect', el);
  let status, actions;
  if (!r.enabled) {
    status = `<span class="state state-optional">Off</span>`;
    actions = `<button class="btn btn-primary" data-detect="on" ${r.credentials ? '' : 'disabled'}>Turn on</button>`;
  } else if (!r.can_read) {
    status = `<span class="state state-todo">Waiting for Gmail permission</span>`;
    actions = `<button class="btn btn-primary" data-detect="on">Allow in Google</button><button class="btn btn-ghost" data-detect="off">Turn off</button>`;
  } else {
    status = `<span class="state state-ok">On</span><span class="muted">${r.last_checked ? `Last checked ${timeAgo(r.last_checked)}` : 'First check within a minute'}
      · checks every 2 hours${r.error ? ` · last check failed: ${esc(r.error)}` : ''}</span>`;
    actions = `<button class="btn" data-check>Check now</button><button class="btn btn-ghost" data-detect="off">Turn off</button>`;
  }
  const recent = (r.recent || []).map((x) => `<li><b>${esc(x.company)}</b> <span class="muted">${esc(x.title)}</span>
      <span class="status status-${x.stage === 'rejected' ? 'failed' : 'applied'}">${STAGE_LABEL[x.stage] || esc(x.stage)}</span>
      <span class="recent-sum">${esc(x.summary || '')}</span><span class="muted">${timeAgo(x.received_at)}</span></li>`).join('');
  box.innerHTML = `
    <div class="card-head"><div><h2>Reply detection</h2>
      <p class="sub">Reads only LinkedIn application updates and emails from companies you applied to, then moves the card
        when there is a reply, interview, offer or rejection. Other emails are never opened. You can still move cards yourself.</p></div>
      <div class="row">${actions}</div></div>
    <div class="detect-status">${status}</div>
    ${!r.credentials ? '<p class="sub">Gmail is not set up on this AutoApply yet. Finish the Gmail step on the Setup page first.</p>' : ''}
    ${recent ? `<h3>Recently detected</h3><ul class="recent">${recent}</ul>` : ''}`;
  $$('[data-detect]', box).forEach((b) => b.addEventListener('click', () => busy(b, async () => {
    const on = b.dataset.detect === 'on';
    const res = await api('/api/tracker/replies', { json: { enabled: on } });
    if (res.redirect) { location.assign(res.redirect); return; }
    toast(!on ? 'Reply detection is off.' : res.needs_google
      ? 'A Google window opened. Allow reading email, then come back here.' : 'Reply detection is on.');
    load();
  })));
  const check = $('[data-check]', box);
  if (check) check.addEventListener('click', () => busy(check, async () => {
    await api('/api/tracker/replies/check', { method: 'POST' });
    toast('Checking Gmail for replies. Cards move as soon as it finishes.');
    setTimeout(load, 15000);
  }));
}

function renderStats() {
  const t = data.total;
  $('#track-chart', el).innerHTML = activityChart(data.jobs || []);
  bindActivityChart($('#track-chart', el));
  const stat = (n, label) => `<div class="card kpi"><span class="kpi-l">${label}</span><span class="kpi-v">${n ?? 0}</span></div>`;
  const r = data.replies || {};
  const det = r.enabled && r.can_read ? `On${r.last_checked ? ` · checked ${timeAgo(r.last_checked)}` : ''}` : r.enabled ? 'Waiting for Gmail permission' : 'Off';
  $('#track-stats', el).innerHTML = stat(t.applied, 'Applications') + stat(`${t.reply_rate ?? 0}%`, 'Reply rate') +
    stat(t.interviews, 'Interviews') + stat(t.offers, 'Offers') +
    `<a class="card kpi kpi-link" href="#detect" data-to-detect><span class="kpi-l">Reply detection</span>
      <span class="kpi-state"><span class="tgl ${r.enabled && r.can_read ? 'on' : ''}" aria-hidden="true"></span>${esc(det)}</span></a>`;
  $('[data-to-detect]', el).addEventListener('click', (e) => { e.preventDefault(); $('#detect', el).scrollIntoView({ behavior: 'smooth', block: 'start' }); });
  const rows = data.by_resume.map((r) => `<tr>
      <td><b>${esc(shortResume(r.resume))}</b></td>
      <td class="num" data-label="Applied">${r.applied}</td>
      <td class="num" data-label="Replies">${r.responses}</td>
      <td class="rate-cell" style="min-width:160px" data-label="Reply rate"><div class="rate"><div class="meter"><div style="width:${r.reply_rate}%"></div></div><span>${r.reply_rate}%</span></div></td>
</tr>`).join('');
  $('#track-resumes', el).innerHTML = rows || '<tr><td colspan="4" class="muted">No applications yet.</td></tr>';
  const filter = (el.parentElement || el).querySelector('#track-filter');
  filter.innerHTML = '<option value="">All resumes</option>' +
    data.by_resume.map((r) => `<option value="${esc(r.resume)}" ${r.resume === resumeFilter ? 'selected' : ''}>${esc(shortResume(r.resume))}</option>`).join('');
}

async function save(id, fields) {
  const job = data.jobs.find((j) => j.job_id === id);
  if (!job) return;
  const before = { ...job };
  Object.assign(job, fields);
  try {
    await api(`/api/tracker/${encodeURIComponent(id)}`, { json: { stage: job.stage, notes: job.notes ?? '' } });
  } catch (e) {
    Object.assign(job, before);
    toast(e.message, { error: true });
    renderBoard();
    return;
  }
  if (fields.stage) refreshStats().catch(() => {});  // the move is saved; the numbers catch up on the next load
}

async function refreshStats() {
  const fresh = await api('/api/tracker');
  data.by_resume = fresh.by_resume;
  data.total = fresh.total;
  renderStats();
}

function moveTo(id, stage) {
  const job = data.jobs.find((j) => j.job_id === id);
  if (!job || job.stage === stage) return;
  save(id, { stage });
  renderBoard();
  toast(stage === 'interview' ? 'Moved to Interview. Use Interview prep on the card to get ready.' : `Moved to ${STAGE_LABEL[stage]}`);
}

function bindBoard() {
  $$('.track-card', el).forEach((c) => {
    c.addEventListener('dragstart', (e) => { e.dataTransfer.setData('text/plain', c.dataset.id); c.classList.add('dragging'); });
    c.addEventListener('dragend', () => c.classList.remove('dragging'));
    $('[data-stage]', c).addEventListener('change', (e) => moveTo(c.dataset.id, e.target.value));
    const notes = $('.track-notes', c);
    $('[data-notes]', c).addEventListener('click', () => { notes.hidden = !notes.hidden; if (!notes.hidden) notes.focus(); });
    notes.addEventListener('change', () => save(c.dataset.id, { notes: notes.value }));
  });
  $$('.track-col', el).forEach((col) => {
    col.addEventListener('dragover', (e) => { e.preventDefault(); col.classList.add('over'); });
    col.addEventListener('dragleave', (e) => { if (!col.contains(e.relatedTarget)) col.classList.remove('over'); });
    col.addEventListener('drop', (e) => {
      e.preventDefault();
      col.classList.remove('over');
      moveTo(e.dataTransfer.getData('text/plain'), col.dataset.stageCol);
    });
  });
}

async function load() {
  try {
    data = await api('/api/tracker');
    if (resumeFilter && !data.by_resume.some((r) => r.resume === resumeFilter)) resumeFilter = '';
    renderStats();
    renderDetection();
    renderBoard();
  } catch (e) {
    toast(e.message, { error: true });
  }
}

export default {
  id: 'tracker',
  title: 'Tracker',
  icon: 'tracker',
  mount(root) {
    el = root;
    root.innerHTML = `
      <div class="kpis kpis-5" id="track-stats"></div>
      <section class="card track-board-card">
        <div class="board-wrap" id="board-wrap"><div class="board" id="board"></div></div>
        <div id="track-list" hidden></div>
        <p class="track-tip">Drag a card to another column, or change its stage on the card, when you hear back.</p>
      </section>
      <div class="track-two">
        <section class="card">
          <div class="card-head"><div><h2>Results by resume</h2></div><span class="muted">which one gets replies</span></div>
          <div class="table-wrap"><table class="tbl tbl-resumes">
            <thead><tr><th>Resume</th><th class="num">Applied</th><th class="num">Replies</th><th>Reply rate</th>
              </tr></thead>
            <tbody id="track-resumes"></tbody>
          </table></div>
        </section>
        <section class="card">
          <div class="card-head"><h2>Applications per day</h2><span class="muted">last 30 days</span></div>
          <div id="track-chart"></div>
        </section>
      </div>
      <section class="card" id="detect"></section>`;
    const actions = root.parentElement?.querySelector('[data-page-actions]');
    if (actions) {
      actions.innerHTML = `<div class="seg" role="group" aria-label="View"><button type="button" data-view="board">Board</button><button type="button" data-view="list">List</button></div>
        <select id="track-filter" aria-label="Resume" style="width:auto"></select>`;
      actions.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => {
        view = b.dataset.view;
        try { localStorage.setItem('jb-track-view', view); } catch { /* private window */ }
        renderBoard();
      }));
    } else {
      root.insertAdjacentHTML('afterbegin', '<select id="track-filter" aria-label="Resume" style="width:auto"></select>');
    }
    const filterSel = (root.parentElement || root).querySelector('#track-filter');
    filterSel.addEventListener('change', (e) => { resumeFilter = e.target.value; renderBoard(); });
  },
  onOpen() { resumeFilter = ''; },
  onShow: load,
};
