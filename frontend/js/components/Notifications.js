// The bell in the top bar: what needs you right now, worked out from the live status (questions waiting,
// applications that need help, WhatsApp notes ready, the extension, the profile photo). Each item opens its page.
// A dot shows while there is something you have not looked at yet.
import { esc } from '../lib/dom.js';
import { icons } from './icons.js';

const SEEN = 'jb-notes-seen';
const read = () => { try { return localStorage.getItem(SEEN) || ''; } catch { return ''; } };
const write = (v) => { try { localStorage.setItem(SEEN, v); } catch { /* private window */ } };
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function notes(s) {
  if (!s || s.offline) return [];
  const c = s.counts || {};
  const ext = s.extension;
  const out = [];
  if (s.open_questions) out.push(['warn', icons.question, `${plural(s.open_questions, 'question', 'questions')} waiting for your answer`, 'Jobs with these questions wait until you answer', 'questions']);
  const help = (c.needs_human || 0) + (c.failed || 0);
  if (help) out.push(['bad', icons.alert, `${plural(help, 'application needs', 'applications need')} help`, 'See why on the Easy Apply tab', 'jobs']);
  if (s.whatsapp_ready) out.push(['acc', icons.phone, `${plural(s.whatsapp_ready, 'WhatsApp note', 'WhatsApp notes')} ready to send`, 'Open them on HR contacts', 'contacts']);
  if (ext && ext.outdated) out.push(['acc', icons.download, 'A newer Chrome extension is available', `Version ${ext.latest_version}: reload it from Setup`, 'setup']);
  // Hourly checks are on for everyone, so on their own they only say it once the extension has been connected
  const unseen = !ext || ext.seen_seconds_ago === null;
  if (s.schedule && s.schedule.enabled ? unseen || ext.seen_seconds_ago > 3600 : s.hourly_check && !unseen && ext.seen_seconds_ago > 3600)
    out.push(['warn', icons.alert, 'The Chrome extension has not been seen for a while', 'Open Chrome so automatic runs can apply', 'setup']);
  if (s.photo_missing) out.push(['acc', icons.profile, 'Add your profile photo', 'Some forms ask for one', 'profile']);
  return out;
}

export function initNotifications(button, navigate) {
  const pop = document.createElement('div');
  pop.className = 'notes-pop';
  pop.hidden = true;
  button.after(pop);
  let current = [];
  const sig = () => current.map((n) => n[2]).join('|');
  const dot = () => button.classList.toggle('has-new', !!current.length && sig() !== read());

  function draw() {
    pop.innerHTML = `<div class="notes-head"><b>Notifications</b><span class="muted">${current.length ? plural(current.length, 'item', 'items') : ''}</span></div>
      ${current.length ? current.map(([cls, icon, title, sub, go]) => `<button type="button" class="note-item" data-go="${go}"><span class="note-icon ${cls}">${icon}</span>
        <span class="note-text"><b>${esc(title)}</b><span>${esc(sub)}</span></span>${icons.chevron}</button>`).join('')
        : `<p class="notes-empty">${icons.check}You're all caught up.</p>`}
      <p class="notes-foot">Questions are also sent to Telegram when it's connected.</p>`;
  }

  button.addEventListener('click', (e) => {
    e.stopPropagation();
    pop.hidden = !pop.hidden;
    button.setAttribute('aria-expanded', String(!pop.hidden));
    if (!pop.hidden) { draw(); write(sig()); dot(); }
  });
  pop.addEventListener('click', (e) => {
    const b = e.target.closest('[data-go]');
    if (!b) return;
    pop.hidden = true;
    navigate(b.dataset.go);
  });
  document.addEventListener('click', (e) => { if (!pop.hidden && !pop.contains(e.target)) { pop.hidden = true; button.setAttribute('aria-expanded', 'false'); } });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') pop.hidden = true; });

  return {
    update(s) {
      current = notes(s);
      dot();
      if (!pop.hidden) draw();
    },
  };
}
