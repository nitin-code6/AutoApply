// App entry: builds the shell, mounts every page once, routes by #hash, and feeds live state to components.
import { $, esc } from './lib/dom.js';
import { api, toast } from './lib/api.js';
import { bindToggle } from './lib/theme.js';
import { getState, refresh, startPolling, subscribe } from './lib/store.js';
import { renderSidebar, setActive, setBadge, setExtension, showOwnerPages } from './components/Sidebar.js';
import { initPalette } from './components/CommandPalette.js';
import { initNotifications } from './components/Notifications.js';
import { current as currentTheme } from './lib/theme.js';
import { renderExtensionUpdate } from './components/ExtensionUpdate.js';
import { icons } from './components/icons.js';
import DashboardPage from './pages/DashboardPage.js';
import ActivityPage from './pages/ActivityPage.js';
import ResumesPage from './pages/ResumesPage.js';
import QuestionsPage from './pages/QuestionsPage.js';
import JobsPage from './pages/JobsPage.js';
import TrackerPage from './pages/TrackerPage.js';
import ContactsPage from './pages/ContactsPage.js';
import ProfilePage from './pages/ProfilePage.js';
import SetupPage from './pages/SetupPage.js';
import SettingsPage from './pages/SettingsPage.js';
import HelpPage from './pages/HelpPage.js';
import AdminPage from './pages/AdminPage.js';
import CommunityPage from './pages/CommunityPage.js';
import './components/JobDetails.js';  // job titles open the details panel
import './components/ResumeViewer.js';  // "View" on a resume opens it to read here

const PAGES = [DashboardPage, ActivityPage, ResumesPage, JobsPage, TrackerPage, ContactsPage, QuestionsPage, ProfilePage, SetupPage, SettingsPage, CommunityPage, HelpPage, AdminPage];
const sidebar = $('#sidebar');
const pageRoot = $('#page');
const containers = {};
let current = null;
// Pages that list data which changes while you look (the bot, replies, other people); forms are left alone so a
// refresh never throws away what you are typing.
const LIVE = new Set(['dashboard', 'activity', 'jobs', 'tracker', 'contacts', 'questions', 'community', 'admin']);

// Owner-only pages (Admin) never open for anyone else, even typed into the address bar. Before the account is
// known the page waits; the status that follows sends a non-owner back to the Home page.
const notAllowed = (id) => PAGES.find((p) => p.id === id)?.ownerOnly && getState()?.user && !getState().user.is_owner;

function navigate(id) {
  if (!containers[id] || notAllowed(id)) id = 'dashboard';
  if (location.hash !== `#${id}`) history.replaceState(null, '', `#${id}`);
  const opened = current?.id !== id;
  current = PAGES.find((p) => p.id === id);
  // Sorting, filters, tabs and searches are choices for the moment: a page you open starts on its defaults.
  // (Refresh keeps what you set; how a page looks, such as row height or Board/List, is remembered.)
  if (opened) current.onOpen?.();
  if (opened) document.querySelectorAll('.rv-overlay').forEach((o) => (o.closePanel ? o.closePanel() : o.remove()));  // a side panel belongs to the page it opened on
  Object.entries(containers).forEach(([pid, c]) => (c.hidden = pid !== id));
  setActive(sidebar, id);
  $('#page-title').textContent = current.title;
  $('#refresh').hidden = !LIVE.has(id);
  current.onShow?.();
  if (getState()) current.onState?.(getState());  // the latest status at once (updates arrive only on a change)
  window.scrollTo(0, 0);
}

