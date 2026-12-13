// AutoApply extension: takes the Easy Apply jobs waiting in AutoApply and applies to them in a Chrome tab, with the
// LinkedIn login of this Chrome. AutoApply (the server) decides what to fill on each page; this does the clicks.
importScripts('snapshot.js', 'page.js');

const STEP_LIMIT = 60;
const state = { running: false, stop: false, status: 'Idle', job: null, applied: 0, log: [] };

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const outbox = [];  // log lines not yet sent to the Dashboard

function log(line) {
  state.log.push(`${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} ${line}`);
  state.log = state.log.slice(-40);
  outbox.push(line);
}

function setStatus(text) {
  state.status = text;
  log(text);
  checkIn();  // the Dashboard shows what the extension is doing, and its log
}

async function settings() {
  return chrome.storage.local.get(['site', 'key', 'show']);
}

// ---------- working with the Dashboard ----------
// Every minute (and on every status change) the extension tells AutoApply what it is doing. The answer says whether
// to start (Start on the Dashboard, or a daily run that finished searching) or to stop (Stop on the Dashboard).
async function checkIn() {
  const { key } = await settings();
  if (!key) return;
  try {
    const lines = outbox.splice(0, outbox.length);
    const order = await api('/api/ext/heartbeat', { method: 'POST', json: { running: state.running, status: state.status, lines, version: chrome.runtime.getManifest().version } })
      .catch((e) => { outbox.unshift(...lines); throw e; });
    if (order.stop && state.running) { state.stop = true; log('Stop pressed on the Dashboard.'); }
    if (order.start && !state.running) { log('Start pressed on the Dashboard (or the daily run finished searching).'); runQueue(); }
  } catch (e) {
    // AutoApply unreachable for a moment: the next check-in tries again
  }
}

// A wait that ends early when Stop is pressed.
async function pause(seconds) {
  for (let i = 0; i < seconds && !state.stop; i += 1) {
    if (i % 5 === 4) await checkIn();
    await sleep(1000);
  }
}

async function api(path, { method = 'GET', json } = {}) {
  const { site, key } = await settings();
  if (!site || !key) throw new Error('Not connected to AutoApply');
  const r = await fetch(site + path, {
    method,
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
    body: json ? JSON.stringify(json) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) throw new Error('AutoApply did not accept the connection key. Connect again from the Setup page.');
  if (!r.ok) throw new Error(data.detail || `AutoApply answered ${r.status}`);
  return data;
}

// ---------- the LinkedIn window ----------

// The extension's own LinkedIn tab. Chrome stops this background worker when it is idle for about 30 seconds
// (between applications, for example), and clears session storage when the extension is reloaded or updated, so
// the tab is remembered in local storage: every job reuses the same window and tab instead of opening a new one.
// Tab numbers start again when Chrome starts, so it is forgotten then (it could be one of your tabs by now).
async function workTab() {
  const { workTabId } = await chrome.storage.local.get('workTabId');
  return workTabId ? chrome.tabs.get(workTabId).catch(() => null) : null;
}

chrome.runtime.onStartup.addListener(() => chrome.storage.local.remove('workTabId'));

// LinkedIn opens some links and buttons in a new tab (a company page, a policy link, an Apply button). A tab opened
// from the extension's own tab is closed at once, so it stays one tab. Tabs you open yourself are never touched.
chrome.tabs.onCreated.addListener(async (tab) => {
  const work = await workTab();
  if (!work || tab.id === work.id) return;
  if (tab.openerTabId === work.id) {
    await chrome.tabs.remove(tab.id).catch(() => {});
    log('Closed a tab LinkedIn opened; AutoApply keeps to one tab.');
  }
});

// Light on your laptop: the work tab loads LinkedIn without pictures, video or web fonts (AutoApply reads only the
// forms and text) and is muted. Only that tab; your own LinkedIn tabs look as usual.
const LIGHT_RULE = 1;
async function lighten(tabId) {
  await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [LIGHT_RULE], addRules: [{ id: LIGHT_RULE,
    priority: 1, action: { type: 'block' }, condition: { tabIds: [tabId], resourceTypes: ['image', 'media', 'font'] } }] })
    .catch(() => {});
  await chrome.tabs.update(tabId, { muted: true }).catch(() => {});
}

