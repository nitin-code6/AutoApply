// One resume + what to search for with it: titles, job type, experience, locations, daily limit, on/off.
import { $, $$, esc } from '../lib/dom.js';
import { icons } from './icons.js';
import { choices, field, readChoices, toggle } from './controls.js';
import { placeInput } from './PlaceInput.js';
import { cityPicker, isIndia } from './CityPicker.js';

export const JOB_TYPES = [['internship', 'Internship'], ['full_time', 'Full-time'], ['contract', 'Contract'], ['part_time', 'Part-time']];
export const WORK_TYPES = [['onsite', 'On-site'], ['hybrid', 'Hybrid'], ['remote', 'Remote']];

/**
 * role: the role object from roles.json (edited in place).
 * resume: {file, role, summary, skills, suggested_titles, parse_error}
 */
// The resume check strip: its score in a ring (once checked), what it is, and See fixes.
export function resumeCheck(score) {
  const has = score != null;
  const word = !has ? 'Score, top fixes and stronger lines, against your jobs' : score >= 80 ? 'Strong. See the few fixes left.' : score >= 65 ? 'Good. A few fixes raise more scores.' : 'Needs work. See the top fixes.';
  return `<span class="rc-ring ${has ? (score >= 80 ? 'hi' : score >= 65 ? 'mid' : 'lo') : ''}" style="--p:${has ? score : 0}">${has ? `<b>${score}</b>` : '<i>-</i>'}</span>
    <span class="rc-text"><strong>Resume check</strong><span>${word}</span></span><span class="btn btn-sm">${has ? 'See fixes' : 'Check it'}</span>`;
}

