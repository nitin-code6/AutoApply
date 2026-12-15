// Admin (owner only): every registered account with its activity and setup, plus stop / disable / delete.
// Shows counts and yes/no flags only; other accounts' keys, passwords and resumes are never sent here.
import { api, busy, toast } from '../lib/api.js';
import { $, esc, timeAgo } from '../lib/dom.js';
import { icons } from '../components/icons.js';
import { pager } from '../components/Pager.js';

let el;
let users = [];
const accountPages = pager('admin-accounts', drawRows);
const usagePages = pager('admin-usage', drawRows);
let defaults = { ai_calls: 0, applications: 0 };

const SETUP = [['ai_key', 'AI key'], ['gmail', 'Gmail'], ['extension', 'Extension'], ['hunter', 'Hunter']];
const count = (n) => Number(n || 0).toLocaleString();
// Names typed in capitals read as shouting in a list: show them as "Aditya Mohan Singh".
const displayName = (u) => {
  const n = (u.name || u.email.split('@')[0]).trim();
  return n === n.toUpperCase() ? n.toLowerCase().replace(/(^|\s)\S/g, (c) => c.toUpperCase()) : n;
};

// How the list is ordered; the choice is remembered in this browser.
const SORTS = {
  active: ['Last active', (u) => -(Date.parse(u.last_active_at) || 0)],
  newest: ['Newest first', (u) => -(Date.parse(u.created_at) || 0)],
  oldest: ['Oldest first', (u) => Date.parse(u.created_at) || 0],
  applied: ['Most applied', (u) => -u.activity.applied],
  name: ['Name A–Z', null],
};
// Sorting and the tab are choices for the moment: the page always opens on Last active and Accounts.
// (Earlier versions remembered them in the browser; those saved values are cleared.)
let sortBy = 'active';
let openDefaults = () => {};
try { localStorage.removeItem('jb-admin-sort'); localStorage.removeItem('jb-admin-tab'); } catch { /* private window */ }

const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '-');

function setup(u) {
  const missing = SETUP.filter(([k]) => !u.setup[k]).map(([, label]) => label);
  const dots = SETUP.map(([k, label]) => `<i class="dot ${u.setup[k] ? 'on' : ''}" title="${esc(label)}: ${u.setup[k] ? 'connected' : 'not connected'}"></i>`).join('');
  const done = SETUP.length - missing.length;
  return `<div class="adm-setup" title="${missing.length ? `Not set up: ${esc(missing.join(', '))}` : 'Everything is set up'}">
    <span class="dots">${dots}</span><span>${done === SETUP.length ? 'All set' : `${done} of ${SETUP.length}`}</span></div>`;
}

// The extension in their Chrome, from its last check-in (every minute while Chrome is open).
function extension(u) {
  const x = u.extension || {};
  const old = x.outdated ? `<div class="adm-sub warn" title="${esc(x.latest)} is out">old version ${esc(x.version || '?')}</div>` : '';
  if (x.running) return `<span class="adm-state live">Applying now</span>${old}`;
  if (!x.seen_at) return `<span class="adm-state">Not connected</span><div class="adm-sub" title="Chrome has not checked in since this server last restarted">no check-in yet</div>`;
  const recent = Date.now() - Date.parse(x.seen_at) < 5 * 60000;
  return `<span class="adm-state ${recent ? 'on' : ''}">${recent ? 'Connected' : 'Chrome closed'}</span>
    ${old || `<div class="adm-sub">${recent ? `version ${esc(x.version || '?')}` : `seen ${timeAgo(x.seen_at)}`}</div>`}`;
}

