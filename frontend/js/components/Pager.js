// Splits a long list into pages: 20, 50 or 100 a page (remembered for each list), with Previous / Next under it.
// Hidden while everything fits on one page. Usage:
//   const p = pager('jobs', draw);   // draw() re-renders the list from the rows it already has
//   list.after(p.el);  ...  const shown = p.slice(rows);
const SIZES = [20, 50, 100];
const store = (key, value) => {
  try { if (value === undefined) return localStorage.getItem(`jb-page-${key}`); localStorage.setItem(`jb-page-${key}`, value); } catch { /* private window */ }
  return null;
};

export function pager(key, onChange) {
  let page = 1;
  let size = SIZES.includes(+store(key)) ? +store(key) : SIZES[0];
  let scope = '';        // what the list shows (tab, filter, search): a new one starts again at page 1
  const el = document.createElement('nav');
  el.className = 'pager';
  el.setAttribute('aria-label', 'Pages');
  el.hidden = true;

  const go = (to) => {
    page = to;
    onChange();
    el.previousElementSibling?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  };
  el.addEventListener('click', (e) => {
    const b = e.target.closest('[data-go]');
    if (b && !b.disabled) go(page + Number(b.dataset.go));
  });
  el.addEventListener('change', (e) => {
    size = Number(e.target.value);
    store(key, size);
    go(1);
  });

  return {
    el,
    // The rows of the current page; `of` names what is listed, so changing it goes back to page 1.
    slice(items, of = '') {
      if (of !== scope) { scope = of; page = 1; }
      const total = items.length;
      const pages = Math.max(1, Math.ceil(total / size));
      page = Math.min(page, pages);
      const from = (page - 1) * size;
      el.hidden = total <= SIZES[0];
      el.innerHTML = el.hidden ? '' : `
        <span class="pager-range">${from + 1}–${Math.min(from + size, total)} of ${total}</span>
        <label class="pager-size">Rows per page <select aria-label="Rows per page">${SIZES.map((n) =>
          `<option value="${n}" ${n === size ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
        <span class="pager-nav"><button class="btn btn-sm" type="button" data-go="-1" ${page === 1 ? 'disabled' : ''}>Previous</button>
          <span class="pager-page">Page ${page} of ${pages}</span>
          <button class="btn btn-sm" type="button" data-go="1" ${page === pages ? 'disabled' : ''}>Next</button></span>`;
      return items.slice(from, from + size);
    },
  };
}
