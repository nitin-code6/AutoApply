// Ctrl+K (or Cmd+K, or the search box in the sidebar): jump to any page, run an action, or find a job by company, title or city.
// Arrow keys move, Enter opens, Esc closes.
import { api } from '../lib/api.js';
import { esc } from '../lib/dom.js';
import { icons } from './icons.js';
import { openJobDetails } from './JobDetails.js';

let overlay = null;
let items = [];
let at = 0;
let jobsFor = '';
let jobItems = [];
let timer = null;

export function initPalette({ pages, navigate, actions }) {
  const pageItems = () => pages.filter((p) => !p.ownerOnly || document.querySelector(`.nav-item[data-page="${p.id}"]:not([hidden])`))
    .map((p) => ({ group: 'Pages', label: p.title, icon: icons[p.icon] || icons.arrow, run: () => navigate(p.id) }));
  const actionItems = () => actions().map((a) => ({ group: 'Actions', ...a }));

  function list(q) {
    const t = q.trim().toLowerCase();
    const match = (i) => !t || i.label.toLowerCase().includes(t);
    return [...pageItems().filter(match), ...actionItems().filter(match), ...(t.length >= 2 ? jobItems : [])];
  }

  function draw() {
    const q = overlay.querySelector('input').value;
    items = list(q);
    at = Math.min(at, Math.max(0, items.length - 1));
    let group = '';
    overlay.querySelector('.pal-list').innerHTML = items.length ? items.map((i, k) => {
      const head = i.group !== group ? `<div class="pal-group">${esc((group = i.group))}</div>` : '';
      return `${head}<button type="button" class="pal-item${k === at ? ' on' : ''}" data-k="${k}">${i.icon || ''}<span>${esc(i.label)}</span>${i.hint ? `<small>${esc(i.hint)}</small>` : ''}</button>`;
    }).join('') : `<p class="pal-empty">Nothing matches "${esc(q)}". Try a page name or a company.</p>`;
    overlay.querySelector('.pal-item.on')?.scrollIntoView({ block: 'nearest' });
  }

  function findJobs(q) {
    clearTimeout(timer);
    const t = q.trim();
    if (t.length < 2) { jobItems = []; return; }
    timer = setTimeout(async () => {
      try {
        const rows = await api(`/api/jobs?q=${encodeURIComponent(t)}&limit=8`);
        if (!overlay || overlay.querySelector('input').value.trim() !== t) return;
        jobsFor = t;
        jobItems = rows.map((j) => ({ group: 'Jobs', label: `${j.title || 'Untitled'} · ${j.company || ''}`, hint: j.status === 'applied' ? 'Applied' : '',
          icon: icons.jobs, run: () => openJobDetails(j.job_id) }));
        draw();
      } catch { /* the pages and actions still work */ }
    }, 200);
  }

  function close() {
    overlay?.remove();
    overlay = null;
  }

  function open() {
    if (overlay) { close(); return; }
    jobItems = [];
    jobsFor = '';
    at = 0;
    overlay = document.createElement('div');
    overlay.className = 'pal-overlay';
    overlay.innerHTML = `<div class="pal" role="dialog" aria-modal="true" aria-label="Search or jump to">
      <div class="pal-top">${icons.search}<input type="text" placeholder="Search pages, actions, companies, titles or cities" aria-label="Search" autocomplete="off"><kbd>Esc</kbd></div>
      <div class="pal-list" role="listbox"></div>
      <div class="pal-foot"><span><kbd>↑</kbd> <kbd>↓</kbd> to move</span><span><kbd>Enter</kbd> to open</span><span><kbd>Esc</kbd> to close</span></div></div>`;
    document.body.appendChild(overlay);
    const input = overlay.querySelector('input');
    input.addEventListener('input', () => { at = 0; findJobs(input.value); draw(); });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        at = (at + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % Math.max(items.length, 1);
        draw();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const it = items[at];
        close();
        it?.run();
      } else if (e.key === 'Escape') {
        close();
      }
    });
    overlay.addEventListener('click', (e) => {
      const b = e.target.closest('.pal-item');
      if (b) { const it = items[+b.dataset.k]; close(); it?.run(); return; }
      if (!e.target.closest('.pal')) close();
    });
    draw();
    input.focus();
  }

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k') { e.preventDefault(); open(); }
    else if (e.key === 'Escape' && overlay) close();
  });
  return { open, close, isOpen: () => !!overlay, lastJobs: () => jobsFor };
}
