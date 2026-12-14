// Applications per day for the last 30 days: one series, thin bars in the accent colour, a recessive baseline,
// a tooltip per day and a plain-text summary for screen readers. Inline SVG, no library.
import { esc } from '../lib/dom.js';

const DAYS = 30;
const W = 600, H = 124, TOP = 12, BOTTOM = 2;
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const label = (d) => d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });

export function activityChart(jobs) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Array.from({ length: DAYS }, (_, i) => {
    const d = new Date(today);
    d.setDate(today.getDate() - (DAYS - 1 - i));
    return { d, key: dayKey(d), applied: 0, replied: 0 };
  });
  const byKey = Object.fromEntries(days.map((x) => [x.key, x]));
  for (const j of jobs) {
    if (!j.applied_at) continue;
    const day = byKey[dayKey(new Date(j.applied_at))];
    if (!day) continue;
    day.applied += 1;
    if (j.stage && j.stage !== 'applied') day.replied += 1;
  }
  const total = days.reduce((n, x) => n + x.applied, 0);
  const replies = days.reduce((n, x) => n + x.replied, 0);
  const max = Math.max(1, ...days.map((x) => x.applied));
  const slot = W / DAYS, bar = Math.max(4, slot - 4), plot = H - TOP - BOTTOM;
  const bars = days.map((x, i) => {
    const h = x.applied ? Math.max(4, (x.applied / max) * plot) : 0;
    const xPos = i * slot + (slot - bar) / 2, y = TOP + plot - h;
    const tip = `${label(x.d)}: ${x.applied} application${x.applied === 1 ? '' : 's'}${x.replied ? `, ${x.replied} replied` : ''}`;
    return `<g class="ac-day" data-tip="${esc(tip)}">
      <rect class="ac-hit" x="${i * slot}" y="0" width="${slot}" height="${H - BOTTOM}"></rect>
      ${h ? `<path class="ac-bar" d="M${xPos},${TOP + plot} V${y + 4} q0,-4 4,-4 h${bar - 8} q4,0 4,4 V${TOP + plot} Z"></path>` : ''}
    </g>`;
  }).join('');
  const summary = total
    ? `${total} application${total === 1 ? '' : 's'} in the last 30 days, ${replies} with a reply so far. Busiest day: ${(() => {
      const best = days.reduce((a, b) => (b.applied > a.applied ? b : a)); return `${label(best.d)} (${best.applied})`; })()}.`
    : 'No applications in the last 30 days yet.';
  return `
    <div class="ac-wrap">
      <svg class="ac" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(summary)}" preserveAspectRatio="none">
        <line class="ac-axis" x1="0" x2="${W}" y1="${TOP + plot + 0.5}" y2="${TOP + plot + 0.5}"></line>
        ${bars}
      </svg>
      <div class="ac-labels"><span>${esc(label(days[0].d))}</span><span>${esc(label(days[15].d))}</span><span>Today</span></div>
      <div class="ac-tip" hidden></div>
    </div>
    <p class="ac-summary">${esc(summary)}</p>`;
}

// Hover and keyboard-free tooltip: follows the pointer over each day's column.
export function bindActivityChart(root) {
  const tip = root.querySelector('.ac-tip');
  const wrap = root.querySelector('.ac-wrap');
  if (!tip || !wrap) return;
  root.querySelectorAll('.ac-day').forEach((g) => {
    g.addEventListener('pointerenter', () => { tip.textContent = g.dataset.tip; tip.hidden = false; g.classList.add('on'); });
    g.addEventListener('pointerleave', () => { tip.hidden = true; g.classList.remove('on'); });
    g.addEventListener('pointermove', (e) => {
      const r = wrap.getBoundingClientRect();
      const x = Math.min(Math.max(e.clientX - r.left, 70), r.width - 70);
      tip.style.left = `${x}px`;
    });
  });
}
