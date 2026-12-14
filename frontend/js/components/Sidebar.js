// Left navigation. Search (Ctrl+K) at the top, pages in groups with live counts, and the Chrome extension's status at
// the bottom. On a phone it becomes a bottom tab bar: the five most used pages, the rest under More. Owner-only pages
// stay hidden until showOwnerPages() is called.
import { icons } from './icons.js';
import { esc } from '../lib/dom.js';

// Pages are grouped so the list scans easily; a page not listed here goes under "Account".
const GROUPS = [
  ['', ['dashboard', 'activity']],
  ['Job search', ['jobs', 'tracker', 'contacts', 'questions']],
  ['Your details', ['resumes', 'profile']],
  ['Account', ['setup', 'settings', 'community', 'help', 'admin']],
];
// The bottom tab bar on phones
const PHONE_TABS = ['dashboard', 'jobs', 'tracker', 'questions'];

const item = (p) => `<button class="nav-item" data-page="${p.id}"${PHONE_TABS.includes(p.id) ? ' data-tab-main' : ''} aria-label="${esc(p.title)}"${p.ownerOnly ? ' data-owner hidden' : ''}>
  ${icons[p.icon] || ''}<span class="label">${esc(p.nav || p.title)}</span><span class="nav-badge" data-badge="${p.id}" hidden></span></button>`;

export function renderSidebar(el, pages, onNavigate, onSearch) {
  const placed = new Set(GROUPS.flatMap(([, ids]) => ids));
  const groups = GROUPS.map(([label, ids]) => [label, ids.map((id) => pages.find((p) => p.id === id)).filter(Boolean)]);
  groups[groups.length - 1][1].push(...pages.filter((p) => !placed.has(p.id)));
  el.innerHTML = `
    <a class="brand" href="/"><div class="brand-logo">${icons.logo}</div><span class="brand-text"><span>AutoApply</span><small id="side-ws"></small></span></a>
    <button class="side-search" type="button" data-palette>${icons.search}<span>Search or jump to</span><kbd>Ctrl K</kbd></button>
    <nav class="nav">
      ${groups.map(([label, list]) => `<div class="nav-group">${label ? `<p class="nav-label">${esc(label)}</p>` : ''}${list.map(item).join('')}</div>`).join('')}
      <button class="nav-item nav-more" type="button" aria-label="More pages" aria-expanded="false">${icons.more}<span class="label">More</span></button>
    </nav>
    <a class="nav-item nav-docs" href="/docs" target="_blank" rel="noopener">${icons.book}<span class="label">Documentation</span></a>
    <div class="side-ext" id="side-ext" hidden><div class="side-ext-row"><span class="side-dot"></span><b>Chrome extension</b></div><span class="side-ext-text"></span></div>
    <button class="side-user" id="side-user" type="button" hidden aria-label="Your account"></button>`;
  el.querySelectorAll('.nav-item[data-page]').forEach((b) => b.addEventListener('click', () => {
    el.classList.remove('more-open');
    el.querySelector('.nav-more').setAttribute('aria-expanded', 'false');
    onNavigate(b.dataset.page);
  }));
  el.querySelector('[data-palette]').addEventListener('click', () => onSearch?.());
  const more = el.querySelector('.nav-more');
  more.addEventListener('click', (e) => {
    e.stopPropagation();
    const openNow = el.classList.toggle('more-open');
    more.setAttribute('aria-expanded', String(openNow));
  });
  document.addEventListener('click', (e) => { if (!el.contains(e.target)) { el.classList.remove('more-open'); more.setAttribute('aria-expanded', 'false'); } });
}

export function showOwnerPages(el) {
  el.querySelectorAll('[data-owner]').forEach((b) => (b.hidden = false));
}

export function setActive(el, id) {
  el.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.page === id));
  // On a phone, More is highlighted while a page from its list is open
  el.querySelector('.nav-more')?.classList.toggle('active', !PHONE_TABS.includes(id));
}

export function setBadge(el, id, count) {
  const badge = el.querySelector(`[data-badge="${id}"]`);
  if (!badge) return;
  badge.hidden = !count;
  badge.textContent = count;
}

// The Chrome extension's state at the bottom of the sidebar: connected and applying, ready, not seen lately, or not set up.
export function setExtension(el, ext) {
  const box = el.querySelector('#side-ext');
  if (!box) return;
  box.hidden = false;
  const away = !ext || ext.seen_seconds_ago === null || ext.seen_seconds_ago > 150;
  const [cls, text] = !ext ? ['off', 'Not connected yet · Setup']
    : ext.running ? ['ok', 'Applying in your Chrome']
      : away ? ['warn', 'Not seen lately · open Chrome'] : ['ok', 'Connected · ready'];
  box.dataset.state = cls;
  box.querySelector('.side-ext-text').textContent = text;
}
