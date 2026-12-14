// Job details: a side panel with everything about one job. Only the signed-in user's own job is ever loaded, and
// every value is escaped before it is shown.
import { api, busy, toast } from '../lib/api.js';
import { $, esc, timeAgo } from '../lib/dom.js';
import { icons } from './icons.js';

const STATUS = { scored: 'Waiting for the bot', manual: 'To apply yourself', reserve: 'More matches', needs_answer: 'Needs your answer',
  needs_human: 'Needed help', failed: 'Failed', skipped: 'Skipped', filtered: 'Not a match' };
const STAGE = { replied: 'Replied', interview: 'Interview', offer: 'Offer', rejected: 'Rejected' };
const KIND = { email: icons.mail, phone: icons.phone, linkedin: icons.linkedin || icons.external };
let open = null;

const date = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '');
const status = (j) => (j.status === 'applied' ? (j.applied_by === 'you' ? 'Applied by you' : 'Applied by the bot') : STATUS[j.status] || j.status);
const safeUrl = (u) => (/^https?:\/\//i.test(u || '') ? u : '');
const contactHref = (c) => (c.kind === 'email' ? `mailto:${c.value}` : c.kind === 'phone' ? `tel:${c.value.replace(/[^\d+]/g, '')}` : safeUrl(c.value));

// "Send mail": the same note and resume the bot sends, to an email you pick from those found for the job.
export const sendMailButton = (c) => `<button class="btn btn-sm" data-sendmail="${esc(c.value)}" ${c.auto_send === 0 ? 'data-unverified="1"' : ''}
  title="Email ${esc(c.value)} a short note with this job's resume attached">${icons.mail} Send mail</button>`;

/** Sends the note to one found email of a job; onDone refreshes whatever shows it. */
export async function sendMail(jobId, btn, onDone) {
  const to = btn.dataset.sendmail;
  if (btn.dataset.unverified && !window.confirm(`${to} was not verified, so it may not reach anyone. Send anyway?`)) return;
  const label = btn.innerHTML;
  btn.textContent = 'Sending…';
  await busy(btn, async () => {
    const r = await api(`/api/contacts/${encodeURIComponent(jobId)}/email`, { json: { to } });
    toast(r.message, { error: !['sent', 'already'].includes(r.outcome) });
    if (onDone) onDone();
  });
  btn.innerHTML = label;
}

const list = (title, items) => (Array.isArray(items) && items.length
  ? `<h4 class="jd-sub">${title}</h4><ul class="jd-list">${items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '');

// AI help kept on the job: how the resume fits, and interview preparation. Written on request, once per job.
const AI = {
  fit: {
    title: 'Resume fit', button: 'Check my resume against this job', busy: 'Comparing…',
    hint: 'What this job asks for that your resume shows, what it does not, and what to change.',
    render: (f) => `${f.summary ? `<p class="jd-text">${esc(f.summary)}</p>` : ''}
      ${list('Matches', f.matched)}${list('Missing from your resume', f.missing)}
      ${Array.isArray(f.keywords) && f.keywords.length ? `<h4 class="jd-sub">Keywords to add, if true for you</h4>
        <div class="jd-tags">${f.keywords.map((k) => `<span class="chip">${esc(k)}</span>`).join('')}</div>` : ''}
      ${list('Edits to make', f.resume_tips)}`,
  },
  interview: {
    title: 'Interview prep', button: 'Prepare for the interview', busy: 'Preparing…',
    hint: 'A short company brief, likely questions with how to answer from your resume, and what to revise.',
    render: (v) => `${v.company_brief ? `<h4 class="jd-sub">The company</h4><p class="jd-text">${esc(v.company_brief)}</p>` : ''}
      ${list('What they will test', v.focus)}
      ${Array.isArray(v.questions) && v.questions.length ? `<h4 class="jd-sub">Likely questions</h4>${v.questions.map((q) => `
        <details class="jd-msg"><summary><b>${esc(q.question || '')}</b></summary>
          <p class="jd-text">${esc(q.answer_hint || '')}</p></details>`).join('')}` : ''}
      ${list('Questions to ask them', v.ask_them)}${list('Revise before the interview', v.brush_up)}`,
  },
};

function aiSection(what, j) {
  const a = AI[what];
  const data = j[what] && typeof j[what] === 'object' ? j[what] : null;
  return `<section class="rv-sec" data-ai="${what}"><div class="jd-ai-head"><h3>${a.title}</h3>
      ${data ? `<button class="btn btn-sm btn-ghost" data-ai-run="${what}" data-refresh="1">Write again</button>` : ''}</div>
    <div data-ai-body>${data ? a.render(data)
      : `<p class="muted jd-small">${a.hint}</p><button class="btn btn-sm" data-ai-run="${what}">${a.button}</button>`}</div></section>`;
}

function body(j) {
  const fact = (label, value) => (value ? `<div class="jd-fact"><span>${label}</span><b>${value}</b></div>` : '');
  const prepared = j.prepared && typeof j.prepared === 'object' ? j.prepared : null;
  return `
    <section class="jd-facts">
      ${fact('Match', j.score != null ? `${esc(j.score)} / 100` : '')}
      ${fact('Status', esc(status(j)))}
      ${fact('Resume', j.resume ? `<a href="/api/resumes/${encodeURIComponent(j.resume)}/file" download>${esc(j.resume)}</a>` : '')}
      ${fact('Applied', j.applied_at ? esc(date(j.applied_at)) : '')}
      ${fact('Stage', j.stage ? esc(STAGE[j.stage] || j.stage) : '')}
      ${fact('Found', esc(timeAgo(j.created_at)))}
    </section>
    ${j.reason ? `<section class="rv-sec"><h3>Why this score</h3><p class="jd-text">${esc(j.reason)}</p>
      ${j.required_years ? `<p class="muted jd-small">Asks for about ${esc(j.required_years)} years of experience.</p>` : ''}</section>` : ''}
    ${j.stage === 'interview' ? aiSection('interview', j) : ''}
    ${aiSection('fit', j)}
    ${j.stage !== 'interview' && (j.status === 'applied' || j.interview) ? aiSection('interview', j) : ''}
    ${j.error && j.status !== 'applied' ? `<section class="rv-sec"><h3>Last attempt</h3><p class="jd-text">${esc(j.error)}</p></section>` : ''}
    <section class="rv-sec"><h3>Recruiter</h3>
      ${j.contacts.length ? `<div class="jd-contacts">${j.contacts.map((c) => {
        const href = contactHref(c);
        const item = `<a class="contact-item" ${href ? `href="${esc(href)}"` : ''} ${c.kind === 'linkedin' ? 'target="_blank" rel="noopener"' : ''}>
          <span class="ci-icon">${KIND[c.kind] || icons.contacts}</span>
          <span class="ci-text"><b>${esc(c.name || c.value)}</b><span>${esc([c.title, c.name ? c.value : '', c.source ? `found in ${c.source}` : ''].filter(Boolean).join(' · '))}</span></span></a>`;
        if (c.kind !== 'email') return item;
        const emailed = j.messages.some((m) => m.channel === 'email' && m.status === 'sent' && (m.recipient || '').toLowerCase() === c.value.toLowerCase());
        return `<div class="row jd-contact-row">${item}${emailed ? '<span class="state state-ok">Emailed</span>'
          : sendMailButton(c)}</div>`;
      }).join('')}</div>` : '<p class="muted jd-small">No recruiter contact found yet.</p>'}
      ${j.messages.length ? `<h4 class="jd-sub">Messages</h4>${j.messages.map((m) => `
        <details class="jd-msg"><summary><b>${esc(m.subject || '(no subject)')}</b>
          <span>${esc(m.status === 'sent' ? 'Sent' : m.status)} to ${esc(m.recipient || '')} · ${esc(date(m.created_at))}</span></summary>
          <pre>${esc(m.body || '')}</pre></details>`).join('')}` : ''}
    </section>
    ${prepared ? `<section class="rv-sec"><h3>Prepared answers</h3>
      ${prepared.why_company ? `<h4 class="jd-sub">Why this company</h4><p class="jd-text">${esc(prepared.why_company)}</p>` : ''}
      ${prepared.cover_note ? `<h4 class="jd-sub">Cover note</h4><p class="jd-text jd-pre">${esc(prepared.cover_note)}</p>` : ''}
      ${(prepared.key_points || []).length ? `<h4 class="jd-sub">Key points</h4><ul class="jd-list">${prepared.key_points.map((k) => `<li>${esc(k)}</li>`).join('')}</ul>` : ''}
    </section>` : ''}
    ${j.notes ? `<section class="rv-sec"><h3>Your notes</h3><p class="jd-text jd-pre">${esc(j.notes)}</p></section>` : ''}
    ${j.description ? `<section class="rv-sec"><details class="jd-desc"><summary>Job description</summary>
      <p class="jd-text jd-pre">${esc(j.description)}</p></details></section>` : ''}
    <p class="rv-foot">Answers on LinkedIn forms come from your profile and your saved answers on the Questions page.</p>`;
}

// Binds the buttons inside scope (the whole panel, or one section after it is redrawn); the section is redrawn in place
// when the answer comes back, or put back as it was when it fails.
function bindAi(panel, jobId, j, scope = panel) {
  scope.querySelectorAll('[data-ai-run]').forEach((b) => b.addEventListener('click', () => busy(b, async () => {
    const what = b.dataset.aiRun;
    b.textContent = AI[what].busy;
    try {
      j[what] = await api(`/api/jobs/${encodeURIComponent(jobId)}/${what}${b.dataset.refresh ? '?refresh=1' : ''}`, { method: 'POST' });
    } finally {
      const sec = panel.isConnected && panel.querySelector(`[data-ai="${what}"]`);
      if (sec) {
        sec.outerHTML = aiSection(what, j);
        bindAi(panel, jobId, j, panel.querySelector(`[data-ai="${what}"]`));
      }
    }
  })));
}

export async function openJobDetails(jobId) {
  open?.remove();
  const overlay = document.createElement('div');
  overlay.className = 'rv-overlay';
  overlay.innerHTML = `
    <aside class="rv-panel" role="dialog" aria-modal="true" aria-label="Job details">
      <header class="rv-head"><div><b id="jd-title">Job details</b><span id="jd-sub"></span></div>
        <div class="row"><a class="btn btn-sm" id="jd-open" target="_blank" rel="noopener" hidden>Open the job ${icons.external}</a>
          <button class="btn btn-sm" id="jd-close">Close</button></div></header>
      <div class="rv-body" id="jd-body"><div class="rv-wait"><div class="rv-spinner"></div></div></div>
    </aside>`;
  document.body.appendChild(overlay);
  open = overlay;
  const close = () => { overlay.remove(); open = null; document.removeEventListener('keydown', onKey); };
  overlay.closePanel = close;  // going to another page closes it
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', onKey);
  $('#jd-close', overlay).addEventListener('click', close);
  overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
  try {
    const j = await api(`/api/jobs/${encodeURIComponent(jobId)}/details`);
    $('#jd-title', overlay).textContent = j.title || 'Untitled job';
    $('#jd-sub', overlay).textContent = [j.company, j.location, j.apply_type === 'easy' ? 'Easy Apply' : 'Company site'].filter(Boolean).join(' · ');
    const link = safeUrl(j.external_url || j.url);
    if (link) { $('#jd-open', overlay).href = link; $('#jd-open', overlay).hidden = false; }
    $('#jd-body', overlay).innerHTML = body(j);
    overlay.querySelectorAll('[data-sendmail]').forEach((b) => b.addEventListener('click', () =>
      sendMail(jobId, b, () => openJobDetails(jobId))));
    bindAi(overlay, jobId, j);
  } catch (e) {
    $('#jd-body', overlay).innerHTML = `<p class="muted rv-note">${esc(e.message)}</p>`;
  }
}

// Any element with data-details="<job id>" opens the panel.
document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-details]');
  if (!t) return;
  e.preventDefault();
  openJobDetails(t.dataset.details);
});
