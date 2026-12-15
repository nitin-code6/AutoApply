// One-time setup, with a clear guide for every service. Secret keys are never sent to this page: it only
// knows whether a key is saved, and offers a Test button and a field to replace it.
import { api, busy, toast } from '../lib/api.js';
import { $ } from '../lib/dom.js';
import { getState, subscribe } from '../lib/store.js';
import { field } from '../components/controls.js';
import { icons } from '../components/icons.js';
import { Guide } from '../components/Guide.js';

let el, lastTask = null;

const link = (href, text) => `<a href="${href}" target="_blank" rel="noopener">${text}</a>`;
// How each saved key is tested: one tiny request with that exact key.
const KEY_TESTS = {
  GEMINI_API_KEY: async () => { const r = await api('/api/llm/test?provider=gemini', { method: 'POST' }); return `Working (${r.model})`; },
  GROQ_API_KEY: async () => { const r = await api('/api/llm/test?provider=groq', { method: 'POST' }); return `Working (${r.model})`; },
  HUNTER_API_KEY: async () => {
    const a = await api('/api/hunter/account');
    const left = (x) => (x.available ?? 0) - (x.used ?? 0);
    return `Working: ${left(a.searches)} searches left this month`;
  },
};

// A saved key is shown as "Saved" with a Replace button; the input appears only when there is no key yet or
// you choose to replace it. The key itself never comes back to this page.
const keyInput = (key, label, hint = '') => field(label, `
  <div class="key-field" id="kf-${key}">
    <div class="key-saved" hidden><span class="key-dot"></span><span class="key-text" title="Saved and encrypted"><b>Saved</b><span class="key-enc"> · encrypted</span></span>
      ${KEY_TESTS[key] ? `<button type="button" class="btn btn-sm" data-test-key="${key}">Test</button>` : ''}
      <button type="button" class="btn btn-sm" data-replace="${key}">Replace</button>
      <button type="button" class="btn btn-sm btn-danger" data-delete-key="${key}" data-label="${label}">Delete</button></div>
    <div class="key-result" id="kr-${key}" hidden></div>
    <div class="key-entry"><input id="env-${key}" type="password" autocomplete="off" spellcheck="false" placeholder="Paste the key here">
      <button type="button" class="btn btn-sm btn-ghost" data-cancel="${key}" hidden>Cancel</button></div>
  </div>`, hint);

function showKey(key, saved) {
  const box = $(`#kf-${key}`, el);
  if (!box) return;
  $('.key-saved', box).hidden = !saved;
  $('.key-entry', box).hidden = saved;
  $(`[data-cancel="${key}"]`, box).hidden = true;
  $(`#env-${key}`, el).value = '';
  $(`#env-${key}`, el).placeholder = 'Paste the key here';
}

const section = (id, title, badgeId, guide, body) => `
  <section class="card setup-card" id="sec-${id}">
    <div class="card-head"><h2>${title}</h2><span class="state" id="${badgeId}">Checking</span></div>
    ${guide}
    <div class="setup-form">${body}</div>
  </section>`;

