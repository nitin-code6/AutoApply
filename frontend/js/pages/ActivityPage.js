// Activity log: everything the bot did, newest first, from the same live log the Home page shows. Each line becomes
// an event with an icon and a kind (applied, problems, AI, emails, search) that you can filter and search. Technical
// lines (form steps, model switches, error traces) show only with "Show technical details". Download saves the log.
import { $, esc } from '../lib/dom.js';
import { icons } from '../components/icons.js';
import { api, toast } from '../lib/api.js';
import { openJobDetails } from '../components/JobDetails.js';

const KINDS = [
  ['applied', /=> applied|^Applied\b|applied to|marked as applied/i, 'ok', 'check'],
  ['problem', /failed|problem|error|did not answer|could not|not reachable|needs help|went in circles|stopped|paused|traceback/i, 'bad', 'alert'],
  ['email', /\[outreach\]|email sent|emailed|whatsapp|follow-up|\[replies\]/i, 'acc', 'mail'],
  ['ai', /\[llm\]|gemini|groq|\bAI\b|scoring/i, 'off', 'cpu'],
  ['search', /search|jobs listed|new jobs|filtered|duplicate|closed|opened|matches/i, 'off', 'search'],
];
const TECHNICAL = /^\s*(step \d+:|Traceback|File "|\^+$|[a-zA-Z_.]+Error:)|\[llm\]/;
const FILTERS = [['all', 'All'], ['applied', 'Applied'], ['problem', 'Problems'], ['ai', 'AI'], ['email', 'Emails'], ['search', 'Search']];

let el;
let filter = 'all', query = '', technical = false, lastLog = '';

export function parse(lines) {
  const out = [];
  for (const raw of lines) {
    const m = raw.match(/^(\d\d:\d\d:\d\d)\s?(.*)$/);
    const time = m ? m[1] : '';
    const full = (m ? m[2] : raw);
    if (!full.trim()) continue;
    const technical = TECHNICAL.test(full);
    // the kind is read from the full line (tags like [outreach] tell it); the text shown drops the tags
    const kind = KINDS.find(([, re]) => re.test(full)) || ['other', null, 'off', 'activity'];
    const text = technical ? full.trim() : full.replace(/\[(Chrome|outreach|schedule|replies|telegram|scorer|ALERT)\] ?/g, '').trim();
    out.push({ time, text, raw, kind: kind[0], tone: kind[2], icon: kind[3], technical });
  }
  return out;
}

// Runs are told apart by a pause: a gap of 10 minutes or more between two lines starts a new group.
function groups(events) {
  const secs = (t) => { const [h, mi, s] = t.split(':').map(Number); return h * 3600 + mi * 60 + s; };
  const out = [];
  let prev = null;
  for (const e of events) {
    if (!out.length || (e.time && prev && Math.abs(secs(e.time) - secs(prev)) > 600)) out.push({ from: e.time, events: [] });
    out[out.length - 1].events.push(e);
    if (e.time) prev = e.time;
  }
  return out.reverse().map((g) => ({ ...g, events: g.events.reverse() }));
}

function draw(s) {
  const all = parse((s && s.log) || []);
  const q = query.trim().toLowerCase();
  const shown = all.filter((e) => (technical || !e.technical) && (filter === 'all' || e.kind === filter) && (!q || e.text.toLowerCase().includes(q)));
  const list = $('#act-list', el);
  if (!all.length) {
    list.innerHTML = `<div class="act-empty">${icons.activity}<b>Nothing yet</b><span>Start a search from the Home page. Everything the bot does shows here as it happens.</span></div>`;
  } else if (!shown.length) {
    list.innerHTML = `<div class="act-empty">${icons.search}<b>No events match</b><span>Try another filter, or clear the search.</span><button class="btn btn-sm" id="act-reset">Show everything</button></div>`;
    $('#act-reset', el).addEventListener('click', () => { filter = 'all'; query = ''; $('#act-q', el).value = ''; syncFilters(); draw(s); });
  } else {
    list.innerHTML = groups(shown).map((g, i) => {
      const live = i === 0 && (s.running || s.extension?.running);
      const start = g.events[g.events.length - 1]?.time || g.from || '';
      return `<div class="act-run"><b>Run started ${esc(start.slice(0, 5) || 'earlier')}</b>
        ${live ? '<span class="st st-acc">Running</span>' : '<span class="st st-off">Finished</span>'}<span class="muted">${g.events.length} ${g.events.length === 1 ? 'event' : 'events'}</span></div>
      ${g.events.map((e) => { const job = jobOf(e); return `<div class="act-ev${e.technical ? ' tech' : ''}${job ? ' has-job' : ''}"${job ? ` data-job-title="${esc(job[0])}" data-job-co="${esc(job[1])}" role="button" tabindex="0" title="Open this job"` : ''}><time>${esc(e.time)}</time><span class="act-icon ${e.tone}">${icons[e.icon] || icons.activity}</span>
        <div class="act-text">${e.technical ? `<code>${esc(e.text)}</code>` : esc(e.text)}</div>${job ? `<span class="act-go">${icons.chevron || '&rsaquo;'}</span>` : ''}</div>`; }).join('')}`;
    }).join('');
  }
  $('#act-count', el).textContent = all.length ? `${shown.length} of ${all.length} events` : '';
}

// An event about one job ("Applied to Data Analyst at Acme", "Applying: Data Analyst @ Acme") opens that job.
function jobOf(e) {
  if (e.technical || !['applied', 'problem', 'email', 'other'].includes(e.kind)) return null;
  const m = e.text.match(/^(?:Applied to |Applying: |Emailed .+? about )?(.{3,90}?) (?:at|@) ([^:,()]{2,60}?)(?: with .*|:.*| \(.*)?$/);
  return m ? [m[1].trim(), m[2].trim()] : null;
}

async function openJob(title, company) {
  try {
    const rows = await api(`/api/jobs?q=${encodeURIComponent(company)}&limit=50`);
    const t = title.toLowerCase();
    const job = rows.find((j) => (j.title || '').toLowerCase() === t) || rows.find((j) => (j.title || '').toLowerCase().includes(t));
    if (job) openJobDetails(job.job_id); else toast('That job is no longer in your lists.');
  } catch (err) {
    toast(err.message, { error: true });
  }
}

function syncFilters() {
  el.querySelectorAll('[data-f]').forEach((b) => b.classList.toggle('on', b.dataset.f === filter));
}

export default {
  id: 'activity',
  title: 'Activity log',
  icon: 'activity',
  mount(root) {
    el = root;
    el.innerHTML = `
      <section class="card act-card">
        <div class="act-tools">
          <div class="seg" role="group" aria-label="Show">${FILTERS.map(([k, l]) => `<button type="button" data-f="${k}" class="${k === 'all' ? 'on' : ''}">${l}</button>`).join('')}</div>
          <input type="search" id="act-q" placeholder="Search the log" aria-label="Search the log" autocomplete="off">
          <span class="muted act-count" id="act-count"></span>
          <label class="act-tech"><input type="checkbox" id="act-tech" role="switch"> Show technical details</label>
        </div>
        <div id="act-list" class="act-list"></div>
      </section>`;
    const actions = el.parentElement?.querySelector('[data-page-actions]');
    (actions || el).insertAdjacentHTML('afterbegin', `<button class="btn" id="act-download">${icons.download}Download log</button>`);
    const list = $('#act-list', el);
    const open = (ev) => { const r = ev.target.closest('.has-job'); if (r) openJob(r.dataset.jobTitle, r.dataset.jobCo); };
    list.addEventListener('click', open);
    list.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') open(ev); });
    el.querySelectorAll('[data-f]').forEach((b) => b.addEventListener('click', () => { filter = b.dataset.f; syncFilters(); draw(this.state); }));
    $('#act-q', el).addEventListener('input', (e) => { query = e.target.value; draw(this.state); });
    $('#act-tech', el).addEventListener('change', (e) => { technical = e.target.checked; draw(this.state); });
    (el.parentElement || el).querySelector('#act-download').addEventListener('click', () => {
      const text = ((this.state && this.state.log) || []).join('\n');
      if (!text) { toast('The log is empty'); return; }
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
      a.download = `job-bot-log-${new Date().toISOString().slice(0, 10)}.txt`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
  },
  onOpen() {
    filter = 'all'; query = ''; technical = false;
    $('#act-q', el).value = ''; $('#act-tech', el).checked = false; syncFilters();
  },
  onShow() { lastLog = ''; draw(this.state); },
  onState(s) {
    this.state = s;
    const now = (s.log || []).join('\n') + (s.running ? '1' : '0');
    if (now === lastLog) return;  // redraw only when something new arrived, so the page never jumps while you read
    lastLog = now;
    draw(s);
  },
};