// The bot's live status in the top bar, on every page: what it is doing, and Stop (or Start when idle).
let stopping = false;
const MODE = { run: 'Searching and applying', discover: 'Searching LinkedIn', apply: 'Applying', hourly: 'Checking for new jobs' };
function nextRun(s) {
  const times = (s.schedule && s.schedule.enabled && s.schedule.times) || [];
  if (!times.length) return '';
  const now = new Date(), hm = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  return [...times].sort().find((t) => t > hm) || [...times].sort()[0];
}
function renderStatus(s) {
  const pill = $('#status-pill');
  if (s.offline) {
    pill.className = 'live-status warn';
    pill.innerHTML = '<span class="live-dot"></span><span class="live-text"><b>Server not reachable</b></span>';
    return;
  }
  const ext = s.extension || {};
  const extRunning = !!ext.running;
  if (stopping && !s.running && !extRunning) stopping = false;
  const applying = (ext.status || '').match(/^Applying: (.+?) @ (.+)$/);
  let text = '';
  if (s.running || extRunning) {
    const what = applying ? `${applying[1]} at ${applying[2]}` : extRunning ? (ext.status || 'in your Chrome') : '';
    text = `<b>${stopping ? 'Stopping' : extRunning && !s.running ? 'Applying' : MODE[s.mode] || 'Working'}</b>${what ? `<span class="live-sub"> · ${esc(what)}</span>` : ''}`;
    pill.className = 'live-status on';
    pill.innerHTML = `<span class="live-spin"></span><span class="live-text">${text}</span>
      <button class="btn btn-sm live-btn live-stop" type="button" ${stopping ? 'disabled' : ''}>${icons.stop}${stopping ? 'Stopping' : 'Stop'}</button>`;
  } else {
    const next = nextRun(s);
    pill.className = 'live-status';
    pill.innerHTML = `<span class="live-dot"></span><span class="live-text"><b>${s.task ? 'Working' : 'Idle'}</b><span class="live-sub">${s.task ? ` · ${esc(s.task)}` : next ? ` · next daily run ${next}` : ''}</span></span>
      ${s.task || s.browser_task ? '' : `<button class="btn btn-sm btn-primary live-btn live-start" type="button">${icons.play}Start</button>`}`;
  }
  setBadge(sidebar, 'questions', s.open_questions);
  setBadge(sidebar, 'jobs', s.jobs_to_apply);  // every job not applied to yet
  setBadge(sidebar, 'contacts', s.whatsapp_ready);
  setExtension(sidebar, s.extension);
}
$('#status-pill').addEventListener('click', async (e) => {
  const stop = e.target.closest('.live-stop'), start = e.target.closest('.live-start');
  if (stop) {
    stopping = true;
    renderStatus(getState());
    try { await api('/api/run/stop', { method: 'POST' }); toast('Stopping. Nothing restarts on its own.'); } catch (err) { stopping = false; toast(err.message, { error: true }); }
    refresh();
  } else if (start) {
    start.disabled = true;
    try { await api('/api/run/start', { json: { mode: 'run' } }); toast('Started. AutoApply works in the background.'); } catch (err) { toast(err.message, { error: true }); start.disabled = false; }
    refresh();
  }
});

renderSidebar(sidebar, PAGES, navigate, () => palette.open());
bindToggle($('#theme'));
const palette = initPalette({
  pages: PAGES,
  navigate: (id) => navigate(id),
  actions: () => {
    const s = getState() || {};
    const busyNow = s.running || (s.extension && s.extension.running);
    const post = (path, body, msg) => async () => { try { await api(path, body ? { json: body } : { method: 'POST' }); toast(msg); } catch (e) { toast(e.message, { error: true }); } refresh(); };
    return [
      busyNow ? { label: 'Stop the bot', icon: icons.stop, run: post('/api/run/stop', null, 'Stopping. Nothing restarts on its own.') }
        : { label: 'Start: search + apply', icon: icons.play, run: post('/api/run/start', { mode: 'run' }, 'Started. AutoApply works in the background.') },
      ...(busyNow ? [] : [{ label: 'Search only', icon: icons.search, run: post('/api/run/start', { mode: 'discover' }, 'Searching in the background…') }]),
      { label: currentTheme() === 'dark' ? 'Switch to light' : 'Switch to dark', icon: icons.settings, run: () => $('#theme').click() },
      { label: 'Open the documentation', icon: icons.book, run: () => window.open('/docs', '_blank', 'noopener') },
    ];
  },
});
const bell = initNotifications($('#bell'), (id) => navigate(id));
$('#bell').innerHTML = icons.bell;

// Refresh: reloads the open page's data; the icon turns while it works (at least a moment, so a click is seen).
$('#refresh').innerHTML = icons.refresh;
$('#refresh').addEventListener('click', async (e) => {
  const b = e.currentTarget;
  if (b.classList.contains('spin')) return;
  b.classList.add('spin');
  try {
    await Promise.all([current?.onShow?.(), new Promise((r) => setTimeout(r, 600))]);
  } finally {
    b.classList.remove('spin');
  }
});