function status(u) {
  const days = u.activity.days || [];
  const today = days[days.length - 1] || { ai_calls: 0 };
  const lim = u.limits?.in_force || {};
  if (u.disabled) return '<span class="st st-off">Disabled</span>';
  if (!u.is_owner && lim.ai_calls && today.ai_calls >= lim.ai_calls) return '<span class="st st-warn">At AI limit</span>';
  if (u.running) return '<span class="st st-acc">Running</span>';
  const recent = u.last_active_at && Date.now() - new Date(u.last_active_at).getTime() < 7 * 864e5;
  return recent ? '<span class="st st-ok">Active</span>' : '<span class="st st-off">Inactive</span>';
}

function row(u) {
  const a = u.activity;
  const tags = [
    u.is_owner ? '<span class="adm-tag">Owner</span>' : '',
    u.disabled ? '<span class="adm-tag warn">Disabled</span>' : '',
  ].join('');
  const actions = u.is_owner ? '' : `<details class="adm-menu"><summary class="btn btn-sm btn-ghost" aria-label="Actions for ${esc(u.email)}">${icons.more}</summary>
    <div class="adm-menu-list">
      ${u.running ? `<button data-act="stop" data-id="${u.id}">Stop their bot</button>` : ''}
      <button data-act="${u.disabled ? 'enable' : 'disable'}" data-id="${u.id}">${u.disabled ? 'Enable account' : 'Disable account'}</button>
      <button class="adm-delete" data-act="delete" data-id="${u.id}">Delete account</button></div></details>`;
  const name = displayName(u);
  const yours = a.applied - a.applied_by_bot;
  const days = a.days || [];
  const ai = (days[days.length - 1] || {}).ai_calls || 0;
  const aiLimit = (u.limits?.in_force || {}).ai_calls;
  const aiWeek = days.reduce((n, d) => n + (d.ai_calls || 0), 0);
  // As in the plan: Person, Joined, Applied, AI today, Status, Edit limits. The extension, setup and last activity are
  // the small lines under them, so nothing the owner relies on is lost.
  return `<tr class="${u.disabled ? 'adm-off' : ''}" data-search="${esc(`${name} ${u.email}`.toLowerCase())}">
    <td><div class="adm-who"><span class="adm-avatar">${esc((name[0] || '?').toUpperCase())}</span>
      <div class="adm-who-text"><div class="adm-name">${esc(name)}${tags}</div><div class="adm-sub adm-email" title="${esc(u.email)}">${esc(u.email)}</div></div></div></td>
    <td data-label="Joined">${day(u.created_at)}
      <div class="adm-sub" title="${u.last_login_at ? `Signed in ${timeAgo(u.last_login_at)}` : 'Never signed in'}">${esc(u.sign_in)} · active ${u.last_active_at ? timeAgo(u.last_active_at) : 'never'}</div></td>
    <td class="num" data-label="Applied" title="${count(a.applied_by_bot)} by the bot${yours ? `, ${count(yours)} marked applied by hand` : ''}; ${count(a.jobs_found)} jobs found"><b>${count(a.applied)}</b>
      <div class="adm-sub">${count(a.applied_today)} today · ${count(a.emails_sent)} HR emails</div></td>
    <td class="num" data-label="AI today"><b>${count(ai)}</b>${!u.is_owner && aiLimit ? `<span class="adm-of"> / ${count(aiLimit)}</span>` : ''}
      <div class="adm-sub">${count(aiWeek)} in 7 days</div></td>
    <td data-label="Status">${status(u)}<div class="adm-status-sub">${extension(u)}</div>${setup(u)}</td>
    <td class="adm-actions">${u.is_owner ? '' : `<button class="btn btn-sm" data-edit-limits="${u.id}">Edit limits</button>`}${actions}</td></tr>`;
}

// Usage and limits: today against the limit in force, and the last 7 days as small bars.
const LIMIT_KINDS = [['ai_calls', 'AI requests'], ['applications', 'Applications']];

function spark(days, key) {
  const top = Math.max(1, ...days.map((d) => d[key]));
  return `<span class="adm-spark" title="${esc(days.map((d) => `${day(d.day)}: ${d[key]}`).join(' · '))}">${days.map((d) =>
    `<i style="height:${Math.max(2, Math.round((d[key] / top) * 100))}%" class="${d[key] ? '' : 'zero'}"></i>`).join('')}</span>`;
}

