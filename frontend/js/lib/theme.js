// Light / dark theme. Follows the OS until the user picks one; the choice is remembered on this device.
const KEY = 'jb-theme';

function stored() {
  try { return localStorage.getItem(KEY); } catch { return null; }
}

export function current() {
  const t = stored();
  if (t === 'light' || t === 'dark') return t;
  return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function apply(theme) {
  if (theme) document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

export function toggle() {
  const next = current() === 'dark' ? 'light' : 'dark';
  try { localStorage.setItem(KEY, next); } catch {}
  apply(next);
  return next;
}

const SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
const MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';

/** Turns a <button> into the theme switch (icon shows the theme you would switch to). */
export function bindToggle(button) {
  const paint = () => {
    const dark = current() === 'dark';
    button.innerHTML = dark ? SUN : MOON;
    button.title = dark ? 'Switch to light mode' : 'Switch to dark mode';
    button.setAttribute('aria-label', button.title);
  };
  button.addEventListener('click', () => { toggle(); paint(); });
  paint();
}

// Apply a stored choice as early as possible.
const saved = stored();
if (saved === 'light' || saved === 'dark') apply(saved);
