// Unsaved changes on a page with a Save bar (Resumes & roles, Settings, Profile). Any edit marks the page; until it
// is saved the bar says "Unsaved changes", the page is never reloaded over the edits (by a background task or by
// coming back to it), and closing or reloading the browser tab asks first. Saving clears the mark.
// Controls that save on their own (a photo upload, a toggle wired to the server) carry data-no-dirty; buttons that
// change what will be saved (add or remove a place, a time, an entry) carry data-edit.
const pages = new Set();

window.addEventListener('beforeunload', (e) => {
  if (!pages.size) return;
  e.preventDefault();
  e.returnValue = '';  // the browser shows its own "Leave site? Changes you made may not be saved."
});

// onDiscard (optional): reloads the saved values; the bar then offers Discard next to Save while there are edits.
export function trackUnsaved(page, onDiscard) {
  const bar = page.querySelector('.sticky-actions');
  const note = document.createElement('span');
  note.className = 'unsaved-note';
  note.textContent = 'Unsaved changes';
  note.hidden = true;
  bar?.prepend(note);
  let discard = null;
  if (bar && onDiscard) {
    discard = document.createElement('button');
    discard.type = 'button';
    discard.className = 'btn btn-ghost unsaved-discard';
    discard.textContent = 'Discard';
    discard.hidden = true;
    note.after(discard);
    discard.addEventListener('click', () => { set(false); onDiscard(); });
  }

  const set = (on) => {
    if (on) pages.add(page); else pages.delete(page);
    note.hidden = !on;
    if (discard) discard.hidden = !on;
    bar?.classList.toggle('is-dirty', on);
  };
  const edit = (e) => {
    const t = e.target;
    if (!(t instanceof Element) || t.type === 'file' || t.type === 'search' || t.closest('[data-no-dirty]')) return;
    set(true);
  };
  page.addEventListener('input', edit);
  page.addEventListener('change', edit);
  page.addEventListener('click', (e) => { if (e.target instanceof Element && e.target.closest('[data-edit]')) set(true); });
  return {
    isDirty: () => pages.has(page),
    clean: () => set(false),
  };
}