function used(n, limit) {
  if (!limit) return `<b>${count(n)}</b><div class="adm-sub">no limit</div>`;
  const full = n >= limit;
  return `<b>${count(n)}</b> <span class="muted">of ${count(limit)}</span>
    <div class="adm-sub ${full ? 'warn' : ''}">${full ? 'limit reached today' : `${count(limit - n)} left today`}</div>`;
}

function usageRow(u) {
  const days = u.activity.days || [];
  const today = days[days.length - 1] || { ai_calls: 0, applied: 0 };
  const lim = u.limits?.in_force || {};
  const own = u.limits?.own || {};
  const week = (key) => count(days.reduce((t, d) => t + d[key], 0));
  const inputs = u.is_owner ? '<span class="muted">Never limited</span>' : `<div class="adm-limits">
    ${LIMIT_KINDS.map(([k, label]) => `<label><span>${label}</span><input type="number" min="0" inputmode="numeric"
      data-limit="${k}" value="${own[k] ?? ''}" placeholder="${defaults[k] ? `Default ${defaults[k]}` : 'Default: none'}"
      aria-label="${label} per day for ${esc(u.email)}"></label>`).join('')}
    <button class="btn btn-sm" data-save-limits="${u.id}">Save</button></div>`;
  return `<tr data-usage-id="${u.id}" data-search="${esc(`${displayName(u)} ${u.email}`.toLowerCase())}">
    <td><div class="adm-name">${esc(displayName(u))}</div><div class="adm-sub">${esc(u.email)}</div></td>
    <td data-label="AI requests today">${u.is_owner ? `<b>${count(today.ai_calls)}</b>` : used(today.ai_calls, lim.ai_calls)}</td>
    <td data-label="AI, 7 days">${spark(days, 'ai_calls')}<div class="adm-sub">${week('ai_calls')} in 7 days</div></td>
    <td data-label="Applied today">${u.is_owner ? `<b>${count(today.applied)}</b>` : used(today.applied, lim.applications)}</td>
    <td data-label="Applied, 7 days">${spark(days, 'applied')}<div class="adm-sub">${week('applied')} in 7 days</div></td>
    <td data-label="Own limits per day">${inputs}</td></tr>`;
}

// The accounts matching the search, sorted; each table shows one page of them.
function drawRows() {
  const q = $('#admin-search', el).value.trim().toLowerCase();
  const key = SORTS[sortBy][1];
  const list = [...users].sort((x, y) => (key ? key(x) - key(y) : 0) || displayName(x).localeCompare(displayName(y)))
    .filter((u) => !q || `${displayName(u)} ${u.email}`.toLowerCase().includes(q));
  const none = q ? `No account matches "${esc(q)}".` : 'No accounts yet.';
  const scope = `${sortBy}|${q}`;
  $('#admin-rows', el).innerHTML = accountPages.slice(list, scope).map(row).join('') || `<tr><td colspan="6" class="muted">${none}</td></tr>`;
  $('#usage-rows', el).innerHTML = usagePages.slice(list, scope).map(usageRow).join('') || `<tr><td colspan="6" class="muted">${none}</td></tr>`;
}
const filter = drawRows;

function render() {
  LIMIT_KINDS.forEach(([k]) => { $(`#def-${k}`, el).value = defaults[k] || ''; });
  drawRows();
}

