// Renders one editable value according to its schema and writes changes back into obj[key].
import { esc, pretty } from '../lib/dom.js';

let uid = 0;

/**
 * obj, key: where the value lives (edited in place)
 * spec: {label, type, options, hint, wide, required}
 *   type: text|email|url|tel|number|date|month|select|combo|multi|list|bool|textarea
 *   combo = a dropdown of common answers plus "Other", which reveals a text box for your own answer.
 */
export function FormField(obj, key, spec = {}) {
  const value = obj[key];
  const type = spec.type || (typeof value === 'boolean' ? 'bool' : typeof value === 'number' ? 'number'
    : Array.isArray(value) ? 'list' : 'text');
  const label = spec.label || pretty(key);
  const isTodo = typeof value === 'string' && value.includes('TODO');
  const isEmpty = (v) => v === undefined || v === null || (typeof v === 'string' && (!v.trim() || v.includes('TODO')));
  const shown = isTodo ? '' : value ?? '';
  const id = `ff-${++uid}`;
  const wrap = document.createElement('label');
  wrap.className = 'field' + (spec.required && isEmpty(value) ? ' todo' : '');
  if (spec.wide) wrap.style.gridColumn = '1 / -1';
  const hint = spec.hint || (isTodo ? value.replace(/^TODO:?\s*/, '') : '');
  const req = spec.required ? '<span class="req" aria-label="required" title="Required">*</span>' : '';
  const head = `<span>${esc(label)}${req}${hint ? ` <span class="hint">${esc(hint)}</span>` : ''}</span>`;

  if (type === 'bool') {
    wrap.className = 'check';
    wrap.innerHTML = `<input type="checkbox" ${value ? 'checked' : ''}> ${esc(label)}`;
    wrap.querySelector('input').addEventListener('change', (e) => (obj[key] = e.target.checked));
    return wrap;
  }
  if (type === 'multi') {
    const sel = Array.isArray(value) ? value : [];
    wrap.innerHTML = `${head}<div class="choice-group">${spec.options.map(([v, l]) =>
      `<span class="choice"><input type="checkbox" value="${esc(v)}" ${sel.includes(v) ? 'checked' : ''}>${esc(l)}</span>`).join('')}</div>`;
    wrap.querySelectorAll('.choice').forEach((c) => c.addEventListener('click', (e) => {
      e.preventDefault();
      const cb = c.querySelector('input');
      cb.checked = !cb.checked;
      obj[key] = [...wrap.querySelectorAll('input:checked')].map((i) => i.value);
      cb.dispatchEvent(new Event('change', { bubbles: true }));  // an edit to save
    }));
    return wrap;
  }

  let control;
  if (type === 'select') {
    const opts = spec.options.includes(shown) || !shown ? spec.options : [shown, ...spec.options];
    control = `<select id="${id}"><option value="" ${shown ? '' : 'selected'} disabled>Choose…</option>
      ${opts.map((o) => `<option ${o === shown ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  } else if (type === 'combo') {
    const custom = shown && !spec.options.includes(shown);
    control = `<select data-combo><option value="" ${shown ? '' : 'selected'} disabled>Choose…</option>
      ${spec.options.map((o) => `<option ${o === shown ? 'selected' : ''}>${esc(o)}</option>`).join('')}
      <option value="__other" ${custom ? 'selected' : ''}>Other (type below)</option></select>
      <input id="${id}" value="${esc(custom ? shown : '')}" placeholder="Type your answer" ${custom ? '' : 'hidden'}>`;
  } else if (type === 'list') {
    control = `<textarea id="${id}" rows="3">${esc(Array.isArray(value) ? value.join('\n') : shown)}</textarea>`;
  } else if (type === 'textarea') {
    control = `<textarea id="${id}" rows="2">${esc(shown)}</textarea>`;
  } else {
    const inputType = { email: 'email', url: 'url', tel: 'tel', number: 'number', date: 'date', month: 'text' }[type] || 'text';
    const dateOk = type !== 'date' || !shown || /^\d{4}-\d\d-\d\d$/.test(shown);  // empty still gets the date picker
    control = `<input id="${id}" type="${dateOk ? inputType : 'text'}" value="${esc(shown)}" ${type === 'month' ? 'placeholder="2026-06"' : ''}
      ${type === 'number' ? 'min="0" step="any" inputmode="decimal"' : ''}>`;
    if (spec.unit) control = `<div class="unit-input">${control}<span>${esc(spec.unit)}</span></div>`;
  }
  wrap.innerHTML = head + control;
  const input = wrap.querySelector(`#${id}`);
  const write = () => {
    if (type === 'list') obj[key] = input.value.split('\n').map((s) => s.trim()).filter(Boolean);
    else if (type === 'number') obj[key] = input.value.trim() === '' ? '' : (parseFloat(input.value) || 0);  // empty stays empty, 0 stays 0
    else obj[key] = input.value;
    wrap.classList.toggle('todo', !!spec.required && isEmpty(obj[key]));
  };
  const combo = wrap.querySelector('[data-combo]');
  if (combo) {
    combo.addEventListener('change', () => {
      const other = combo.value === '__other';
      input.hidden = !other;
      if (other) { input.value = ''; input.focus(); } else input.value = combo.value;
      write();
    });
  }
  input.addEventListener('input', write);
  input.addEventListener('change', write);
  return wrap;
}
