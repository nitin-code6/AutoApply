// Questions forms asked that the bot couldn't answer, and the answers it now reuses automatically.
import { api, busy, toast } from '../lib/api.js';
import { $, $$, esc, timeAgo } from '../lib/dom.js';

let el;

let savedQuery = '';
let last = { open: [], saved: [] };

function render(q) {
  last = q;
  const open = $('#open', el);
  $('#open-count', el).innerHTML = q.open.length ? `<span class="q-paused">${q.open.length} waiting · jobs paused</span>` : '';
  open.innerHTML = q.open.length ? '' : '<div class="q-none">No questions waiting. New ones from job forms appear here.</div>';
  for (const item of q.open) {
    const div = document.createElement('div');
    div.className = 'q-item';
    const co = (item.company || '?').trim();
    div.innerHTML = `<div class="q-from"><span class="co-tile sm" aria-hidden="true">${esc(co.charAt(0).toUpperCase())}</span>${esc(item.company || 'A company')} · asked ${timeAgo(item.created_at)}</div>
      <b class="q-text">${esc(item.question)}</b>
      ${item.options.length ? `<div class="q-opts">${item.options.map((o) => `<button type="button" class="q-opt" data-opt>${esc(o)}</button>`).join('')}</div>` : ''}
      <div class="q-row"><input data-ans placeholder="Your answer">
        <button class="btn btn-ghost" data-skip title="Don't answer or save this; jobs that need it are skipped">Skip</button>
        <button class="btn btn-primary" data-save>Save and continue</button></div>`;
    $$('[data-opt]', div).forEach((b) => b.addEventListener('click', () => {
      $('[data-ans]', div).value = b.textContent;
      $$('[data-opt]', div).forEach((x) => x.classList.toggle('on', x === b));
    }));
    $('[data-save]', div).addEventListener('click', (e) => save(item.question, $('[data-ans]', div).value, e.currentTarget));
    $('[data-skip]', div).addEventListener('click', (e) => busy(e.currentTarget, async () => {
      const res = await api(`/api/questions/${item.id}`, { method: 'DELETE' });
      render(res);
      toast(res.jobs_skipped ? `Skipped. ${res.jobs_skipped} job(s) that need it won't be applied to.` : 'Skipped. Nothing was saved.');
    }));
    open.appendChild(div);
  }
  drawSaved();
}

// Saved answers: each with how often it was used; Edit opens the answer in place.
function drawSaved() {
  const q = last;
  const uses = q.saved.reduce((n, a) => n + (a.uses || 0), 0);
  $('#saved-count', el).textContent = q.saved.length ? `${q.saved.length} · used ${uses} ${uses === 1 ? 'time' : 'times'}` : '';
  const t = savedQuery.toLowerCase();
  const rows = q.saved.filter((a) => !t || `${a.question} ${a.answer}`.toLowerCase().includes(t));
  $('#saved', el).innerHTML = rows.length
    ? rows.map((a) => `<div class="ans-row" data-id="${a.id}">
        <div class="ans-q"><b>${esc(a.question)}</b><span>used ${a.uses} ${a.uses === 1 ? 'time' : 'times'}</span></div>
        <span class="ans-a" title="${esc(a.answer)}">${esc(a.answer)}</span>
        <button class="btn btn-sm btn-ghost" data-open-edit>Edit</button>
        <div class="ans-edit" hidden><input data-edit value="${esc(a.answer)}"><button class="btn btn-sm btn-primary" data-upd>Save</button>
          <button class="btn btn-sm btn-ghost" data-del>Delete</button></div></div>`).join('')
    : `<div class="q-none">${t ? 'No saved answer matches.' : 'No saved answers yet. They appear here as you answer questions.'}</div>`;
  $$('#saved .ans-row', el).forEach((row) => {
    const a = q.saved.find((x) => String(x.id) === row.dataset.id);
    $('[data-open-edit]', row).addEventListener('click', () => { const ed = $('.ans-edit', row); ed.hidden = !ed.hidden; if (!ed.hidden) $('[data-edit]', row).focus(); });
    $('[data-upd]', row).addEventListener('click', (e) => save(a.question, $('[data-edit]', row).value, e.currentTarget));
    $('[data-del]', row).addEventListener('click', (e) => busy(e.currentTarget, async () => {
      render(await api(`/api/answers/${a.id}`, { method: 'DELETE' }));
      toast('Deleted');
    }));
  });
}

async function save(question, answer, btn) {
  return busy(btn, async () => {
    if (!answer.trim()) throw new Error('Type an answer first');
    const res = await api('/api/answers', { json: { question, answer } });
    render(res);
    toast(res.profile_filled?.length ? `Saved, and added to your profile: ${res.profile_filled.join(', ')}` : 'Saved. It will be filled in automatically from now on.');
    return true;
  });
}

async function load() {
  try { render(await api('/api/questions')); } catch (e) { toast(e.message, { error: true }); }
}

export default {
  id: 'questions',
  title: 'Questions',
  icon: 'question',
  mount(root) {
    el = root;
    el.innerHTML = `
      <div class="q-grid">
        <section class="card q-wait">
          <div class="card-head"><div><h2>Waiting for you</h2>
            <p class="sub">Questions a form asked that are not in your profile. "Why do you want to join us?" is written by the AI, so it never lands here.</p></div>
            <span id="open-count"></span></div>
          <div id="open"></div>
        </section>
        <section class="card q-saved">
          <div class="card-head"><h2>Saved answers</h2><span class="muted" id="saved-count"></span></div>
          <input type="search" id="saved-q" placeholder="Search saved answers" aria-label="Search saved answers" autocomplete="off">
          <div id="saved"></div>
          <details class="q-add"><summary>Add your own answer</summary>
            <input id="new-q" placeholder="Question, e.g. Are you willing to work night shifts?">
            <div class="q-row"><input id="new-a" placeholder="Answer"><button class="btn" id="add">Add</button></div>
          </details>
        </section>
      </div>`;
    $('#saved-q', el).addEventListener('input', (e) => { savedQuery = e.target.value.trim(); drawSaved(); });
    $('#add', el).addEventListener('click', async (e) => {
      if (await save($('#new-q', el).value, $('#new-a', el).value, e.currentTarget)) $('#new-q', el).value = $('#new-a', el).value = '';
    });
  },
  onOpen() { savedQuery = ''; const q = $('#saved-q', el); if (q) q.value = ''; const add = el.querySelector('.q-add'); if (add) add.open = false; },
  onShow: load,
  onState(s) {
    if (!el.hidden && s.open_questions !== this._last) { this._last = s.open_questions; load(); }
  },
};