// Export: every account as a CSV file (plain values only: no keys, passwords or resumes are ever in this list).
function exportUsers() {
  if (!users.length) { toast('No accounts to export yet'); return; }
  const keys = [...new Set(users.flatMap((u) => Object.keys(u).filter((k) => u[k] == null || typeof u[k] !== 'object')))];
  const cell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const csv = [keys.map(cell).join(',')].concat(users.map((u) => keys.map((k) => cell(u[k])).join(','))).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([`﻿${csv}`], { type: 'text/csv' }));
  a.download = `job-bot-accounts-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function load() {
  try {
    const data = await api('/api/admin/users');
    users = data.users;
    defaults = data.limits || defaults;
    const t = data.totals;
    const aiToday = users.reduce((n, u) => { const d = u.activity.days || []; return n + ((d[d.length - 1] || {}).ai_calls || 0); }, 0);
    const stat = (n, label, hint) => `<div class="card kpi" title="${esc(hint)}"><span class="kpi-l">${label}</span><span class="kpi-v">${count(n)}</span></div>`;
    $('#admin-stats', el).innerHTML = stat(t.users, 'People', 'Everyone who has signed up') +
      stat(t.active, 'Active this week', 'Signed in, applied, or their extension checked in during the last 7 days') +
      stat(t.applied_today, 'Applications today', `Applications sent today (${count(t.applied)} in total, ${count(t.emails_sent)} HR emails)`) +
      stat(aiToday, 'AI requests today', 'Every account together');
    render();
  } catch (e) {
    $('#admin-rows', el).innerHTML = `<tr><td colspan="6" class="muted">${esc(e.message)}</td></tr>`;
  }
}

// Limits: an empty box means "use the default"; 0 means no limit.
const limitValue = (input) => (input.value.trim() === '' ? null : Math.max(0, Math.floor(Number(input.value))));

async function saveLimits(button) {
  await busy(button, async () => {
    if (button.dataset.saveLimits === 'default') {
      const body = Object.fromEntries(LIMIT_KINDS.map(([k]) => [k, limitValue($(`#def-${k}`, el)) ?? 0]));
      await api('/api/admin/limits', { method: 'PUT', json: body });
      toast('Default limits saved. They apply from the next request.');
    } else {
      const tr = button.closest('tr');
      const body = Object.fromEntries(LIMIT_KINDS.map(([k]) => [k, limitValue(tr.querySelector(`[data-limit="${k}"]`))]));
      await api(`/api/admin/users/${button.dataset.saveLimits}/limits`, { method: 'PUT', json: body });
      toast('Limits saved for this account.');
    }
    await load();
  });
}

async function act(button) {
  const id = Number(button.dataset.id);
  const u = users.find((x) => x.id === id);
  const who = u?.email || 'this account';
  const kind = button.dataset.act;
  if (kind === 'delete' && !confirm(`Delete ${who}?\n\nThis removes the account and all of its data (resumes, jobs, keys). It cannot be undone.`)) return;
  if (kind === 'disable' && !confirm(`Disable ${who}? They are signed out and cannot sign in until you enable the account again.`)) return;
  await busy(button, async () => {
    if (kind === 'delete') await api(`/api/admin/users/${id}`, { method: 'DELETE' });
    else if (kind === 'stop') await api(`/api/admin/users/${id}/stop`, { method: 'POST' });
    else await api(`/api/admin/users/${id}/disable`, { json: { disabled: kind === 'disable' } });
    toast({ delete: 'Account deleted.', stop: 'Stopping their bot.', disable: 'Account disabled.', enable: 'Account enabled.' }[kind]);
    await load();
  });
}

