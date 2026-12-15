// HR / recruiter contacts found for each job: emails (sent automatically), phone numbers (send the prepared
// WhatsApp message with one click), and the recruiter's LinkedIn profile.
import { api, toast } from '../lib/api.js';
import { $, $$, esc, timeAgo } from '../lib/dom.js';
import { icons } from '../components/icons.js';
import { pager } from '../components/Pager.js';
import { sendMail, sendMailButton } from '../components/JobDetails.js';

let el;
const pages = pager('contacts', draw);

const STATUS = { sent: 'status-applied', failed: 'status-failed', ready: 'status-needs_answer' };
const JOB_STATE = { manual: 'to apply yourself', scored: 'waiting for the extension', needs_answer: 'waiting for your answer',
  failed: 'not applied (failed)', skipped: 'skipped' };

function waLink(number, text) {
  return `https://wa.me/${number.replace(/\D/g, '')}?text=${encodeURIComponent(text || '')}`;
}

// Where a contact was found. One found in a LinkedIn post before its link was kept: the same search the extension
// read it from (the company's hiring posts of the past month), where the post is (LinkedIn can't search numbers).
function sourceUrl(c, company) {
  if (c.source_url) return c.source_url;
  if (c.source !== 'LinkedIn post' || !company) return '';
  return `https://www.linkedin.com/search/results/content/?keywords=${encodeURIComponent(`"${company}" hiring`)}`
    + '&datePosted=%22past-month%22&sortBy=%22date_posted%22';
}

let filter = 'all', query = '';
let groups = [];          // one per company: its jobs and every contact found for them
const opened = new Set();  // companies whose other contacts are open

// What each contact is now: emailed, ready to send, a WhatsApp note waiting, or only a profile to open.
function contactState(c, msg) {
  if (c.left) return ['left', 'off', /^could not be reached/.test(c.left) ? 'Email bounced' : 'Left the role'];
  if (c.kind === 'email' && msg?.status === 'sent') return ['emailed', 'ok', 'Emailed'];
  if (c.kind === 'email' && msg?.status === 'failed') return ['ready', 'bad', 'Not sent'];
  if (c.kind === 'email') return ['ready', c.auto_send ? 'acc' : 'warn', c.auto_send ? 'Ready to send' : 'Not verified'];
  if (c.kind === 'phone') return msg?.status === 'sent' ? ['whatsapp', 'ok', 'WhatsApp sent'] : ['whatsapp', 'warn', 'WhatsApp ready'];
  return ['profile', 'off', 'No email found'];
}
// Which contact leads a company's row: one already emailed, then a verified email ready to send, then the rest.
const RANK = (r) => (r.kind === 'left' ? 6 : r.kind === 'emailed' ? 0 : r.kind === 'ready' ? (r.tone === 'acc' ? 1 : r.tone === 'warn' ? 2 : 3) : r.kind === 'whatsapp' ? 4 : 5);
const jobState = (job) => (job.status === 'applied' ? `applied ${timeAgo(job.applied_at)}` : JOB_STATE[job.status] || 'not applied yet');

// Companies, newest first; inside each, every contact once (the same address found for two jobs shows once).
function group(jobs) {
  const by = new Map();
  for (const job of jobs) {
    const name = (job.company || 'Unknown company').trim();
    const key = name.toLowerCase();
    if (!by.has(key)) by.set(key, { company: name, jobs: [], contacts: new Map() });
    const g = by.get(key);
    g.jobs.push(job);
    for (const c of job.contacts) {
      const msg = job.messages.find((m) => m.recipient.toLowerCase() === c.value.toLowerCase());
      const [kind, tone, label] = contactState(c, msg);
      const r = { job, c, msg, kind, tone, label };
      const id = `${c.kind}:${c.value.toLowerCase()}`;
      const had = g.contacts.get(id);
      if (!had || RANK(r) < RANK(had)) g.contacts.set(id, r);
    }
  }
  return [...by.values()].map((g) => ({ ...g, contacts: [...g.contacts.values()].sort((a, b) => RANK(a) - RANK(b)) }));
}

