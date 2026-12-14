// Resume check: a side panel with the AI's review of one resume, compared with the jobs it is applying to.
import { api, toast } from '../lib/api.js';
import { $, esc } from '../lib/dom.js';
import { icons } from './icons.js';

const STEPS = ['Reading your resume…', 'Comparing it with your best-matching jobs…', 'Finding the lines that can be stronger…',
  'Checking skills and format…', 'Writing your report…'];
let open = null;

const band = (n) => (n >= 80 ? 'Strong' : n >= 65 ? 'Good' : n >= 45 ? 'Needs work' : 'Weak');

function report(r) {
  const sub = (label, n, hint) => `
    <div class="rv-sub"><div class="rv-sub-top"><span>${label}</span><b>${n}</b></div>
      <div class="rv-bar"><i style="width:${n}%"></i></div><small>${hint}</small></div>`;
  const most = r.missing_skills.length ? Math.max(...r.missing_skills.map((s) => s.jobs), 1) : 1;
  return `
    <section class="rv-hero">
      <div class="ring rv-ring" style="--p:${r.score}"><div class="ring-inner"><div><b>${r.score}</b><span>${band(r.score)}</span></div></div></div>
      <div class="rv-hero-text">
        <p class="rv-verdict">${esc(r.verdict)}</p>
        <div class="rv-subs">
          ${sub('Content', r.scores.content, 'clear achievements with results')}
          ${sub('Keywords', r.scores.keywords, 'matches what your jobs ask for')}
          ${sub('Format', r.scores.format, 'easy to scan, contact details')}
        </div>
      </div>
    </section>

    ${r.strengths.length ? `<section class="rv-sec"><h3>What's working</h3>
      <ul class="rv-good">${r.strengths.map((s) => `<li>${icons.check}<span>${esc(s)}</span></li>`).join('')}</ul></section>` : ''}

    ${r.fixes.length ? `<section class="rv-sec"><h3>Top fixes <span>most important first</span></h3>
      <ol class="rv-fixes">${r.fixes.map((f, i) => `
        <li><span class="rv-num">${i + 1}</span><div><b>${esc(f.title)}</b><p>${esc(f.why)}</p>
          ${f.example ? `<div class="rv-example">${esc(f.example)}</div>` : ''}</div></li>`).join('')}</ol></section>` : ''}

    ${r.rewrites.length ? `<section class="rv-sec"><h3>Stronger lines <span>copy, then edit in your resume</span></h3>
      ${r.rewrites.map((w, i) => `
        <div class="rv-rewrite">
          <div class="rv-before"><small>Now</small><s>${esc(w.before)}</s></div>
          <div class="rv-after"><small>Stronger</small><span id="rv-after-${i}">${esc(w.after)}</span>
            <button class="btn btn-sm" data-copy-rw="${i}">${icons.copy} Copy</button></div>
        </div>`).join('')}
      ${r.rewrites.some((w) => w.after.includes('[number]')) ? '<p class="muted rv-note">Replace [number] with your real figure.</p>' : ''}
    </section>` : ''}

    <section class="rv-sec"><h3>Skills your jobs ask for <span>${r.jobs_compared ? `compared with ${r.jobs_compared} matching job${r.jobs_compared === 1 ? '' : 's'}` : ''}</span></h3>
      ${!r.jobs_compared ? '<p class="muted">No jobs found for this resume yet. Run a search, then check again to compare with real jobs.</p>'
        : r.missing_skills.length ? `<p class="muted rv-note">Mentioned in your jobs but not in your resume. Add the ones you really have.</p>
        <div class="rv-skills">${r.missing_skills.map((s) => `
          <div class="rv-skill"><b>${esc(s.skill)}</b><div class="rv-bar"><i style="width:${Math.round((s.jobs / most) * 100)}%"></i></div>
            <small>${s.jobs} of ${r.jobs_compared} jobs</small></div>`).join('')}</div>`
        : '<p class="muted">Your resume already covers what your jobs ask for.</p>'}
    </section>

    <section class="rv-sec"><h3>Format checks</h3>
      <ul class="rv-checks">${r.checks.map((c) => `<li class="${c.ok ? 'ok' : 'bad'}">${c.ok ? icons.check : icons.alert}<span>${esc(c.text)}</span></li>`).join('')}</ul>
    </section>
    <p class="rv-foot">Suggestions only: your resume file is never changed. Edit it in Word, upload it again, then check again.</p>`;
}