export default {
  id: 'admin',
  title: 'Admin',
  icon: 'shield',
  ownerOnly: true,
  mount(root) {
    el = root;
    const actions = root.parentElement?.querySelector('[data-page-actions]');
    (actions || root).insertAdjacentHTML('afterbegin', `<button class="btn" id="admin-export">${icons.download}Export</button>`);
    (root.parentElement || root).querySelector('#admin-export').addEventListener('click', exportUsers);
    root.innerHTML = `
      <div class="kpis kpis-plain" id="admin-stats"></div>
      <section class="card">
        <div class="card-head">
          <div><h2>People</h2></div>
        </div>
        <div class="tabs" role="tablist">
          <button class="tab" role="tab" data-admin-tab="accounts">Accounts</button>
          <button class="tab" role="tab" data-admin-tab="usage">Usage and limits</button>
        </div>
        <div class="adm-tools">
          <input id="admin-search" type="search" placeholder="Search by name or email" autocomplete="off" aria-label="Search accounts">
          <label class="adm-sort">Sort by <select id="admin-sort">${Object.entries(SORTS).map(([k, [label]]) =>
            `<option value="${k}" ${k === sortBy ? 'selected' : ''}>${label}</option>`).join('')}</select></label>
        </div>
        <div data-admin-panel="accounts"><div class="table-wrap adm-wrap" id="accounts-wrap"><table class="tbl adm-table">
          <thead><tr><th>Person</th><th>Joined</th><th class="num">Applied</th><th class="num">AI today</th><th>Status</th><th></th></tr></thead>
          <tbody id="admin-rows"><tr><td colspan="6" class="muted">Loading...</td></tr></tbody>
        </table></div></div>
        <div data-admin-panel="usage" hidden>
        <p class="sub adm-usage-note">AI requests and applications sent by the bot, today and over the last 7 days. An account that
          reaches a daily limit stops for the rest of the day. 0 or empty means no limit; your own account is never limited.</p>
        <div class="adm-defaults">
          <b>Default for every account</b>
          ${LIMIT_KINDS.map(([k, label]) => `<label><span>${label} per day</span>
            <input type="number" min="0" inputmode="numeric" id="def-${k}" placeholder="No limit"></label>`).join('')}
          <button class="btn btn-sm btn-primary" data-save-limits="default">Save defaults</button>
        </div>
        <div class="table-wrap adm-wrap" id="usage-wrap"><table class="tbl adm-table adm-usage">
          <thead><tr><th>Account</th><th>AI requests today</th><th>Last 7 days</th><th>Applied today</th><th>Last 7 days</th>
            <th>Own limits per day</th></tr></thead>
          <tbody id="usage-rows"><tr><td colspan="6" class="muted">Loading...</td></tr></tbody>
        </table></div>
        </div>
      </section>`;
    // Accounts or Usage and limits: one at a time; the page opens on Accounts
    const showTab = (name) => {
      root.querySelectorAll('[data-admin-tab]').forEach((t) => t.classList.toggle('active', t.dataset.adminTab === name));
      root.querySelectorAll('[data-admin-panel]').forEach((p) => { p.hidden = p.dataset.adminPanel !== name; });
    };
    root.querySelectorAll('[data-admin-tab]').forEach((t) => t.addEventListener('click', () => showTab(t.dataset.adminTab)));
    showTab('accounts');
    openDefaults = () => { showTab('accounts'); };
    $('#accounts-wrap', root).after(accountPages.el);
    $('#usage-wrap', root).after(usagePages.el);
    root.addEventListener('click', (e) => {
      const b = e.target.closest('[data-edit-limits]');
      if (!b) return;
      showTab('usage');
      const tr = root.querySelector(`[data-usage-id="${b.dataset.editLimits}"]`);
      if (tr) { tr.scrollIntoView({ behavior: 'smooth', block: 'center' }); tr.querySelector('input')?.focus(); }
    });
    $('#admin-search', root).addEventListener('input', filter);
    $('#admin-sort', root).addEventListener('change', (e) => {
      sortBy = e.target.value;
      render();
    });
    root.addEventListener('click', (e) => {
      const save = e.target.closest('[data-save-limits]');
      if (save) { saveLimits(save); return; }
      const b = e.target.closest('[data-act]');
      root.querySelectorAll('details.adm-menu[open]').forEach((d) => { if (!d.contains(e.target) || b) d.open = false; });
      if (b) act(b);
    });
  },
  onOpen() {
    sortBy = 'active';
    $('#admin-sort', el).value = 'active';
    $('#admin-search', el).value = '';
    openDefaults();
  },
  onShow: load,
};