const template = () => '<div class="setup-grid"><div class="setup-main">' +
  section('ai', 'AI model', 'st-ai', Guide({
    purpose: 'Reads job posts, picks your best resume, and fills in application forms.',
    required: true, cost: 'Free', time: '2 minutes',
    steps: [
      `Open ${link('https://aistudio.google.com/apikey', 'Google AI Studio')} and sign in with any Google account.`,
      'Click <b>Create API key</b>. If asked, choose <b>Create API key in new project</b>.',
      'Click the copy button next to the new key.',
      'Paste it into <b>Gemini API key</b> below, click <b>Save</b>, then <b>Test</b>.',
    ],
    tips: [
      'No credit card needed. AutoApply stays inside the free daily limit by itself.',
      `Optional: a free ${link('https://console.groq.com/keys', 'Groq key')} takes over when Gemini's daily limit is reached.`,
    ],
  }), `
    <div class="grid">
      ${field('Provider', `<select id="env-LLM_PROVIDER"><option value="gemini">Google Gemini (recommended)</option><option value="groq">Groq</option><option value="ollama">Ollama (runs on this PC)</option></select>`)}
      ${keyInput('GEMINI_API_KEY', 'Gemini API key')}
      ${keyInput('GROQ_API_KEY', 'Groq API key', 'optional backup')}
    </div>
    <div class="row form-actions"><button class="btn btn-primary" id="save-keys">Save</button>
      <button class="btn" id="test-llm">Test</button><span class="muted" id="llm-result"></span></div>`) +

  section('gmail', 'Gmail', 'st-gmail', Guide({
    purpose: 'Emails recruiters a short note and your resume, from your own Gmail.',
    required: true, cost: 'Free', time: '1 minute',
    steps: [
      'Check your Gmail address below. Click <b>Save</b> if you changed it.',
      'Click <b>Connect Gmail</b> and choose your account.',
      'If Google says the app is not verified: click <b>Advanced</b>, then <b>Go to job-bot</b>.',
      'Allow <b>Send email</b> and click <b>Continue</b>.',
    ],
    tips: [
      'Every email sent is listed on the HR contacts page.',
      'Badge says "Cannot send"? Connect again and allow sending.',
    ],
  }), `
    <div class="grid">${field('Your Gmail address', '<input id="env-APPLY_EMAIL" type="email" placeholder="you@gmail.com">', 'recruiters reply here')}</div>
    <div class="row form-actions"><button class="btn" id="save-email">Save</button>
      <button class="btn btn-primary" id="gmail-connect">Connect Gmail</button><span id="gmail-status" class="muted"></span></div>
    <details class="owner-only" id="creds-box"><summary>App owner: Google Cloud credentials (one time for this installation)</summary>
      <ol class="timeline">
        <li>Open ${link('https://console.cloud.google.com', 'Google Cloud Console')}, create a project named <code>job-bot</code> and select it.</li>
        <li>Search for <b>Gmail API</b> and click <b>Enable</b>.</li>
        <li>Open <b>Google Auth Platform</b>, click Get started, name the app <code>job-bot</code>, choose <b>External</b>, then <b>Publish app</b> under Audience.</li>
        <li>Under <b>Clients</b>, create a <b>Desktop app</b> client and download its JSON file.</li>
        <li>Upload the file here. Every account on this AutoApply can then click Connect Gmail.</li>
      </ol>
      <label class="btn">Upload credentials.json<input id="gmail-creds" type="file" accept=".json" hidden></label>
    </details>`) +

  section('extension', 'Chrome extension', 'st-extension', Guide({
    purpose: 'Applies to Easy Apply jobs in your own Chrome, with your own LinkedIn login. AutoApply never asks for your LinkedIn password.',
    required: true, cost: 'Free', time: '3 minutes',
    steps: [
      'Click <b>Download extension</b> and unzip it. Keep the folder.',
      'Open <code>chrome://extensions</code>, turn on <b>Developer mode</b>, click <b>Load unpacked</b> and pick the folder with <b>manifest.json</b>.',
      'Click the AutoApply icon in Chrome (pin it from the puzzle-piece menu). A AutoApply tab opens.',
      'Click <b>Create connection code</b> below, then <b>Copy</b>. Paste it in that tab and click <b>Connect</b>.',
    ],
    tips: ['It starts when you press <b>Start</b> on the Home page and after each daily search or hourly check. Keep Chrome open and signed in to LinkedIn.',
      'A new code disconnects the old one.'],
  }), `
    <div class="row form-actions"><a class="btn" href="/api/extension.zip" download>Download extension</a>
      <button class="btn btn-primary" id="ext-key">Create connection code</button>
      <button class="btn" id="ext-off" hidden>Disconnect</button></div>
    <div class="ext-key" id="ext-key-box" hidden>
      <span class="muted">Copy this code and paste it into the extension. It is shown only now; keep it private like a password.</span>
      <div class="ext-key-row"><code id="ext-code"></code><button class="btn btn-sm btn-primary" data-copy="ext-code">Copy</button></div>
    </div>`) +

  '<h3 class="setup-opt-h" id="optional">Optional, after the first run</h3>' +
  section('hunter', 'Hunter.io', 'st-hunter', Guide({
    purpose: 'Finds recruiter emails when nothing else does. Every address is checked first.',
    cost: 'Free plan, 50 searches a month', time: '2 minutes',
    steps: [
      `Create a free account at ${link('https://hunter.io/users/sign_up', 'hunter.io')} (Google sign-in works).`,
      `Open ${link('https://hunter.io/api-keys', 'API keys')} and copy your key.`,
      'Paste it below, click <b>Save</b>, then <b>Test</b>.',
    ],
    tips: ['Used only for strong matches (score 80+) and only as a last resort, so the free plan lasts.'],
  }), `
    <div class="grid">${keyInput('HUNTER_API_KEY', 'Hunter API key')}</div>
    <div class="row form-actions"><button class="btn btn-primary" id="save-hunter">Save</button>
      <button class="btn" id="hunter-check">Test</button><span class="muted" id="hunter-result"></span></div>`) +

  section('telegram', 'Phone alerts', 'st-telegram', Guide({
    purpose: 'A Telegram message on your phone when AutoApply finishes or needs you.',
    cost: 'Free', time: '3 minutes',
    steps: [
      'In Telegram, open <b>@BotFather</b> and send <code>/newbot</code>. Choose any name and a username ending in <code>bot</code>.',
      'BotFather replies with a token. Paste it below and click <b>Save</b>.',
      'Open your new bot in Telegram, press <b>Start</b>, and send it any message.',
      'Click <b>Connect</b>, then <b>Send test message</b>.',
    ],
  }), `
    <div class="grid">${keyInput('TELEGRAM_BOT_TOKEN', 'Bot token')}</div>
    <div class="row form-actions"><button class="btn btn-primary" id="save-tg">Save</button>
      <button class="btn" id="tg-find">Connect</button><button class="btn" id="tg-test">Send test message</button></div>`) + `</div>
  <aside class="setup-side">
    <section class="card opt-card">
      <div class="card-head"><h2>Optional</h2><span class="muted">after the first run</span></div>
      <div class="opt-row"><span class="opt-ic">${icons.search}</span><div><b>Hunter</b><span>Finds more recruiter emails</span></div><span class="state" id="opt-hunter"></span><button class="btn btn-sm" data-goto="sec-hunter">Set up</button></div>
      <div class="opt-row"><span class="opt-ic">${icons.chat || icons.question}</span><div><b>Telegram</b><span>Answer questions from your phone</span></div><span class="state" id="opt-telegram"></span><button class="btn btn-sm" data-goto="sec-telegram">Connect</button></div>
      <div class="opt-row"><span class="opt-ic">${icons.settings}</span><div><b>Groq</b><span>Backup AI when Gemini is busy</span></div><span class="state" id="opt-groq"></span><button class="btn btn-sm" data-goto="sec-ai">Add key</button></div>
    </section>
    <a class="card video-card" href="/#video" target="_blank" rel="noopener"><span class="opt-ic">${icons.play}</span>
      <div><b>Watch the 5-minute setup guide</b><span>Every step, start to finish</span></div></a>
  </aside></div>`;

