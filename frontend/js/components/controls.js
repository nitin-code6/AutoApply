// Small form controls built from HTML strings: toggle, stepper, choice chips, field wrapper.
import { esc } from '../lib/dom.js';

export const toggle = (id, label, checked) => `
  <label class="toggle"><input type="checkbox" id="${id}" ${checked ? 'checked' : ''}><span class="track"></span>${esc(label)}</label>`;

export const stepper = (id, value, { min = 1, max = 100 } = {}) => `
  <div class="stepper" data-stepper="${id}">
    <button type="button" data-step="-1" aria-label="Fewer">−</button>
    <input id="${id}" type="number" min="${min}" max="${max}" value="${value}">
    <button type="button" data-step="1" aria-label="More">+</button>
  </div>`;

/** Wires +/- buttons of every stepper inside root; onChange(id, value) fires on change. */
export function bindSteppers(root, onChange) {
  root.querySelectorAll('[data-stepper]').forEach((box) => {
    const input = box.querySelector('input');
    const clamp = (v) => Math.max(+input.min, Math.min(+input.max, v));
    const commit = () => { input.value = clamp(parseInt(input.value) || +input.min); onChange(input.id, +input.value); };
    box.querySelectorAll('[data-step]').forEach((b) =>
      b.addEventListener('click', () => { input.value = clamp((parseInt(input.value) || 0) + +b.dataset.step); commit(); }));
    input.addEventListener('change', commit);
  });
}

/** Chip-style multi or single select. options: [[value, label], ...] */
export const choices = (name, options, selected, { multi = true } = {}) => `
  <div class="choice-group" data-choices="${name}">
    ${options.map(([v, l]) => `<label class="choice"><input type="${multi ? 'checkbox' : 'radio'}" name="${name}" value="${esc(v)}"
      ${(multi ? selected.includes(v) : selected === v) ? 'checked' : ''}>${esc(l)}</label>`).join('')}
  </div>`;

export const readChoices = (root, name) =>
  [...root.querySelectorAll(`[data-choices="${name}"] input:checked`)].map((i) => i.value);

export const field = (label, control, hint = '') => `
  <label class="field"><span>${esc(label)}${hint ? ` <span class="hint">${esc(hint)}</span>` : ''}</span>${control}</label>`;
