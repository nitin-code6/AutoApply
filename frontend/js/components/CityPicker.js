// Cities under India: type to find any city or town (with its state), add up to 10, and choose how far around
// each one to look. Empty = all of India, as before. Each city is a separate LinkedIn search.
// The list is India's cities and towns from GeoNames (geonames.org, CC BY 4.0), loaded the first time it is used.
import { esc } from '../lib/dom.js';

export const MAX_CITIES = 10;
const RADIUS = [[0, 'City only'], [15, 'Within 15 km'], [40, 'Within 40 km'], [80, 'Within 80 km'], [160, 'Within 160 km']];
let places = null;  // [[name, state, population], ...], largest first
// Names people still type for cities that have an official name now: typing either finds the city.
const ALIASES = { bangalore: 'Bengaluru', bombay: 'Mumbai', madras: 'Chennai', calcutta: 'Kolkata', gurgaon: 'Gurugram',
  poona: 'Pune', trivandrum: 'Thiruvananthapuram', cochin: 'Kochi', ernakulam: 'Kochi', mysore: 'Mysuru', benares: 'Varanasi',
  banaras: 'Varanasi', pondicherry: 'Puducherry', vizag: 'Visakhapatnam', mangalore: 'Mangaluru', hubli: 'Hubballi',
  belgaum: 'Belagavi', allahabad: 'Prayagraj', calicut: 'Kozhikode', gauhati: 'Guwahati', baroda: 'Vadodara',
  simla: 'Shimla', shimoga: 'Shivamogga', gulbarga: 'Kalaburagi',
  bellary: 'Ballari', bijapur: 'Vijayapura', trichy: 'Tiruchirappalli', tuticorin: 'Thoothukudi', cuddapah: 'Kadapa' };
const loadPlaces = () => (places ??= fetch('/data/india-places.json').then((r) => r.json()).catch(() => []));

export const isIndia = (name) => /^\s*india\s*$/i.test(name || '');

export function cityPicker(loc, onChange) {
  loc.cities ??= [];
  loc.distance_km ??= 0;
  const wrap = document.createElement('div');
  wrap.className = 'city-picker';
  let shown = [], active = -1;

  const draw = () => {
    const full = loc.cities.length >= MAX_CITIES;
    wrap.innerHTML = `
      <div class="city-head"><b>Cities</b><span>optional: leave empty to search all of India</span></div>
      <div class="city-box">
        ${loc.cities.map((c, i) => `<span class="city-chip">${esc(c)}<button type="button" data-rm="${i}" aria-label="Remove ${esc(c)}">×</button></span>`).join('')}
        <span class="city-search" data-no-dirty><input type="text" placeholder="${full ? `${MAX_CITIES} cities added` : 'Add a city or town'}" ${full ? 'disabled' : ''}
          autocomplete="off" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-label="Add a city or town">
          <ul class="place-list" role="listbox" hidden></ul></span>
      </div>
      <div class="city-foot">
        ${loc.cities.length ? `<label class="city-radius">Around each city <select aria-label="How far around each city">${RADIUS.map(([km, label]) =>
          `<option value="${km}" ${km === Number(loc.distance_km) ? 'selected' : ''}>${label}</option>`).join('')}</select></label>` : ''}
        <small>${loc.cities.length} of ${MAX_CITIES}${loc.cities.length ? ' · each city is a separate search' : ''}</small>
      </div>`;
    bind();
  };

  const suggest = async (input, list) => {
    const q = input.value.trim().toLowerCase();
    if (q.length < 2) { list.hidden = true; return; }
    const all = await loadPlaces();
    const taken = new Set(loc.cities.map((c) => c.toLowerCase()));
    const label = (p) => `${p[0]}, ${p[1]}`;
    const known = new Set(Object.entries(ALIASES).filter(([old]) => old.startsWith(q)).map(([, now]) => now.toLowerCase()));
    const renamed = [], starts = [], words = [];
    for (const p of all) {  // already largest first, so big cities come before small towns of the same name
      const n = p[0].toLowerCase();
      if (taken.has(label(p).toLowerCase())) continue;
      if (known.has(n)) renamed.push(p);  // "Bangalore" -> Bengaluru, at the top
      else if (n.startsWith(q)) starts.push(p);
      else if (n.split(/[\s-]+/).some((w) => w.startsWith(q)) || p[1].toLowerCase().startsWith(q)) words.push(p);
      if (starts.length >= 8) break;
    }
    shown = [...renamed, ...starts, ...words].slice(0, 8);
    list.innerHTML = shown.map((p, i) => `<li role="option" data-i="${i}" class="${i === active ? 'on' : ''}">
      <b>${esc(p[0])}</b><span>${esc(p[1])}</span></li>`).join('') || '<li class="none" aria-disabled="true">No city or town by that name</li>';
    list.hidden = document.activeElement !== input;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };

  const changed = () => { onChange(); wrap.dispatchEvent(new Event('change', { bubbles: true })); };
  const add = (p) => {
    if (loc.cities.length >= MAX_CITIES) return;
    loc.cities.push(`${p[0]}, ${p[1]}`);
    active = -1;
    changed();
    draw();
    wrap.querySelector('.city-search input')?.focus();
  };

  const bind = () => {
    const input = wrap.querySelector('.city-search input');
    const list = wrap.querySelector('.place-list');
    wrap.querySelectorAll('[data-rm]').forEach((b) => b.addEventListener('click', () => {
      loc.cities.splice(Number(b.dataset.rm), 1);
      if (!loc.cities.length) loc.distance_km = 0;
      changed();
      draw();
    }));
    wrap.querySelector('.city-radius select')?.addEventListener('change', (e) => { loc.distance_km = Number(e.target.value); onChange(); });
    if (!input) return;
    input.addEventListener('input', () => { active = -1; suggest(input, list); });
    input.addEventListener('focus', () => { loadPlaces(); suggest(input, list); });
    input.addEventListener('blur', () => setTimeout(() => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); }, 150));
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Backspace' && !input.value && loc.cities.length) {  // remove the last chip, like a tag box
        loc.cities.pop();
        changed();
        draw();
        wrap.querySelector('.city-search input')?.focus();
        return;
      }
      if (list.hidden || !shown.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        active = (active + (e.key === 'ArrowDown' ? 1 : -1) + shown.length) % shown.length;
        list.querySelectorAll('li').forEach((li, i) => li.classList.toggle('on', i === active));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        add(shown[Math.max(0, active)]);
      } else if (e.key === 'Escape') list.hidden = true;
    });
    list.addEventListener('mousedown', (e) => {  // before the input's blur
      const li = e.target.closest('li[data-i]');
      if (li) { e.preventDefault(); add(shown[Number(li.dataset.i)]); }
    });
  };

  draw();
  return wrap;
}
