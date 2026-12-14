// Read a resume without downloading it: a side panel with the PDF in the browser's own viewer, or a Word resume as a
// clean page. Download stays one click away. Opened by openResume(file), or by any element with data-view-resume.
import { api } from '../lib/api.js';
import { $, esc } from '../lib/dom.js';
import { icons } from './icons.js';

let open = null;

export async function openResume(file) {
  open?.remove();
  const url = (part) => `/api/resumes/${encodeURIComponent(file)}/${part}`;
  const isPdf = /\.pdf$/i.test(file);
  const overlay = document.createElement('div');
  overlay.className = 'rv-overlay';
  overlay.innerHTML = `
    <aside class="rv-panel doc-panel" role="dialog" aria-modal="true" aria-label="Resume">
      <header class="rv-head"><div><b>${esc(file)}</b><span>${isPdf ? 'PDF' : 'Word document'} · read only</span></div>
        <div class="row"><a class="btn btn-sm" href="${url('file')}" download>${icons.download || ''}Download</a>
          ${isPdf ? `<a class="btn btn-sm" href="${url('view')}" target="_blank" rel="noopener">Open in a new tab ${icons.external}</a>` : ''}
          <button class="btn btn-sm" data-close>Close</button></div></header>
      <div class="doc-body" id="doc-body"><div class="rv-wait"><div class="rv-spinner"></div></div></div>
    </aside>`;
  document.body.appendChild(overlay);
  open = overlay;
  const close = () => { overlay.remove(); open = null; document.removeEventListener('keydown', onKey); };
  overlay.closePanel = close;  // going to another page closes it
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', onKey);
  $('[data-close]', overlay).addEventListener('click', close);
  overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
  const box = $('#doc-body', overlay);
  if (isPdf) {
    box.innerHTML = `<iframe class="doc-frame" src="${url('view')}" title="${esc(file)}"></iframe>`;
    return;
  }
  try {
    const r = await api(url('view'));
    box.innerHTML = `<article class="doc-page">${r.html || '<p class="muted">This document has no text to show.</p>'}</article>`;
  } catch (e) {
    box.innerHTML = `<p class="muted rv-note">${esc(e.message)}</p>`;
  }
}

document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-view-resume]');
  if (!t) return;
  e.preventDefault();
  openResume(t.dataset.viewResume);
});
