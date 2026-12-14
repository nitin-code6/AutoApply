// A place box with suggestions as you type: Worldwide, every country (named by the browser itself) and the cities
// and regions of the jobs you have found. Any other place can still be typed; LinkedIn understands most names.
import { api } from '../lib/api.js';
import { esc } from '../lib/dom.js';

let learned = null;  // cities from your jobs, loaded once per page

function countries() {
  const names = new Intl.DisplayNames(['en'], { type: 'region' });
  const out = [];
  for (let a = 65; a <= 90; a += 1) {
    for (let b = 65; b <= 90; b += 1) {
      const code = String.fromCharCode(a, b);
      const name = names.of(code);
      if (name && name !== code && !/unknown/i.test(name)) out.push(name);
    }
  }
  return out.sort((x, y) => x.localeCompare(y));
}

async function suggestions() {
  if (!learned) learned = api('/api/places').then((r) => r.places).catch(() => []);
  return [...new Set(['Worldwide', ...(await learned), ...countries()])];
}

export function placeInput(value, onChange) {
  const wrap = document.createElement('div');
  wrap.className = 'place-input';
  wrap.innerHTML = `<input type="text" placeholder="City or country" autocomplete="off" value="${esc(value)}"
      role="combobox" aria-autocomplete="list" aria-expanded="false"><ul class="place-list" role="listbox" hidden></ul>`;
  const input = wrap.querySelector('input');
  const list = wrap.querySelector('ul');
  let shown = [], active = -1;

  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
  const pick = (name) => { input.value = name; onChange(name); close(); };
  const draw = async () => {
    const q = input.value.trim().toLowerCase();
    const all = await suggestions();
    const starts = all.filter((n) => n.toLowerCase().startsWith(q)).sort((x, y) => (q ? x.length - y.length : 0));
    const word = all.filter((n) => !n.toLowerCase().startsWith(q) && n.toLowerCase().split(/[\s,&-]+/).some((w) => w.startsWith(q)));
    shown = [...starts, ...word].filter((n) => n.toLowerCase() !== q).slice(0, 8);
    list.innerHTML = shown.map((n, i) => `<li role="option" data-i="${i}" class="${i === active ? 'on' : ''}">${esc(n)}</li>`).join('');
    list.hidden = !shown.length || document.activeElement !== input;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };

  input.addEventListener('input', () => { active = -1; onChange(input.value); draw(); });
  input.addEventListener('focus', draw);
  input.addEventListener('blur', () => setTimeout(close, 150));
  input.addEventListener('keydown', (e) => {
    if (list.hidden) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + shown.length) % shown.length;
      draw();
    } else if (e.key === 'Enter' && active >= 0) {
      e.preventDefault();
      pick(shown[active]);
    } else if (e.key === 'Escape') close();
  });
  list.addEventListener('mousedown', (e) => {  // before the input's blur
    const li = e.target.closest('li');
    if (li) { e.preventDefault(); pick(shown[Number(li.dataset.i)]); }
  });
  return wrap;
}