// Between applications the work tab waits on a blank page, so LinkedIn's scripts are not running the whole pause.
async function rest() {
  const tab = await workTab();
  if (tab) await chrome.tabs.update(tab.id, { url: 'about:blank' }).catch(() => {});
}

// Everything happens in a window of its own, behind yours and minimized unless "Show the LinkedIn tab" is on:
// your own tabs and focus are never touched.
async function openJob(url, show) {
  let tab = await workTab();
  if (tab) {
    await chrome.windows.update(tab.windowId, { state: show ? 'normal' : 'minimized' }).catch(() => {});
  } else {
    const win = await chrome.windows.create({ url: 'about:blank', focused: false, state: show ? 'normal' : 'minimized' });
    [tab] = win.tabs;
  }
  await chrome.storage.local.set({ workTabId: tab.id });
  await lighten(tab.id);  // before LinkedIn loads in it
  tab = await chrome.tabs.update(tab.id, { url });
  await waitForLoad(tab.id);
  await sleep(3000);  // LinkedIn fills the page in after it loads
  return tab.id;
}

// When the queue is done, the extension's LinkedIn window is closed (only that window; yours stay as they are).
async function closeWorkTab() {
  const tab = await workTab();
  await chrome.storage.local.remove('workTabId');
  await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [LIGHT_RULE] }).catch(() => {});
  if (!tab) return;
  const win = await chrome.windows.get(tab.windowId, { populate: true }).catch(() => null);
  if (win && win.tabs.length === 1) await chrome.windows.remove(win.id).catch(() => {});
  else await chrome.tabs.remove(tab.id).catch(() => {});
}

async function visit(tabId, url, wait = 3000) {
  await chrome.tabs.update(tabId, { url });
  await waitForLoad(tabId);
  await sleep(wait);
}

function waitForLoad(tabId, timeout = 30000) {
  return new Promise((resolve) => {
    const done = () => { chrome.tabs.onUpdated.removeListener(listener); clearTimeout(timer); resolve(); };
    const listener = (id, info) => { if (id === tabId && info.status === 'complete') done(); };
    const timer = setTimeout(done, timeout);
    chrome.tabs.onUpdated.addListener(listener);
    // It may have finished loading before this started listening: then waiting for the event would take the whole
    // timeout. The blank page the tab rests on between jobs never counts as the page that was asked for.
    chrome.tabs.get(tabId).then((t) => { if (t.status === 'complete' && !t.pendingUrl && t.url !== 'about:blank') done(); }, done);
  });
}

// Runs one of the page.js functions in the tab. Chrome very rarely leaves such a call unanswered (when the page opens
// or loses a tab at that moment); after RUN_LIMIT the job ends as failed and the queue goes on, instead of freezing.
const RUN_LIMIT = 30000;
const SLOW_PER_ACTION = 6000;  // filling many boxes takes longer, and Chrome slows pages in a minimized window
// LinkedIn sometimes reloads the page (or its frame) right as a step runs: Chrome then says "Frame with ID 0 was
// removed". That is not the job's fault: wait for the page to settle and run the step again (twice at most).
const PAGE_SWAPPED = /Frame with ID \d+ was removed|No frame with id|frame was removed|document was unloaded|page was navigated/i;
const NO_ANSWER = 'the LinkedIn page did not answer';
const READ_ONLY = [JOBBOT_PAGE_STATE, JOBBOT_DIALOG_OPEN, JOBBOT_SNAPSHOT];
async function run(tabId, func, ...args) {
  for (let attempt = 0; ; attempt += 1) {
    let timer;
    const limit = RUN_LIMIT + (func === JOBBOT_ACT ? SLOW_PER_ACTION * ((args[0] || []).length) : 0);
    const late = new Promise((_, fail) => { timer = setTimeout(() => fail(new Error(NO_ANSWER)), limit); });
    try {
      const [res] = await Promise.race([chrome.scripting.executeScript({ target: { tabId }, func, args }), late]);
      return res ? res.result : undefined;
    } catch (e) {
      // Only reading the page: asking once more does no harm. Filling and clicking are never repeated blindly.
      if (attempt < 1 && String(e && e.message || e) === NO_ANSWER && READ_ONLY.includes(func)) {
        log('The LinkedIn page did not answer; asking once more ...');
        continue;
      }
      if (attempt >= 2 || !PAGE_SWAPPED.test(String(e && e.message || e))) throw e;
      log('The LinkedIn page reloaded during a step; trying that step again ...');
      await waitForLoad(tabId, 15000);
      await sleep(1500);
    } finally {
      clearTimeout(timer);
    }
  }
}