export async function openReview(file, { onScore } = {}) {
  open?.remove();
  const overlay = document.createElement('div');
  overlay.className = 'rv-overlay';
  overlay.innerHTML = `
    <aside class="rv-panel" role="dialog" aria-modal="true" aria-label="Resume check">
      <header class="rv-head">
        <div><b>Resume check</b><span>${esc(file)}</span></div>
        <div class="row"><button class="btn btn-sm" id="rv-again" hidden>Check again</button>
          <button class="btn btn-sm" id="rv-close">Close</button></div>
      </header>
      <div class="rv-body" id="rv-body"></div>
    </aside>`;
  document.body.appendChild(overlay);
  open = overlay;
  const body = $('#rv-body', overlay);
  let timer = null, alive = true;
  const close = () => { alive = false; clearTimeout(timer); overlay.remove(); open = null; };
  overlay.closePanel = close;  // going to another page closes it
  $('#rv-close', overlay).addEventListener('click', close);
  overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
  document.addEventListener('keydown', function esc_(e) { if (e.key === 'Escape') { close(); document.removeEventListener('keydown', esc_); } });

  const url = `/api/resumes/${encodeURIComponent(file)}/review`;
  const intro = () => {
    body.innerHTML = `
      <div class="rv-intro">
        <div class="rv-intro-icon">${icons.resume}</div>
        <h3>How strong is this resume?</h3>
        <p>The AI reads it like a recruiter and compares it with the jobs AutoApply found for it. You get a score, the top fixes,
          stronger versions of weak lines, and the skills your jobs ask for that your resume doesn't show.</p>
        <button class="btn btn-primary btn-lg" id="rv-start">Check my resume</button>
        <small class="muted">Takes about 20 seconds. Uses one AI request.</small>
      </div>`;
    $('#rv-start', body).addEventListener('click', start);
  };
  const running = (i = 0) => {
    body.innerHTML = `<div class="rv-wait"><div class="rv-spinner"></div><b id="rv-step">${STEPS[0]}</b>
      <div class="rv-skeleton"><i></i><i></i><i></i><i></i></div></div>`;
    let n = i;
    const tick = () => { if (!alive) return; const s = $('#rv-step', body); if (s) s.textContent = STEPS[Math.min(++n, STEPS.length - 1)]; };
    const steps = setInterval(() => (alive && $('#rv-step', body) ? tick() : clearInterval(steps)), 4000);
  };
  const show = (r) => {
    body.innerHTML = report(r);
    $('#rv-again', overlay).hidden = false;
    body.querySelectorAll('[data-copy-rw]').forEach((b) => b.addEventListener('click', async () => {
      await navigator.clipboard.writeText($(`#rv-after-${b.dataset.copyRw}`, body).textContent);
      toast('Copied');
    }));
    onScore?.(r.score);
  };
  const handle = (r) => {
    if (r.state === 'running') { timer = setTimeout(poll, 2000); return; }
    if (r.state === 'done') show(r.review);
    else if (r.state === 'failed') {
      body.innerHTML = `<div class="rv-intro"><div class="rv-intro-icon bad">${icons.alert}</div><h3>The check didn't finish</h3>
        <p>${esc(r.error)}</p><button class="btn btn-primary" id="rv-start">Try again</button></div>`;
      $('#rv-start', body).addEventListener('click', start);
    } else intro();
  };
  const poll = async () => {
    if (!alive) return;
    try { handle(await api(url)); } catch (e) { body.innerHTML = `<p class="muted rv-note">${esc(e.message)}</p>`; }
  };
  async function start() {
    $('#rv-again', overlay).hidden = true;
    running();
    try { await api(url, { method: 'POST' }); } catch (e) { toast(e.message, { error: true }); intro(); return; }
    timer = setTimeout(poll, 2000);
  }
  $('#rv-again', overlay).addEventListener('click', start);

  body.innerHTML = '<div class="rv-wait"><div class="rv-spinner"></div></div>';
  const first = await api(url).catch(() => ({ state: 'none' }));
  if (first.state === 'running') running();
  handle(first);
}