function action(r) {
  const { c, msg, job } = r;
  if (c.kind === 'email' && msg?.status === 'sent') return `<button class="btn btn-sm" data-details="${esc(job.job_id)}">View email</button>`;
  if (c.left) return '';  // they said they left: AutoApply does not email them
  if (c.kind === 'email') {
    const send = sendMailButton(c).replace('class="btn btn-sm"', 'class="btn btn-sm btn-primary"')
      .replace('data-sendmail=', `data-job="${esc(job.job_id)}" data-sendmail=`);
    return `<a class="btn btn-sm" href="mailto:${esc(c.value)}" title="Write your own email">Write</a>${send}`;
  }
  if (c.kind === 'phone') {
    const text = msg?.body || '';
    return `${text ? `<button class="btn btn-sm" data-copy="${esc(text)}">${icons.copy} Copy note</button>` : ''}
      <a class="btn btn-sm btn-primary" target="_blank" rel="noopener" href="${waLink(c.value, text)}" data-wa="${msg?.id || ''}">WhatsApp</a>`;
  }
  return `<a class="btn btn-sm" target="_blank" rel="noopener" href="${esc(c.value)}">${icons.external} Open profile</a>`;
}

// One contact: who, the address (and where it was found), its state and what you can do.
function contactHtml(r, company) {
  const { c } = r;
  const person = c.name || (c.kind === 'phone' ? 'Phone number' : c.kind === 'linkedin' ? 'LinkedIn profile' : 'Hiring inbox');
  const icon = c.kind === 'email' ? icons.mail : c.kind === 'phone' ? icons.phone : icons.external;
  const src = sourceUrl(c, company);
  const found = /^https?:\/\//.test(src)
    ? `<a target="_blank" rel="noopener" href="${esc(src)}" title="Open where this was found">${esc(c.source || 'Link')}</a>` : esc(c.source || '');
  return `<div class="ct-contact">
    <div class="ct-who"><b>${esc(person)}</b>${c.title ? `<span>${esc(c.title.slice(0, 60))}</span>` : ''}</div>
    <div class="ct-addr"><span class="ct-chip" title="${esc(c.value)}">${icon}<span>${esc(c.kind === 'linkedin' ? 'LinkedIn profile' : c.value)}</span></span>
      ${found ? `<span class="ct-found">found in ${found}</span>` : ''}</div>
    <div class="ct-state"><span class="st st-${r.tone}">${esc(r.label)}</span>${r.c.left ? `<span class="ct-left">They ${esc(r.c.left)}; AutoApply will not email them again</span>` : r.msg?.error ? `<span class="ct-err">${esc(r.msg.error)}</span>` : ''}</div>
    <div class="ct-act">${action(r)}</div></div>`;
}

function groupHtml(g, list) {
  const key = g.company.toLowerCase();
  const open = opened.has(key);
  const [lead, ...rest] = list;
  const titles = g.jobs.slice(0, 3).map((j) => `<a href="${esc(j.url)}" data-details="${esc(j.job_id)}">${esc(j.title)}</a> <span class="ct-jobstate">· ${esc(jobState(j))}</span>`).join('<span class="ct-sep">,</span> ');
  return `<article class="ct-company${open ? ' open' : ''}">
    <div class="ct-head"><span class="co-tile" aria-hidden="true">${esc(g.company.charAt(0).toUpperCase())}</span>
      <div class="ct-name"><b>${esc(g.company)}</b>
        <span class="ct-jobs">${titles}${g.jobs.length > 3 ? ` +${g.jobs.length - 3} more` : ''}</span></div>
      <span class="ct-count">${g.contacts.length} ${g.contacts.length === 1 ? 'contact' : 'contacts'}</span></div>
    ${contactHtml(lead, g.company)}
    ${rest.length ? `<button type="button" class="ct-more" data-toggle="${esc(key)}" aria-expanded="${open}">${open ? 'Hide' : 'Show'} ${rest.length} more ${rest.length === 1 ? 'contact' : 'contacts'}${icons.chevron || ''}</button>
      <div class="ct-rest"${open ? '' : ' hidden'}>${rest.map((r) => contactHtml(r, g.company)).join('')}</div>` : ''}
  </article>`;
}