// Account menu: who is signed in, quick links, sign out.
function renderUser(user) {
  if (!user || renderUser.done) return;
  renderUser.done = true;
  const initial = (user.name || user.email).trim().charAt(0).toUpperCase();
  $('#avatar').textContent = initial;
  $('#avatar').title = user.email;
  $('#menu').innerHTML = `
    <div class="menu-head">
      <span class="menu-avatar">${esc(initial)}</span>
      <div class="menu-who"><b>${esc(user.name || 'Your account')}</b><span>${esc(user.email)}</span></div>
      ${user.is_owner ? '<span class="menu-tag">Owner</span>' : ''}
    </div>
    <a href="#settings" class="menu-item" role="menuitem">${icons.settings}Settings</a>
    <a href="#help" class="menu-item" role="menuitem">${icons.help}Help and contact</a>
    <a href="/docs" target="_blank" rel="noopener" class="menu-item" role="menuitem">${icons.book}Documentation<span class="menu-ext">${icons.external}</span></a>
    <div class="menu-sep"></div>
    <button class="menu-item menu-signout" id="signout" role="menuitem">${icons.logout}Sign out</button>`;
  // The sidebar, as in the plan: whose job search this is at the top, and you at the bottom (opens the same menu)
  const first = (user.name || '').trim().split(/\s+/)[0];
  $('#side-ws').textContent = first ? `${first}'s job search` : 'Your job search';
  const who = $('#side-user');
  who.hidden = false;
  who.innerHTML = `<span class="menu-avatar">${esc(initial)}</span><span class="side-user-text"><b>${esc(user.name || user.email)}</b><small>${user.is_owner ? 'Owner' : 'Member'}</small></span>`;
  who.addEventListener('click', (e) => { e.stopPropagation(); $('#avatar').click(); });
  $('#signout').addEventListener('click', async () => {
    await api('/api/auth/logout', { method: 'POST' }).catch(() => {});
    location.assign('/login');
  });
  if (user.is_owner) showOwnerPages(sidebar);
  else if (current?.ownerOnly) navigate('dashboard');  // opened before the account was known
}
$('#avatar').addEventListener('click', (e) => {
  e.stopPropagation();
  const menu = $('#menu');
  menu.hidden = !menu.hidden;
  $('#avatar').setAttribute('aria-expanded', String(!menu.hidden));
});
document.addEventListener('click', () => ($('#menu').hidden = true));
// Each page opens with its name and one line on what it is for (Home has its own greeting instead).
const PAGE_SUB = {
  activity: 'Everything the bot did, newest first. Click an event to open its job.',
  jobs: 'Every job the bot kept. Click a job for details; tick jobs to act on many at once.',
  tracker: 'Where every application stands. Drag a card when you hear back; replies in Gmail move cards on their own.',
  contacts: 'Recruiters and hiring managers found for your jobs. Never guessed.',
  questions: 'Answer once; the bot reuses your answer on every form that asks the same thing.',
  resumes: 'Each resume searches for its own job titles. Every job is scored against all of them.',
  profile: 'Facts used on every application form. Asked once, never guessed.',
  setup: 'Three steps, once. Each one turns green when it works.',
  settings: 'How much the bot does, and when.',
  community: 'Ideas, wins and problems from everyone using AutoApply.',
  admin: 'Everyone signed up here: activity and what is connected. Never keys, passwords or resumes.',
};
for (const page of PAGES) {
  const c = document.createElement('div');
  c.hidden = true;
  pageRoot.appendChild(c);
  containers[page.id] = c;
  let body = c;
  if (PAGE_SUB[page.id]) {
    c.innerHTML = `<div class="page-head"><div><h1>${esc(page.title)}</h1><p>${esc(PAGE_SUB[page.id])}</p></div>
      <div class="page-head-actions" data-page-actions></div></div><div class="page-body"></div>`;
    body = c.querySelector('.page-body');
  }
  page.mount(body, navigate);
}

let lastError = null;
subscribe((s) => {
  renderStatus(s);
  bell.update(s);
  renderUser(s.user);
  renderExtensionUpdate($('#extension-update'), s);
  for (const page of PAGES) if (page.onState && !containers[page.id].hidden) page.onState(s);
  if (s.task_error && s.task_error !== lastError) {
    lastError = s.task_error;
    toast(s.task_error, { error: true });
  }
});

window.addEventListener('hashchange', () => navigate(location.hash.slice(1)));
navigate(location.hash.slice(1) || 'dashboard');
startPolling(2000);