// LinkedIn fills the job page in over a few seconds, and draws little in a minimized window: wait for the Apply
// button, and if it never shows, bring the window up (without taking focus) and look again.
async function readJobPage(tabId, show) {
  let page;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    for (let i = 0; i < 12; i += 1) {
      page = await run(tabId, JOBBOT_PAGE_STATE);
      if (page.signedOut || page.easy || page.external || page.closed || page.applied) return page;
      await sleep(1000);
    }
    if (attempt) break;
    // Not loaded properly, or not drawn in a minimized window: open the window (without focus) and reload once.
    const tab = await chrome.tabs.get(tabId);
    if (!show) await chrome.windows.update(tab.windowId, { state: 'normal', focused: false }).catch(() => {});
    log('The job page did not show its Apply button; loading it again.');
    await chrome.tabs.reload(tabId);
    await waitForLoad(tabId);
    await sleep(3000);
  }
  return page;
}

// Opens the Easy Apply form. LinkedIn's button sometimes does nothing (its script not ready, or a minimized window):
// then the page is loaded once more, in a window that is open but never takes the focus, and the button clicked again.
async function openForm(tabId, show) {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    if (attempt) {
      log('The Easy Apply form did not open; loading the page again and trying once more.');
      const tab = await chrome.tabs.get(tabId);
      if (!show) await chrome.windows.update(tab.windowId, { state: 'normal', focused: false }).catch(() => {});
      await chrome.tabs.reload(tabId);
      await waitForLoad(tabId);
      await sleep(3000);
      if (!(await readJobPage(tabId, show)).easy) return false;
    }
    await run(tabId, JOBBOT_CLICK_EASY_APPLY);
    for (let i = 0; i < 20; i += 1) {
      await sleep(500);
      if (await run(tabId, JOBBOT_DIALOG_OPEN)) return true;
    }
  }
  return false;
}

// ---------- one application ----------

