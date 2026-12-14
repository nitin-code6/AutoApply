// A setup guide: what a service is for, what it costs, how long it takes, and numbered steps.
import { icons } from './icons.js';

/**
 * Guide({ purpose, required, cost, time, steps: [html...], tips: [html...] , open })
 * Steps and tips are trusted HTML written in this codebase (links, <b>, <code>).
 */
export function Guide({ purpose, required = false, cost = 'Free', time, steps, tips = [], open = false }) {
  return `
    <div class="guide">
      <p class="guide-purpose">${purpose}</p>
      <div class="guide-meta">
        <span class="chip ${required ? 'chip-required' : ''}">${required ? 'Required' : 'Optional'}</span>
        <span class="chip">${cost}</span>
        ${time ? `<span class="chip">${icons.clock}${time}</span>` : ''}
      </div>
      <details class="guide-steps" ${open ? 'open' : ''}>
        <summary>How to set it up</summary>
        <ol class="timeline">${steps.map((s) => `<li>${s}</li>`).join('')}</ol>
        ${tips.length ? `<div class="guide-tips"><b>Good to know</b><ul>${tips.map((t) => `<li>${t}</li>`).join('')}</ul></div>` : ''}
      </details>
    </div>`;
}
