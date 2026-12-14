// A menu of a long page's sections on its left (Settings, Profile): click to jump, and the section you are reading is
// highlighted as you scroll. Built from the page's own headings, so it never goes out of date. Hidden on narrow screens.
export function sectionNav(page, headingSelector) {
  const nav = document.createElement('nav');
  nav.className = 'secnav';
  nav.setAttribute('aria-label', 'Sections on this page');
  page.classList.add('has-secnav');
  page.prepend(nav);
  let heads = [];

  function refresh() {
    heads = [...page.querySelectorAll(headingSelector)].filter((h) => h.textContent.trim());
    nav.innerHTML = heads.map((h, i) => {
      const label = (h.firstChild && h.firstChild.textContent || h.textContent).trim();
      return `<button type="button" data-sec="${i}">${label.replace(/[<>&]/g, '')}</button>`;
    }).join('');
    nav.querySelector('button')?.classList.add('on');  // the first section until you scroll
    spy();
  }

  function spy() {
    if (!heads.length || !heads[0].getBoundingClientRect().height) return;  // the page is hidden: nothing to measure
    let at = 0;
    heads.forEach((h, i) => { if (h.getBoundingClientRect().top < 140) at = i; });
    nav.querySelectorAll('button').forEach((b, i) => b.classList.toggle('on', i === at));
  }

  nav.addEventListener('click', (e) => {
    const b = e.target.closest('[data-sec]');
    if (!b) return;
    const h = heads[+b.dataset.sec];
    const det = h.closest('details');
    if (det && !det.open) det.open = true;
    (h.closest('.card, details, section') || h).scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  window.addEventListener('hashchange', () => setTimeout(spy, 60));
  window.addEventListener('scroll', () => { if (!page.hidden && page.offsetParent !== null) spy(); }, { passive: true });
  return { refresh };
}