async function applyOne(next, show) {
  const { session, job } = next;
  state.job = `${job.title} @ ${job.company}`;
  setStatus(`Applying: ${state.job}`);
  const finish = (status, reason = '') => api('/api/ext/finish', { method: 'POST', json: { session, status, reason } });
  let tabId;
  try {
    tabId = await openJob(job.url, show);
    const page = await readJobPage(tabId, show);
    if (page.signedOut) {
      await finish('signed_out', `LinkedIn showed ${page.url}`);
      return 'signed_out';
    }
    await api('/api/ext/signed-in', { method: 'POST' });
    if (page.closed) return (await finish('closed', 'no longer accepting applications')).status;
    // LinkedIn sent the tab somewhere else (a removed posting goes back to the jobs list): the job is gone.
    const jobId = (job.url.match(/\/jobs\/view\/(\d+)/) || [])[1];
    if (jobId && !page.easy && !page.external && !page.url.includes(jobId)) {
      return (await finish('closed', 'the job is no longer on LinkedIn')).status;
    }
    if (page.applied) return (await finish('closed', 'already applied on LinkedIn')).status;
    if (!page.easy && page.external) return (await finish('external', 'applies on the company site')).status;
    if (!page.easy) {
      const seen = page.buttons.length ? ` (saw: ${page.buttons.join(', ')})` : page.seen ? ` (the job panel shows: ${page.seen})` : page.title ? ` (page: ${page.title})` : '';
      return (await finish('failed', `no Easy Apply button on the job page${seen}`)).status;
    }

    if (!(await openForm(tabId, show))) return (await finish('failed', 'the Easy Apply form did not open')).status;

    let results = [];
    let files = null;
    for (let i = 0; i < STEP_LIMIT; i += 1) {
      await checkIn();  // Stop on the Dashboard is heard at the next step
      if (state.stop) return (await finish('scored', 'stopped')).status;
      await sleep(1200);
      const snap = await run(tabId, JOBBOT_SNAPSHOT, { maxElements: 150, maxText: 3000 });
      const reply = await api('/api/ext/step', { method: 'POST', json: { session, snapshot: snap, results } });
      if (reply.status) {
        log(`${reply.status}: ${reply.reason || ''}`);
        if (reply.status === 'applied') await readRecruiter(tabId, next);
        return reply.status;
      }
      const actions = reply.actions || [];
      // Files are fetched once, when a step first needs them: the resume, and the profile photo for photo fields
      const needs = (kind) => actions.some((a) => a.type === 'upload' && (kind === 'photo' ? a.file === 'photo'
        : !['cover_letter', 'photo'].includes(a.file)));
      files = files || {};
      if (!files.resume && needs('resume')) files.resume = await api(`/api/ext/resume/${encodeURIComponent(session)}`);
      if (!files.photo && needs('photo')) files.photo = await api(`/api/ext/photo/${encodeURIComponent(session)}`);
      results = await run(tabId, JOBBOT_ACT, actions, files);
    }
    return (await finish('failed', `stopped after ${STEP_LIMIT} steps`)).status;
  } catch (e) {
    const reason = String(e && e.message || e);
    if (unreachable(e)) {
      // AutoApply did not answer (restarting, or the network dropped): not this job's fault, so it goes back in the
      // queue without using one of its tries, once AutoApply answers again.
      log('Lost the connection to AutoApply; waiting for it to answer again ...');
      if (!(await waitForJobBot(120))) return 'offline';
      await finish('scored', 'the connection to AutoApply dropped; it is tried again').catch(() => {});
      return 'retry';
    }
    log(`Problem: ${reason}`);
    await finish('failed', reason.includes('No tab') ? 'the LinkedIn tab was closed' : reason.slice(0, 200)).catch(() => {});
    return 'failed';
  } finally {
    state.job = null;
  }
}

// fetch() rejects with a TypeError ("Failed to fetch") only when AutoApply could not be reached at all.
const unreachable = (e) => e instanceof TypeError && /fetch|network/i.test(e.message);

// Waits up to `seconds` for AutoApply to answer again; false if it does not (or Stop is pressed).
async function waitForJobBot(seconds) {
  for (let waited = 0; waited < seconds && !state.stop; waited += 5) {
    await sleep(5000);
    try { await api('/api/ext/me'); return true; } catch (e) { if (!unreachable(e)) return true; }
  }
  return false;
}

// ---------- the recruiter, read with this Chrome's LinkedIn login ----------