function setBadge(id, state, text) {
  const b = $(`#${id}`, el);
  b.className = 'state ' + (state === 'ok' ? 'state-ok' : state === 'warn' ? 'state-todo' : 'state-optional');
  b.textContent = text;
  b.closest('.setup-card')?.classList.toggle('is-done', state === 'ok');
}

async function load() {
  try {
    const env = await api('/api/env');
    const saved = env.keys_saved || {};
    $('#env-LLM_PROVIDER', el).value = env.LLM_PROVIDER || 'gemini';
    $('#env-APPLY_EMAIL', el).value = env.APPLY_EMAIL || '';
    for (const k of Object.keys(saved)) {
      if ($(`#env-${k}`, el)) showKey(k, !!saved[k]);
    }
    const ai = env.LLM_PROVIDER === 'gemini' ? saved.GEMINI_API_KEY : env.LLM_PROVIDER === 'groq' ? saved.GROQ_API_KEY : true;
    setBadge('st-ai', ai ? 'ok' : 'warn', ai ? 'Key saved' : 'Not set');

    const gmailOk = env.gmail_account && env.gmail_can_send;
    setBadge('st-gmail', gmailOk ? 'ok' : 'warn', env.gmail_account ? (env.gmail_can_send ? 'Connected' : 'Cannot send') : 'Not connected');
    $('#gmail-status', el).textContent = env.gmail_account ? `Connected as ${env.gmail_account}` : '';
    $('#creds-box', el).hidden = !env.is_owner;
    $('#gmail-connect', el).disabled = !env.gmail_credentials;
    if (!env.gmail_credentials) $('#gmail-status', el).textContent = env.is_owner
      ? 'Upload credentials.json below first.' : 'Gmail is not set up on this AutoApply yet. Ask the app owner.';

    setBadge('st-extension', env.extension_seen ? 'ok' : 'warn',
      env.extension_seen ? 'Connected' : env.extension_connected ? 'Waiting for the extension' : 'Not connected');
    $('#ext-off', el).hidden = !env.extension_connected;
    $('#ext-key', el).textContent = env.extension_connected ? 'Create a new code' : 'Create connection code';
    setBadge('st-hunter', saved.HUNTER_API_KEY ? 'ok' : '', saved.HUNTER_API_KEY ? 'Key saved' : 'Not set');
    const tg = saved.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID;
    setBadge('st-telegram', tg ? 'ok' : '', tg ? 'Connected' : saved.TELEGRAM_BOT_TOKEN ? 'Token saved' : 'Not set');

    const done = [ai, gmailOk, env.extension_seen].filter(Boolean).length;
    const progress = (el.parentElement || el).querySelector('.setup-progress');
    if (progress) {
      progress.classList.toggle('complete', done === 3);
      progress.innerHTML = `<span class="setup-bar"><i style="width:${Math.round((100 * done) / 3)}%"></i></span><b id="setup-count">${done === 3 ? 'All 3 done' : `${done} of 3 done`}</b>`;
    }
    const mirror = (from, to) => { const a = $(`#${from}`, el), b = $(`#${to}`, el); if (a && b) { b.className = a.className; b.textContent = a.textContent; } };
    mirror('st-hunter', 'opt-hunter');
    mirror('st-telegram', 'opt-telegram');
    const groq = $('#opt-groq', el);
    groq.className = `state ${saved.GROQ_API_KEY ? 'state-ok' : 'state-optional'}`;
    groq.textContent = saved.GROQ_API_KEY ? 'Key saved' : 'Not set';
  } catch (e) {
    toast(e.message, { error: true });
  }
}