export function RoleCard(role, resume, { onDelete, onReview }) {
  const card = document.createElement('section');
  const n = esc(role.name);
  card.className = 'card role-card' + (role.enabled === false ? ' off' : '');
  const pretty = resume.file.replace(/\.(docx|pdf)$/i, '').replace(/[_-]+/g, ' ').toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
  const title = resume.role ? `${resume.role} resume` : pretty;
  const skills = resume.skills || [];
  const titlesLeft = (resume.suggested_titles || []).filter((t) => !(role.titles || []).includes(t));
  const needsSetup = !(role.titles || []).length;
  card.innerHTML = `
    <div class="role-head">
      <div class="role-title"><span class="role-icon">${icons.resume}</span>
        <div><h2>${esc(title)}</h2>
          <p class="role-sub">${resume.parse_error ? 'Not read by the AI yet. Add your AI key in Setup, then click Re-read.' : esc(resume.file)}</p></div></div>
      <div class="role-actions"><button class="btn btn-sm" data-view-resume="${esc(resume.file)}" title="Read it here, without downloading">${icons.eye || ''}View</button>
        <button class="btn btn-sm btn-delete" data-act="delete" title="Delete this resume" aria-label="Delete ${esc(resume.file)}">${icons.trash}Delete</button>
        ${toggle(`en-${n}`, 'Apply with this resume', role.enabled !== false)}</div>
    </div>
    <div class="role-body">
      <div class="role-meta">
        <span><b>${resume.applied_today ?? 0}${role.daily_limit ? ` of ${role.daily_limit}` : ''}</b> applied today</span>
        <span><b>${resume.applied_total ?? 0}</b> in total</span>
      </div>
      <p class="role-overview" data-k="overview"></p>
      ${resume.parse_error ? '' : `<button type="button" class="rc-strip" data-act="review" title="Score, top fixes and stronger lines, compared with your jobs">${resumeCheck(resume.review_score)}</button>`}
      <details class="role-edit" open>
        <summary>Search settings<span>titles, job type, experience, places</span></summary>
      <div class="role-grid">
        <div class="role-col">
          ${field('Job titles to search', `<textarea data-k="titles" rows="7">${esc((role.titles || []).join('\n'))}</textarea>`, 'one per line')}
          ${titlesLeft.length ? `<div class="suggest"><span>Suggested</span>
            ${titlesLeft.map((t) => `<button class="chip chip-add" data-edit data-add-title="${esc(t)}">+ ${esc(t)}</button>`).join('')}</div>` : ''}
        </div>
        <div class="role-col">
          <div class="field"><span>Job type</span>${choices(`jt-${n}`, JOB_TYPES, role.job_types)}</div>
          <div class="field"><span>Years of experience <span class="hint">jobs asking for more are skipped</span></span>
            <div class="row"><input type="number" min="0" max="30" data-k="min" value="${role.experience.min_years ?? 0}" class="num-sm">
              <span class="muted">to</span><input type="number" min="0" max="30" data-k="max" value="${role.experience.max_years ?? 1}" class="num-sm"><span class="muted">years</span></div>
          </div>
          <div class="field"><span>Daily limit for this resume <span class="hint">0 = use the overall daily limit</span></span>
            <div class="row"><input type="number" min="0" max="100" data-k="daily" value="${role.daily_limit ?? 0}" class="num-sm"><span class="muted">applications per day</span></div>
          </div>
        </div>
      </div>
      <div class="role-section"><h3>Locations</h3>
        <div data-k="locs"></div>
        <button class="btn btn-sm" data-edit data-act="add-loc">+ Add location</button></div>
      </details>
      ${resume.summary || skills.length ? `<details class="role-edit role-read">
        <summary>What the AI read<span>summary and skills</span></summary>
        ${resume.summary ? `<p class="role-summary">${esc(resume.summary)}</p>` : ''}
        ${skills.length ? `<div class="chips role-skills">${skills.map((x) => `<span class="chip">${esc(x)}</span>`).join('')}</div>` : ''}
      </details>` : ''}
    </div>`;

  const TYPE = Object.fromEntries(JOB_TYPES);
  const overview = () => {
    const t = role.titles || [];
    const parts = [
      t.length ? `${t.slice(0, 2).join(', ')}${t.length > 2 ? ` and ${t.length - 2} more` : ''}` : 'No job titles yet',
      (role.job_types || []).map((x) => TYPE[x]).join(', '),
      `${role.experience.min_years ?? 0} to ${role.experience.max_years ?? 1} years`,
      (role.locations || []).filter((l) => l.name).map((l) => (l.cities?.length
        ? `${l.name} (${l.cities.map((c) => c.split(',')[0]).join(', ')})` : l.name)).join(', '),
    ].filter(Boolean);
    $('[data-k=overview]', card).textContent = parts.join('  ·  ');
  };
  card.addEventListener('input', overview);
  card.addEventListener('change', overview);
  card.addEventListener('click', () => setTimeout(overview));
  const locsEl = $('[data-k=locs]', card);
  const drawLocations = () => {
    locsEl.innerHTML = role.locations.map((l, i) => `
      <div class="loc-row" data-i="${i}">
        <span data-place></span>
        ${choices(`wt-${n}-${i}`, WORK_TYPES, l.work_types)}
        <button class="btn btn-sm btn-ghost" data-edit data-act="rm-loc">Remove</button>
        <div class="loc-cities" data-cities></div>
      </div>`).join('') || '<p class="muted">No locations yet. Add at least one.</p>';
    $$('.loc-row', locsEl).forEach((row) => {
      const loc = role.locations[row.dataset.i];
      const cities = $('[data-cities]', row);
      const showCities = () => {  // only under India; any other place searches as before, with no cities kept
        if (isIndia(loc.name)) {
          if (!cities.firstChild) cities.append(cityPicker(loc, overview));
        } else {
          cities.innerHTML = '';
          if (loc.cities?.length || loc.distance_km) { loc.cities = []; loc.distance_km = 0; }
        }
      };
      $('[data-place]', row).replaceWith(placeInput(loc.name, (v) => { loc.name = v; showCities(); overview(); }));
      showCities();
      row.addEventListener('change', () => (loc.work_types = readChoices(row, `wt-${n}-${row.dataset.i}`)));
      $('[data-act=rm-loc]', row).addEventListener('click', () => { role.locations.splice(row.dataset.i, 1); drawLocations(); });
    });
  };
  drawLocations();
  overview();

  $(`#en-${CSS.escape(role.name)}`, card).addEventListener('change', (e) => {
    role.enabled = e.target.checked;
    card.classList.toggle('off', !role.enabled);
  });
  const titles = $('[data-k=titles]', card);
  titles.addEventListener('input', () => (role.titles = titles.value.split('\n').map((s) => s.trim()).filter(Boolean)));
  $$('[data-add-title]', card).forEach((b) => b.addEventListener('click', () => {
    if (!role.titles.includes(b.dataset.addTitle)) role.titles.push(b.dataset.addTitle);
    titles.value = role.titles.join('\n');
    b.remove();
  }));
  $(`[data-choices="jt-${n}"]`, card).addEventListener('change', () => (role.job_types = readChoices(card, `jt-${n}`)));
  $('[data-k=min]', card).addEventListener('input', (e) => (role.experience.min_years = parseInt(e.target.value) || 0));
  $('[data-k=max]', card).addEventListener('input', (e) => (role.experience.max_years = parseInt(e.target.value) || 0));
  $('[data-k=daily]', card).addEventListener('input', (e) => (role.daily_limit = Math.max(0, parseInt(e.target.value) || 0)));
  $('[data-act=add-loc]', card).addEventListener('click', () => {
    role.locations.push({ name: '', work_types: ['onsite', 'hybrid', 'remote'] });
    drawLocations();
  });
  $('[data-act=delete]', card).addEventListener('click', (e) => onDelete(e.currentTarget));
  $('[data-act=review]', card)?.addEventListener('click', (e) => onReview?.(e.currentTarget));
  return card;
}