// After applying: the job's hiring team, their profile, contact info and recent posts, the company website and
// recent hiring posts. AutoApply finds the recruiter's email in them and sends the note.
async function readRecruiter(tabId, next) {
  if (!next.recruiter || !next.recruiter.enabled) return;
  const { job } = next;
  setStatus(`Looking for the recruiter at ${job.company}`);
  const pages = { team: [], website: '', posts: '' };
  try {
    await visit(tabId, job.url);
    const found = await run(tabId, JOBBOT_HIRING_TEAM);
    for (const person of found.team) {
      if (state.stop) break;
      await visit(tabId, `${person.profile}/`);
      person.about = await run(tabId, JOBBOT_TEXT, 'main');
      await visit(tabId, `${person.profile}/overlay/contact-info/`);
      person.contact = await run(tabId, JOBBOT_TEXT, '[role=dialog]');
      await visit(tabId, `${person.profile}/recent-activity/all/`, 4000);
      person.posts = (await run(tabId, JOBBOT_TEXT, 'main')).slice(0, 8000);
      pages.team.push(person);
    }
    const slug = (found.company.match(/\/company\/([^/?#]+)/) || [])[1];
    if (slug && !state.stop) {
      await visit(tabId, `https://www.linkedin.com/company/${slug}/about/`);
      pages.website = await run(tabId, JOBBOT_COMPANY_WEBSITE);
    }
    if (next.recruiter.posts && job.company && !state.stop) {
      const q = encodeURIComponent(`"${job.company}" hiring`);
      await visit(tabId, `https://www.linkedin.com/search/results/content/?keywords=${q}&datePosted=%22past-month%22&sortBy=%22date_posted%22`, 4000);
      for (let i = 0; i < 2; i += 1) { await run(tabId, () => window.scrollBy(0, 3000)); await sleep(1500); }
      pages.posts_url = (await run(tabId, () => location.href)) || '';
      pages.post_list = await run(tabId, JOBBOT_POSTS).catch(() => []);
      pages.posts = await run(tabId, JOBBOT_TEXT, 'main');
    }
  } catch (e) {
    log(`Recruiter look-up stopped early: ${String(e && e.message || e).slice(0, 120)}`);
  }
  await api('/api/ext/contacts', { method: 'POST', json: { job_id: job.job_id, linkedin: pages } })
    .catch((e) => log(`Recruiter details not sent: ${e.message}`));
}

// ---------- the queue ----------

async function runQueue() {
  if (state.running) return;
  state.running = true;
  state.stop = false;
  try {
    const { show } = await settings();
    const me = await api('/api/ext/me');
    setStatus(`Started: ${me.applied_today}/${me.cap} applied today, ${me.queued} waiting`);
    const [low, high] = me.delay_seconds || [20, 60];
    let dropped = 0;  // connection drops in a row
    while (!state.stop) {
      const next = await api('/api/ext/next', { method: 'POST' });
      if (!next.job) { setStatus(next.reason); break; }
      const status = await applyOne(next, show);
      if (status === 'applied') { state.applied += 1; chrome.action.setBadgeText({ text: String(state.applied) }); }
      if (status === 'signed_out') { setStatus('Sign in to LinkedIn in this Chrome, then press Start.'); break; }
      if (status === 'paused') { setStatus('Paused: the AI could not answer right now (the reason is just above). The job stays in the queue.'); break; }
      if (status === 'offline') { setStatus('Stopped: AutoApply is not answering. Press Start once it is back (daily runs start by themselves).'); break; }
      dropped = status === 'retry' ? dropped + 1 : 0;
      if (dropped >= 3) { setStatus('Stopped: the connection to AutoApply keeps dropping. Press Start to try again.'); break; }
      if (state.stop) break;
      const wait = Math.round(low + Math.random() * (high - low));  // a human-like pause between applications
      setStatus(`${status === 'applied' ? 'Applied' : status === 'retry' ? 'Back in the queue'
        : `Finished (${status})`}: ${next.job.title}. Next job in ${wait} s.`);
      await rest();
      await pause(wait);
    }
    if (state.stop) setStatus('Stopped.');
  } catch (e) {
    setStatus(`Stopped: ${e.message}`);
  } finally {
    state.running = false;
    await closeWorkTab();
    checkIn();
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.cmd === 'checkin') { checkIn().then(() => reply({ ok: true })); }
  else if (msg.cmd === 'disconnect') {
    state.stop = true;
    api('/api/ext/disconnect', { method: 'POST' }).catch(() => {}).finally(() => reply({ ok: true }));
  } else if (msg.cmd === 'stop') { state.stop = true; reply({ ok: true }); }
  else if (msg.cmd === 'state') reply({ ...state });
  else if (msg.cmd === 'me') api('/api/ext/me').then((me) => reply({ me }), (e) => reply({ error: e.message }));
  return true;
});

chrome.alarms.create('jobbot-check-in', { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((alarm) => { if (alarm.name === 'jobbot-check-in') checkIn(); });
chrome.runtime.onStartup.addListener(checkIn);