async function saveEnv(keys, btn) {
  await busy(btn, async () => {
    const values = Object.fromEntries(keys.map((k) => [k, $(`#env-${k}`, el).value]));
    await api('/api/env', { json: { values }, method: 'PUT' });
    toast('Saved');
    load();
  });
}

function bind() {
  const click = (id, fn) => $(id, el).addEventListener('click', (e) => fn(e.currentTarget));
  el.querySelectorAll('[data-replace]').forEach((b) => b.addEventListener('click', () => {
    const key = b.dataset.replace, box = $(`#kf-${key}`, el);
    $('.key-saved', box).hidden = true;
    $('.key-entry', box).hidden = false;
    $(`[data-cancel="${key}"]`, box).hidden = false;
    const input = $(`#env-${key}`, el);
    input.placeholder = 'Paste the new key';
    input.focus();
  }));
  el.querySelectorAll('[data-delete-key]').forEach((b) => b.addEventListener('click', () => {
    const key = b.dataset.deleteKey;
    const name = b.dataset.label || 'key';
    if (!window.confirm(`Delete your ${name}? AutoApply stops using it at once. You can paste a key again any time.`)) return;
    busy(b, async () => {
      await api(`/api/env/${encodeURIComponent(key)}`, { method: 'DELETE' });
      $(`#kr-${key}`, el).hidden = true;
      toast(`${name} deleted`);
      load();
    });
  }));
  el.querySelectorAll('[data-cancel]').forEach((b) => b.addEventListener('click', () => showKey(b.dataset.cancel, true)));
  el.querySelectorAll('[data-test-key]').forEach((b) => b.addEventListener('click', async () => {
    const key = b.dataset.testKey, out = $(`#kr-${key}`, el);
    out.hidden = false;
    out.className = 'key-result';
    out.textContent = 'Testing…';
    b.disabled = true;
    try {
      out.textContent = await KEY_TESTS[key]();
      out.classList.add('ok');
    } catch (err) {
      out.textContent = err.message;
      out.classList.add('bad');
    } finally {
      b.disabled = false;
    }
  }));
  el.querySelectorAll('.guide-steps').forEach((d) => d.addEventListener('toggle', () => (d.closest('.setup-card').dataset.touched = '1')));
  click('#save-keys', (b) => saveEnv(['LLM_PROVIDER', 'GEMINI_API_KEY', 'GROQ_API_KEY'], b));
  click('#save-email', (b) => saveEnv(['APPLY_EMAIL'], b));
  click('#save-hunter', (b) => saveEnv(['HUNTER_API_KEY'], b));
  click('#save-tg', (b) => saveEnv(['TELEGRAM_BOT_TOKEN'], b));
  click('#test-llm', (b) => busy(b, async () => {
    $('#llm-result', el).textContent = 'Testing';
    try {
      const r = await api('/api/llm/test', { method: 'POST' });
      $('#llm-result', el).textContent = `Working (${r.model})`;
    } catch (err) { $('#llm-result', el).textContent = ''; throw err; }
  }));
  click('#hunter-check', (b) => busy(b, async () => {
    const a = await api('/api/hunter/account');
    const left = (x) => `${(x.available ?? 0) - (x.used ?? 0)} of ${x.available ?? 0}`;
    $('#hunter-result', el).textContent = `Working. ${left(a.searches)} searches and ${left(a.verifications)} verifications left, resets ${a.reset_date}.`;
  }));
  $('#gmail-creds', el).addEventListener('change', async (e) => {
    const form = new FormData();
    form.append('file', e.target.files[0]);
    try { await api('/api/gmail/credentials', { method: 'POST', body: form }); toast('Uploaded. Now click Connect Gmail.'); load(); }
    catch (err) { toast(err.message, { error: true }); }
    e.target.value = '';
  });
  click('#gmail-connect', (b) => busy(b, async () => {
    if (getState()?.server_mode) {  // web version: Google opens in this browser and comes back here
      location.assign('/api/gmail/web/start');
      return;
    }
    await api('/api/gmail/connect', { method: 'POST' });
    toast('A Google window opened. Allow sending email.');
  }));
  click('#tg-find', (b) => busy(b, async () => { await api('/api/telegram/find-chat', { method: 'POST' }); toast('Telegram connected'); load(); }));
  click('#tg-test', (b) => busy(b, async () => { await api('/api/telegram/test', { method: 'POST' }); toast('Test message sent'); }));
  click('#ext-key', (b) => busy(b, async () => {
    const r = await api('/api/ext/connect', { method: 'POST' });
    $('#ext-code', el).textContent = `${location.origin}#${r.key}`;  // the address and the key in one code
    $('#ext-key-box', el).hidden = false;
    load();
  }));
  click('#ext-off', (b) => busy(b, async () => {
    await api('/api/ext/connect', { method: 'DELETE' });
    $('#ext-key-box', el).hidden = true;
    toast('Chrome extension disconnected');
    load();
  }));
  el.querySelectorAll('[data-copy]').forEach((b) => b.addEventListener('click', async () => {
    await navigator.clipboard.writeText($(`#${b.dataset.copy}`, el).textContent);
    toast('Copied');
  }));
}

export default {
  id: 'setup',
  title: 'Setup',
  icon: 'setup',
  mount(root) {
    el = root;
    el.innerHTML = template();
    bind();
    const actions = el.parentElement?.querySelector('[data-page-actions]');
    (actions || el).insertAdjacentHTML('afterbegin', '<div class="setup-progress"><b id="setup-count">0 of 3 done</b></div>');
    el.querySelectorAll('[data-goto]').forEach((b) => b.addEventListener('click', () => {
      const sec = $(`#${b.dataset.goto}`, el);
      sec.querySelector('details')?.setAttribute('open', '');
      sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
    subscribe((s) => {
      if (lastTask && !s.task && !el.hidden) load();
      lastTask = s.task;
    });
  },
  onShow: load,
};
