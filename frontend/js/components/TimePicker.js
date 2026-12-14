// Daily run times as removable chips, with a clock picker to add one. Values are "HH:MM" (24-hour) strings.
import { esc } from '../lib/dom.js';

// "18:30" -> "6:30 PM"
export const fmtTime = (t) => {
  const [h, m] = t.split(':').map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};

// ["09:30", "18:30"] -> "9:30 AM and 6:30 PM"
export const fmtTimes = (times) => {
  const t = times.map(fmtTime);
  return t.length > 1 ? `${t.slice(0, -1).join(', ')} and ${t[t.length - 1]}` : t.join('');
};

const MAX = 6;

export const timePicker = (id) => `
  <div class="time-picker" id="${id}">
    <div class="time-chips" role="list"></div>
    <div class="time-add">
      <input type="time" step="300" value="09:00" aria-label="New run time" data-no-dirty>
      <button type="button" class="btn btn-sm">Add time</button>
    </div>
  </div>`;

export function bindTimePicker(root) {
  let times = [];
  const chips = root.querySelector('.time-chips');
  const input = root.querySelector('input[type=time]');
  const add = root.querySelector('.time-add button');

  const draw = () => {
    chips.innerHTML = times.length ? times.map((t) => `
      <span class="time-chip" role="listitem">${esc(fmtTime(t))}
        <button type="button" data-remove="${esc(t)}" aria-label="Remove ${esc(fmtTime(t))}">&times;</button></span>`).join('')
      : '<span class="muted time-empty">No times yet</span>';
    chips.querySelectorAll('[data-remove]').forEach((b) => b.addEventListener('click', () => {
      times = times.filter((t) => t !== b.dataset.remove);
      draw();
      root.dispatchEvent(new Event('change', { bubbles: true }));  // an edit to save
    }));
    add.disabled = times.length >= MAX;
  };
  const addTime = () => {
    const t = input.value;
    if (!/^\d\d:\d\d$/.test(t) || times.includes(t) || times.length >= MAX) return;
    times = [...times, t].sort();
    draw();
    root.dispatchEvent(new Event('change', { bubbles: true }));
  };
  add.addEventListener('click', addTime);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); addTime(); } });

  return {
    get: () => [...times],
    set: (list) => { times = [...new Set((list || []).map((t) => (/^\d:\d\d$/.test(t) ? `0${t}` : t)))].sort(); draw(); },
  };
}
