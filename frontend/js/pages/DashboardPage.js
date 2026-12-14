// Home, as in the approved design: a greeting with Start, Today's run, four numbers, the 30-day chart beside
// Needs you, Insights, then Next up for the bot beside a short Activity feed. The full log is on Activity log.
import { api, busy, toast } from '../lib/api.js';
import { $, esc } from '../lib/dom.js';
import { getState, refresh } from '../lib/store.js';
import { icons } from '../components/icons.js';
import { fmtTimes } from '../components/TimePicker.js';
import { activityChart, bindActivityChart } from '../components/ActivityChart.js';
import { parse as parseLog } from './ActivityPage.js';

// Recruiter emails sent today and the daily limit, from HR contacts (refreshed when the page opens and after each new
// application, not on every status update).
let outreach = { sent: null, cap: null };
async function loadOutreach() {
  try {
    const c = await api('/api/contacts');
    outreach = { sent: c.sent_today ?? null, cap: (c.settings || {}).daily_cap ?? null };
    if (getState()) runSteps(getState());
  } catch { /* the Reach out step then shows no count */ }
}

// Today's run in four steps, read from the live status and the run's own log lines: Search, Score, Apply, Reach out.
function runSteps(s) {
  const log = s.log || [];
  const lastIdx = (re) => { for (let i = log.length - 1; i >= 0; i -= 1) if (re.test(log[i])) return i; return -1; };
  const start = lastIdx(/Searching \[/);
  const runLog = start >= 0 ? log.slice(start) : [];
  const searches = runLog.filter((l) => /Searching \[/.test(l)).length;
  const found = (runLog.map((l) => l.match(/(\d+) new jobs to open/)).filter(Boolean).pop() || [])[1];
  const scoredAt = runLog.findIndex((l) => /Scoring (\d+) jobs/.test(l));
  const scored = scoredAt >= 0 ? runLog[scoredAt].match(/Scoring (\d+) jobs/)[1] : null;
  const finished = runLog.some((l) => /AutoApply run finished|Hourly check (finished|paused|failed)|Stopped\./.test(l));
  const searching = s.running && ['run', 'discover', 'hourly'].includes(s.mode);
  const ext = s.extension || {};
  const steps = [
    ['Search', start < 0 ? 'next' : searching && scoredAt < 0 ? 'now' : 'done',
      start < 0 ? 'Not run yet today' : `${searches} ${searches === 1 ? 'search' : 'searches'}${found ? ` · ${found} new jobs` : ''}`, start < 0 ? 0 : searching && scoredAt < 0 ? 50 : 100],
    ['Score', scoredAt < 0 ? 'next' : searching && !finished ? 'now' : 'done', scored ? `${scored} jobs checked by the AI` : 'Each new job against your resumes',
      scoredAt < 0 ? 0 : searching && !finished ? 60 : 100],
    ['Apply', ext.running ? 'now' : (s.applied_today || 0) ? 'done' : 'next', s.auto_apply === false && !ext.running ? 'Automatic applying is off: you apply from Jobs'
      : s.linkedin_limit && !ext.running ? `${s.applied_today || 0} today · LinkedIn's daily Easy Apply limit is reached; applying starts again tomorrow`
      : `${s.applied_today || 0} of ${s.cap || 0} today${ext.running && ext.status ? ` · ${ext.status}` : ''}`,
      s.cap ? Math.min(100, Math.round((100 * (s.applied_today || 0)) / s.cap)) : 0],
    ['Reach out', outreach.sent ? 'done' : 'next', outreach.sent == null ? 'Recruiter emails' : `${outreach.sent}${outreach.cap ? ` of ${outreach.cap}` : ''} recruiter emails today`,
      outreach.cap ? Math.min(100, Math.round((100 * (outreach.sent || 0)) / outreach.cap)) : 0],
  ];
  $('#run-steps', el).innerHTML = steps.map(([name, st, text, pct]) => `<div class="run-step ${st}">
    <div class="run-step-head"><span class="run-ic">${st === 'done' ? icons.check : st === 'now' ? '<span class="run-spin"></span>' : ''}</span><b>${name}</b></div>
    <div class="run-bar"><i style="width:${pct}%"></i></div><span class="run-text">${esc(text)}</span></div>`).join('');
  const times = s.schedule?.enabled ? (s.schedule.times || []) : [];
  const when = [times.length ? `daily at ${fmtTimes(times)}` : '', s.hourly_check && canRun ? 'new jobs checked every hour' : ''].filter(Boolean);
  $('#run-when', el).textContent = s.running ? 'running now' : when.length ? when.join(' · ') : 'daily runs off';
}

// What only you can do, right now, each with one button.
function needsYou(s) {
  const c = s.counts || {};
  const help = (c.needs_human || 0) + (c.failed || 0);
  const items = [];
  if (s.gemini_key_bad) items.push(['bad', icons.alert, 'Your Gemini key stopped working', 'Google says it is not valid. Paste a new one; a free key is at aistudio.google.com/apikey', 'setup', 'Fix key']);
  if (s.open_questions) items.push(['warn', icons.question, `Answer ${s.open_questions} ${s.open_questions === 1 ? 'question' : 'questions'}`, 'The jobs that asked wait until you answer', 'questions', 'Answer']);
  if (help) items.push(['bad', icons.alert, `${help} ${help === 1 ? 'application needs' : 'applications need'} help`, 'See why, then retry or apply yourself', 'jobs', 'Review']);
  // Easy Apply jobs are applied in your own Chrome: when they wait and the extension has not checked in lately, say so
  const queued = c.scored || 0, ext = s.extension;
  const away = !ext || ext.seen_seconds_ago == null || ext.seen_seconds_ago > 900;
  if (s.auto_apply === false) {
    items.push(['acc', icons.jobs, queued ? `${queued} Easy Apply ${queued === 1 ? 'job waits' : 'jobs wait'} for you` : 'Apply automatically is off',
      'Apply automatically is off: open and apply, or remove the ones you do not want', 'jobs', 'See jobs']);
  } else if (queued && away && !(ext && ext.running)) {
    items.push(['acc', icons.setup || icons.jobs, `${queued} Easy Apply ${queued === 1 ? 'job is' : 'jobs are'} waiting for your Chrome`,
      ext ? 'Open Chrome, signed in to LinkedIn: the extension applies to them' : 'Connect the Chrome extension on Setup so it can apply to them',
      'setup', ext ? 'How to' : 'Connect']);
  }
  if (s.photo_missing) items.push(['warn', icons.profile, 'Add your profile photo', 'Some job forms ask for one; AutoApply attaches it when they do', 'profile', 'Add photo']);
  if (s.whatsapp_ready) items.push(['acc', icons.phone, `${s.whatsapp_ready} WhatsApp ${s.whatsapp_ready === 1 ? 'note' : 'notes'} ready`, 'Open each and press send', 'contacts', 'Open']);
  if (s.manual_jobs) items.push(['acc', icons.jobs, `${s.manual_jobs} ${s.manual_jobs === 1 ? 'job' : 'jobs'} to apply to yourself`, 'Good matches on company sites', 'jobs', 'See jobs']);
  $('#needs-count', el).textContent = items.length || '';
  $('#needs', el).innerHTML = items.length ? items.map(([cls, icon, title, sub, go, label]) => `<div class="need-row"><span class="need-ic ${cls}">${icon}</span>
    <div class="need-text"><b>${esc(title)}</b><span>${esc(sub)}</span></div><button class="btn btn-sm" data-nav="${go}">${label}</button></div>`).join('')
    : `<div class="need-none">${icons.check}<span>Nothing needs you right now.</span></div>`;
}

let el, nav;
let lastBotTotal = null;
let wasRunning = false, lastWaiting = null;
let canRun = false;  // the AI key, a resume, a role and the profile are in place: what a search needs
let tracker = null;  // /api/tracker: applications by day, replies and interviews

const template = () => `
  <div class="dash-head">
    <div><h2 id="greet">Welcome</h2><p id="greet-sub"></p></div>
    <div class="row">
      <button class="btn" id="btn-discover">${icons.search} Search only</button>
      <button class="btn btn-primary" id="btn-run">${icons.play} Start: search + apply</button>
    </div>
  </div>

  <div class="notice notice-row" id="li-notice" hidden>
    <span><b>Sign in to LinkedIn in your Chrome</b>
      <span class="muted" id="li-notice-text"></span></span>
    <a class="btn btn-sm btn-primary" href="https://www.linkedin.com/login" target="_blank" rel="noopener">Open LinkedIn</a>
  </div>
  <div class="notice notice-row" id="hourly-notice" hidden>
    <span><b>New: AutoApply now checks for new jobs every hour</b>
      <span class="muted">From 8:00 to 22:00 it looks for jobs just posted on LinkedIn. With Apply automatically on, the extension applies to good matches while Chrome is open, within your daily limit. It uses more of your free AI limit. You can change this any time in Settings.</span></span>
    <div class="row notice-btns"><button class="btn btn-sm" id="hourly-off">Turn off</button><button class="btn btn-sm btn-primary" id="hourly-ok">Keep it on</button></div>
  </div>
  <section class="card get-started" id="checklist-card" hidden>
    <div class="gs-head">
      <div><p class="gs-kicker">Get started</p><h2 id="gs-title">Set up AutoApply</h2></div>
      <span class="gs-count" id="checklist-summary"></span>
    </div>
    <div class="gs-bar"><i id="gs-bar"></i></div>
    <div class="gs-body">
      <div class="gs-next" id="gs-next"></div>
      <ol class="gs-steps" id="checklist"></ol>
    </div>
  </section>

  <section class="card run-card">
    <div class="card-head"><h2>Today's run</h2><span class="muted" id="run-when"></span></div>
    <div class="run-steps" id="run-steps"></div>
  </section>

  <div class="kpis" id="stats"></div>

  <div class="dash-two">
    <section class="card">
      <div class="card-head"><h2>Applications</h2><span class="muted">last 30 days</span></div>
      <div id="dash-chart"><div class="empty">Applications show here day by day.</div></div>
    </section>
    <section class="card">
      <div class="card-head"><h2>Needs you</h2><span class="muted" id="needs-count"></span></div>
      <div class="needs" id="needs"></div>
    </section>
  </div>

  <section class="card" id="insights-card" hidden>
    <div class="card-head"><h2>Insights</h2><span class="muted">from your own applications</span></div>
    <div class="insights" id="insights"></div>
  </section>

  <div class="dash-next">
    <section class="card">
      <div class="card-head"><h2>Next up for the bot</h2><button class="link" data-nav="jobs" id="next-all">See all</button></div>
      <div class="table-wrap"><table class="tbl next-tbl"><thead><tr><th>Job</th><th>Match</th><th>Resume</th><th>Where</th></tr></thead>
        <tbody id="next-list"></tbody></table></div>
    </section>
    <section class="card">
      <div class="card-head"><h2>Activity</h2><span class="feed-live" id="act-live"></span><button class="link" data-nav="activity" id="log-open">Full log</button></div>
      <div class="feed" id="latest"></div>
    </section>
  </div>`;

// What each setup step is for, in one sentence, and where its button goes.
const GUIDE = {
  'AI key': 'A free Google AI key lets AutoApply read jobs, pick your best resume and fill in forms.',
  Gmail: 'Connect Gmail so AutoApply can email recruiters a short note and your resume, from your own address.',
  'Chrome extension': 'The extension applies to Easy Apply jobs in your own Chrome, with the LinkedIn login you already use.',
  Resumes: 'Upload your resume. The AI reads it, suggests job titles and fills your profile.',
  Roles: 'Check the job titles, places and experience for your resume, then switch it on.',
  Profile: 'Fill the few required fields, such as notice period and expected salary.',
};
const GO = { setup: 'Open Setup', resumes: 'Open Resumes', profile: 'Open Profile' };

async function start(mode, btn) {
  await busy(btn, async () => {
    await api('/api/run/start', { json: { mode } });
    toast(mode === 'discover' ? 'Searching in the background…' : 'Started. AutoApply works in the background.');
    refresh();
  });
}

// Hourly checks are on for everyone: said once to an account that is set up, with a way to turn them off.
const HOURLY_SEEN = 'jb-hourly-on-notice';
const putAway = () => { try { return !!localStorage.getItem(HOURLY_SEEN); } catch { return false; } };
const putNoticeAway = () => { try { localStorage.setItem(HOURLY_SEEN, '1'); } catch { /* private window */ } $('#hourly-notice', el).hidden = true; };
function hourlyNotice(s) {
  $('#hourly-notice', el).hidden = !(s && !s.offline && canRun && s.hourly_check && !putAway());
}

function bind() {
  $('#hourly-ok', el).addEventListener('click', putNoticeAway);
  $('#hourly-off', el).addEventListener('click', (e) => busy(e.currentTarget, async () => {
    await api('/api/settings', { method: 'PATCH', json: { hourly_check: false } });
    putNoticeAway();
    toast('Hourly checks are off. You can turn them on again in Settings.');
    refresh();
  }));
  $('#btn-run', el).addEventListener('click', (e) => start('run', e.currentTarget));
  $('#btn-discover', el).addEventListener('click', (e) => start('discover', e.currentTarget));
  el.addEventListener('click', (e) => { const b = e.target.closest('[data-nav]'); if (b) nav(b.dataset.nav); });
}

const short = (f) => (f || '').replace(/\.(docx|pdf)$/i, '');

// Next up for the bot: the Easy Apply jobs in the order the extension takes them. A title opens the job's details.
async function loadNext() {
  try {
    const rows = await api('/api/jobs?kind=easy&status=scored&limit=5');
    const waiting = getState()?.counts?.scored;
    $('#next-all', el).textContent = rows.length && waiting ? `${waiting} waiting · See all` : 'See all';
    $('#next-list', el).innerHTML = rows.length ? rows.map((j) => `<tr>
        <td><div class="co"><span class="co-tile" aria-hidden="true">${esc((j.company || '?').trim().charAt(0).toUpperCase())}</span><a href="${esc(j.url)}" data-details="${esc(j.job_id)}" class="next-job"><b>${esc(j.title || 'Untitled')}</b><span>${esc(j.company || '')} · Easy Apply</span></a></div></td>
        <td><span class="score-badge ${j.score >= 80 ? 'high' : j.score >= 65 ? 'mid' : ''}">${j.score ?? '-'}</span></td>
        <td>${j.resume ? `<span class="chip nowrap">${esc(short(j.resume))}</span>` : '<span class="muted">-</span>'}</td>
        <td class="muted">${esc(j.location || '')}</td></tr>`).join('')
      : '<tr><td colspan="4" class="empty">No Easy Apply jobs waiting. Press Start to search for more.</td></tr>';
  } catch {
    $('#next-list', el).innerHTML = '';
  }
}

// The four numbers; the two with a daily count also show their last days as a small line.
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
function perDay(n) {
  const today = new Date();
  const keys = Array.from({ length: n }, (_, i) => { const d = new Date(today); d.setDate(today.getDate() - (n - 1 - i)); return dayKey(d); });
  const count = Object.fromEntries(keys.map((k) => [k, 0]));
  for (const j of tracker?.jobs || []) if (j.applied_at) { const k = dayKey(new Date(j.applied_at)); if (k in count) count[k] += 1; }
  return keys.map((k) => count[k]);
}
function spark(values) {
  if (!values.some(Boolean)) return '';
  const max = Math.max(1, ...values), w = 96, h = 32;
  const pts = values.map((v, i) => `${((i * w) / (values.length - 1)).toFixed(1)},${(h - 3 - (v / max) * (h - 6)).toFixed(1)}`).join(' ');
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}"/></svg>`;
}
function kpis(s) {
  const a = s.applied || {};
  const days30 = perDay(30);
  const month = days30.reduce((x, y) => x + y, 0), week = days30.slice(-7).reduce((x, y) => x + y, 0);
  const tot = tracker?.total || {};
  const today = (a.bot_today || 0) + (a.you_today || 0);
  const kpi = (label, value, small, sub, line = '') => `<div class="card kpi"><span class="kpi-l">${label}</span>
    <span class="kpi-v">${value}${small ? `<small>${small}</small>` : ''}</span>${line}<span class="kpi-d">${sub}</span></div>`;
  $('#stats', el).innerHTML =
    kpi('Applied today', today, s.cap ? ` / ${s.cap}` : '', `${a.bot_today || 0} bot · ${a.you_today || 0} you`, spark(days30.slice(-8))) +
    kpi('Applied, 30 days', month, '', `${week} this week · ${tot.applied ?? month} in total`, spark(days30)) +
    kpi('Reply rate', `${tot.reply_rate || 0}%`, '', `${tot.responses || 0} ${tot.responses === 1 ? 'reply' : 'replies'} from ${tot.applied || 0}`) +
    kpi('Interviews', tot.interviews || 0, '', `${tot.offers || 0} ${tot.offers === 1 ? 'offer' : 'offers'}`);
}

// Activity: the newest few events in plain words, with the same icons as the Activity log.
function feed(s) {
  const events = parseLog(s.log || []).filter((e) => !e.technical).slice(-5).reverse();
  $('#act-live', el).innerHTML = s.running || s.extension?.running ? '<i class="pulse-dot"></i>Live' : 'Paused';
  $('#latest', el).innerHTML = events.length ? events.map((e) => `<div class="feed-ev"><span class="act-icon ${e.tone}">${icons[e.icon] || icons.activity}</span>
      <p>${esc(e.text)}</p><time>${esc(e.time.slice(0, 5))}</time></div>`).join('')
    : '<p class="muted feed-none">Nothing yet. Press Start, and each step shows here.</p>';
}

// A few plain facts from your tracker, each with one thing to do about it. Only shown once there is enough data to
// say something true (10+ applications per resume compared, 20+ applications overall).
async function loadInsights() {
  try {
    const t = await api('/api/tracker');
    tracker = t;
    if (getState()) kpis(getState());
    $('#dash-chart', el).innerHTML = activityChart(t.jobs || []);
    bindActivityChart($('#dash-chart', el));
    const out = [];
    const rs = (t.by_resume || []).filter((r) => r.applied >= 10).sort((a, b) => b.reply_rate - a.reply_rate);
    if (rs.length >= 2 && rs[0].reply_rate > rs[rs.length - 1].reply_rate) {
      const best = rs[0], worst = rs[rs.length - 1];
      out.push([icons.resume, `${short(best.resume)} gets the most replies`,
        `${best.reply_rate}% reply rate on ${best.applied} applications, against ${worst.reply_rate}% for ${short(worst.resume)}.`, 'resumes', 'Review resumes']);
    }
    const tot = t.total || {};
    if (tot.applied >= 20) {
      out.push([icons.tracker, `${tot.reply_rate}% of your applications got a reply`,
        `${tot.responses} replies and ${tot.interviews} interviews from ${tot.applied} applications.`, 'tracker', 'Open Tracker']);
    }
    $('#insights-card', el).hidden = !out.length;
    $('#insights', el).innerHTML = out.map(([icon, title, sub, go, label]) => `<div class="insight"><span class="insight-icon">${icon}</span>
      <div class="insight-text"><b>${esc(title)}</b><span>${esc(sub)}</span></div><button class="btn btn-sm" data-go="${go}">${esc(label)}</button></div>`).join('');
    $('#insights', el).querySelectorAll('[data-go]').forEach((b) => b.addEventListener('click', () => nav(b.dataset.go)));
  } catch {
    $('#insights-card', el).hidden = true;  // insights are extra: never an error on Home
  }
}

async function loadChecklist() {
  try {
    const [env, res, meta] = await Promise.all([api('/api/env'), api('/api/resumes'), api('/api/profile/meta')]);
    const enabled = (res.roles.roles || []).filter((r) => r.enabled !== false).length;
    const todos = meta.missing.length;
    // [done, title, detail, page to fix it on]
    const items = [
      [env.keys_saved?.GEMINI_API_KEY || env.LLM_PROVIDER !== 'gemini', 'AI key', 'Reads jobs and fills forms', 'setup'],
      [env.gmail_account && env.gmail_can_send, 'Gmail',
        env.gmail_account ? (env.gmail_can_send ? `Sends recruiter emails as ${env.gmail_account}` : 'Allow sending email') : 'Not connected', 'setup'],
      [env.extension_seen && !env.linkedin_signin_needed, 'Chrome extension',
        env.linkedin_signin_needed ? 'Sign in to LinkedIn in that Chrome'
          : env.extension_seen ? 'Easy Apply runs in your Chrome'
            : env.extension_connected ? 'Paste the code from Setup into the extension' : 'Connect it to Easy Apply (search works without it)', 'setup'],
      [res.resumes.length, 'Resumes', res.resumes.length ? `${res.resumes.length} uploaded` : 'Upload at least one', 'resumes'],
      [enabled, 'Roles', enabled ? `${enabled} switched on` : 'Switch on at least one resume', 'resumes'],
      [!todos, 'Profile', todos ? `${todos} required field${todos > 1 ? 's' : ''} empty` : 'All required fields filled', 'profile'],
    ];
    canRun = items.every(([ok, title]) => ok || title === 'Gmail' || title === 'Chrome extension');
    hourlyNotice(getState());
    if (getState() && !getState().offline) runSteps(getState());
    const notice = $('#li-notice', el);
    notice.hidden = !env.linkedin_signin_needed;
    $('#li-notice-text', el).textContent = 'The AutoApply extension found that Chrome signed out of LinkedIn. Searching still works; Easy Apply jobs wait until you sign in there and press Start.';
    const left = items.filter(([ok]) => !ok).length;
    // The guide shows while anything required is missing: the next step in full, the rest as a list.
    const card = $('#checklist-card', el);
    const doneCount = items.filter(([ok]) => ok).length;
    card.hidden = !left;
    $('#checklist-summary', el).textContent = `${doneCount} of ${items.length} done`;
    $('#gs-bar', el).style.width = `${Math.round((100 * doneCount) / items.length)}%`;
    const next = items.find(([ok]) => !ok);
    if (next) {
      const [, title, detail, page] = next;
      $('#gs-next', el).innerHTML = `
        <span class="gs-num">${items.indexOf(next) + 1}</span>
        <div><b>${esc(title)}</b><p>${esc(GUIDE[title] || detail)}</p><p class="gs-detail">${esc(detail)}</p>
          <button class="btn btn-primary" data-go="${page}">${esc(GO[page] || 'Set it up')}</button></div>`;
    }
    $('#checklist', el).innerHTML = items.map(([ok, title], i) => `
      <li class="${ok ? 'done' : next && next[1] === title ? 'current' : ''}">
        <span class="gs-dot">${ok ? icons.check : i + 1}</span><span>${esc(title)}</span></li>`).join('');
    el.querySelectorAll('[data-go]').forEach((b) => b.addEventListener('click', () => nav(b.dataset.go)));
  } catch (e) {
    toast(e.message, { error: true });
  }
}

// By your own clock: morning 5-12, afternoon 12-17, evening 17-22, and a plain welcome late at night.
export const hello = (h) => (h >= 5 && h < 12 ? 'Good morning' : h >= 12 && h < 17 ? 'Good afternoon' : h >= 17 && h < 22 ? 'Good evening' : 'Welcome back');

function greet(s) {
  const name = (s.user?.name || '').trim().split(/\s+/)[0];
  $('#greet', el).textContent = `${hello(new Date().getHours())}${name ? `, ${name}` : ''}`;
  const a = s.applied || {};
  const today = (a.bot_today || 0) + (a.you_today || 0);
  const waiting = $('#needs', el).querySelectorAll('.need-row').length;
  $('#greet-sub', el).textContent = `${today ? `${today} ${today === 1 ? 'application' : 'applications'} sent today.` : 'No applications yet today.'} `
    + (waiting ? `${waiting} ${waiting === 1 ? 'thing is' : 'things are'} waiting for you.` : 'Nothing is waiting for you.');
}

export default {
  id: 'dashboard',
  title: 'Home',
  icon: 'dashboard',
  mount(root, navigate) {
    el = root;
    nav = navigate;
    el.innerHTML = template();
    bind();
    // The greeting follows the clock even when nothing else changes (a page left open from morning to evening)
    setInterval(() => { if (!el.hidden && getState()) greet(getState()); }, 60000);
  },
  onShow() { return Promise.all([loadChecklist(), loadNext(), loadInsights(), loadOutreach()]); },
  onState(s) {
    if (s.offline) { $('#greet-sub', el).textContent = 'The app server is not running.'; return; }
    runSteps(s);
    needsYou(s);
    hourlyNotice(s);
    greet(s);
    kpis(s);
    feed(s);
    $('#btn-run', el).innerHTML = `${icons.play} ${s.auto_apply === false ? 'Start: search' : 'Start: search + apply'}`;
    const busyNow = s.running || s.browser_task;
    $('#btn-run', el).disabled = busyNow || !!(s.extension && s.extension.running);
    $('#btn-discover', el).disabled = busyNow;
    // A search that just ended, or a change in the jobs waiting: Next up and the numbers catch up at once
    const waiting = s.counts?.scored ?? null;
    if ((wasRunning && !s.running) || (lastWaiting !== null && waiting !== lastWaiting)) { loadNext(); loadInsights(); }
    wasRunning = !!s.running;
    lastWaiting = waiting;
    if (s.applied && s.applied.bot_total !== lastBotTotal) {  // a new application: refresh what depends on it
      if (lastBotTotal !== null) { loadNext(); loadInsights(); loadOutreach(); }
      lastBotTotal = s.applied.bot_total;
    }
  },
};
