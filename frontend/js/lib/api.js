// Talking to the local server, plus user feedback (toasts, busy buttons).
import { $ } from './dom.js';

/**
 * api('/api/x')                         GET
 * api('/api/x', { json: {...} })        POST JSON (or method: 'PUT' / 'PATCH')
 * api('/api/x', { method: 'POST', body: formData })
 */
export async function api(path, opts = {}) {
  const init = { ...opts, headers: { 'X-JobBot': '1', ...(opts.headers || {}) } };  // the server requires this header
  if (opts.json !== undefined) {
    init.body = JSON.stringify(opts.json);
    init.headers['Content-Type'] = 'application/json';
    init.method = opts.method || 'POST';
  }
  delete init.json;
  const res = await fetch(path, init);
  if (res.status === 401) {  // session expired or signed out
    location.assign('/login');
    throw new Error('Please sign in again.');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data.detail;
    throw new Error(typeof detail === 'string' ? detail : detail?.[0]?.msg || `Request failed (${res.status})`);
  }
  return data;
}

let toastTimer;
// action: { label, run } adds a button (for example Undo); the message then stays a little longer.
export function toast(message, { error = false, action = null } = {}) {
  const el = $('#toast');
  el.textContent = message;
  el.className = 'toast' + (error ? ' error' : '');
  if (action) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'toast-action';
    b.textContent = action.label;
    b.addEventListener('click', () => { el.hidden = true; action.run(); });
    el.append(b);
  }
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), error ? 7000 : action ? 6000 : 3200);
}

/** Disables the button while fn runs and shows any error as a toast. */
export async function busy(button, fn) {
  if (button) button.disabled = true;
  try {
    return await fn();
  } catch (e) {
    toast(e.message, { error: true });
  } finally {
    if (button) button.disabled = false;
  }
}
