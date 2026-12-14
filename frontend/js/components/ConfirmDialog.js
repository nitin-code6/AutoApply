// A clear "are you sure?" window for actions that cannot be undone: what goes, what stays, and two plain buttons.
// Resolves true when confirmed; Esc, Cancel or a click outside resolve false.
import { esc } from '../lib/dom.js';
import { icons } from './icons.js';

export function confirmDialog({ title, body, file = '', points = [], warn = '', confirm = 'Delete', danger = true }) {
  return new Promise((resolve) => {
    const d = document.createElement('dialog');
    d.className = 'confirm-dialog';
    d.innerHTML = `
      <div class="cd-icon ${danger ? 'danger' : ''}" aria-hidden="true">${danger ? icons.trash : icons.alert}</div>
      <h2>${esc(title)}</h2>
      ${file ? `<p class="cd-file">${icons.resume || ''}<span>${esc(file)}</span></p>` : ''}
      ${body ? `<p class="cd-body">${esc(body)}</p>` : ''}
      ${points.length ? `<ul class="cd-points">${points.map((p) => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
      ${warn ? `<p class="cd-warn">${icons.alert}<span>${esc(warn)}</span></p>` : ''}
      <div class="cd-actions"><button type="button" class="btn" data-no>Cancel</button>
        <button type="button" class="btn ${danger ? 'btn-solid-danger' : 'btn-primary'}" data-yes>${esc(confirm)}</button></div>`;
    document.body.appendChild(d);
    const done = (ok) => { d.close(); d.remove(); resolve(ok); };
    d.querySelector('[data-no]').addEventListener('click', () => done(false));
    d.querySelector('[data-yes]').addEventListener('click', () => done(true));
    d.addEventListener('cancel', (e) => { e.preventDefault(); done(false); });          // Esc
    d.addEventListener('click', (e) => { if (e.target === d) done(false); });             // outside the box
    d.showModal();
    d.querySelector('[data-no]').focus();  // the safe choice has the focus
  });
}
