// Live bot state, polled from /api/state. Components subscribe to changes.
import { api } from './api.js';

const listeners = new Set();
let current = null;
let failures = 0;

export const getState = () => current;

/** fn(state) is called on every update; returns an unsubscribe function. */
export function subscribe(fn) {
  listeners.add(fn);
  if (current) fn(current);
  return () => listeners.delete(fn);
}

let last = '';

export async function refresh() {
  try {
    current = await api('/api/state');
    failures = 0;
  } catch {
    failures += 1;
    current = current ? { ...current, offline: failures > 1 } : { offline: true };
  }
  const now = JSON.stringify(current);
  if (now !== last) {  // pages redraw only when something changed, not on every check
    last = now;
    listeners.forEach((fn) => fn(current));
  }
  return current;
}

// Every 2 seconds while you look at the page; every 30 seconds while it is in a background tab (enough for the
// title and notifications), and at once when you come back to it.
const HIDDEN_EVERY = 30000;
let timer = null;

export function startPolling(intervalMs = 2000) {
  const tick = async () => {
    clearTimeout(timer);
    await refresh();
    timer = setTimeout(tick, document.hidden ? HIDDEN_EVERY : intervalMs);
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(); });
  tick();
}