async function load() {
  try {
    const data = await api('/api/contacts');
    const s = data.settings;
    const actions = el.parentElement?.querySelector('[data-page-actions]');
    if (actions) {
      actions.innerHTML = `<span class="chip">${icons.mail}${data.sent_today} of ${s.daily_cap} emails sent today${s.enabled ? '' : ' · off'}</span>
        <a class="btn" href="#settings">${icons.settings || ''}Email settings</a>`;
    }
    groups = group(data.jobs);
    draw();
  } catch (e) {
    toast(e.message, { error: true });
  }
}

// The companies for the chosen filter and search, one page at a time. A filter keeps a company when any of its
// contacts matches, and leads with that contact.
function draw() {
  const has = (g, k) => g.contacts.some((r) => r.kind === k);
  $$('[data-ct-filter]', el).forEach((b) => {
    const k = b.dataset.ctFilter;
    b.classList.toggle('on', k === filter);
    b.querySelector('i').textContent = k === 'all' ? groups.length : groups.filter((g) => has(g, k)).length;
  });
  const t = query.toLowerCase();
  const text = (g) => `${g.company} ${g.jobs.map((j) => j.title).join(' ')} ${g.contacts.map((r) => `${r.c.name || ''} ${r.c.value}`).join(' ')}`.toLowerCase();
  const shown = groups.filter((g) => (filter === 'all' || has(g, filter)) && (!t || text(g).includes(t)));
  const order = (g) => (filter === 'all' ? g.contacts : [...g.contacts.filter((r) => r.kind === filter), ...g.contacts.filter((r) => r.kind !== filter)]);
  $('#ct-list', el).innerHTML = shown.length ? pages.slice(shown, `${filter}|${t}`).map((g) => groupHtml(g, order(g))).join('')
    : `<p class="empty">${groups.length ? 'No company matches.' : `No contacts yet. After each Easy Apply the bot looks for the recruiter's email
      and phone in the job post, the job poster's LinkedIn profile and posts, and the company website.`}</p>`;
  $$('[data-toggle]', el).forEach((b) => b.addEventListener('click', () => {
    const k = b.dataset.toggle;
    if (opened.has(k)) opened.delete(k); else opened.add(k);
    draw();
  }));
  $$('[data-sendmail]', el).forEach((b) => b.addEventListener('click', () => sendMail(b.dataset.job, b, load)));
  $$('[data-copy]', el).forEach((b) => b.addEventListener('click', () =>
    navigator.clipboard.writeText(b.dataset.copy).then(() => toast('WhatsApp note copied'))));
  $$('[data-wa]', el).forEach((a) => a.addEventListener('click', () => {
    if (a.dataset.wa) setTimeout(() => api(`/api/outreach/${a.dataset.wa}/sent`, { method: 'POST' }).then(load), 1500);
  }));
}

export default {
  id: 'contacts',
  title: 'HR contacts',
  icon: 'contacts',
  mount(root) {
    el = root;
    el.innerHTML = `<section class="card ct-card">
      <div class="ct-tools"><div class="seg" role="group" aria-label="Show">
          <button type="button" data-ct-filter="all">All <i></i></button><button type="button" data-ct-filter="emailed">Emailed <i></i></button>
          <button type="button" data-ct-filter="ready">Ready <i></i></button><button type="button" data-ct-filter="whatsapp">WhatsApp <i></i></button></div>
        <input type="search" id="ct-q" placeholder="Search companies or people" aria-label="Search companies, people or emails" autocomplete="off"></div>
      <div id="ct-list" class="ct-list"></div>
      <p class="ct-note">One row per company. The best email of each job gets a short note with your resume automatically, once. Send mail sends it to the others too.
        Phone numbers get a ready WhatsApp note. Addresses are never guessed.</p>
      <div id="list"></div></section>`;
    $$('[data-ct-filter]', el).forEach((b) => b.addEventListener('click', () => { filter = b.dataset.ctFilter; draw(); }));
    let typing;
    $('#ct-q', el).addEventListener('input', (e) => { clearTimeout(typing); typing = setTimeout(() => { query = e.target.value.trim(); draw(); }, 200); });
    $('#list', el).after(pages.el);
  },
  onOpen() { filter = 'all'; query = ''; opened.clear(); $('#ct-q', el).value = ''; },
  onShow: load,
  onState(s) {
    if (this._task && !s.task && !el.hidden) load();
    this._task = s.task;
  },
};
