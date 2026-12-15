// Help: quick answers and how to contact the maker for any issue.
import { icons } from '../components/icons.js';
import { SITE, contactList } from '../lib/site.js';

const FAQ = [
  ['AutoApply says "Sign in to LinkedIn in your Chrome"', 'The extension found Chrome signed out of LinkedIn. Sign in on linkedin.com in that Chrome, then press Start on the Home page.'],
  ['Nothing is being applied to', 'Check the Home page checklist and press Set up. Chrome must be open, with the AutoApply extension connected.'],
  ['The extension says "file couldn\'t be accessed"', 'Its folder was moved or deleted. In chrome://extensions remove AutoApply and load the folder again.'],
  ['No emails are being sent to recruiters', 'Open Setup, then Gmail, and click Connect Gmail. In the Google window allow sending email.'],
  ['AutoApply says "Daily free quota used up"', 'The free AI tier allows a limited number of requests a day. The bot pauses and continues the next day, or you can add a Groq key as a backup.'],
  ['A question keeps coming back', 'Answer it once on the Questions page. The answer is saved and filled in automatically from then on.'],
  ['A job was applied with the wrong resume', 'Each job shows "Apply with": the resume the AI matched to it. Check each resume\'s job titles on Resumes & roles.'],
];

// Guide topics: each opens that section of the documentation.
const TOPICS = [
  ['start', 'Getting started', '5-minute video and the 3 setup steps', 'play'],
  ['running', 'How a run works', 'Search, score, apply, reach out', 'send'],
  ['help', 'When something goes wrong', 'Busy AI, LinkedIn not answering, stuck runs', 'alert'],
];

let helpRoot = null;

export default {
  id: 'help',
  title: 'Help',
  icon: 'help',
  onOpen() {
    if (!helpRoot) return;
    helpRoot.querySelector('#faq-q').value = '';
    helpRoot.querySelectorAll('details.faq').forEach((d) => { d.hidden = false; d.open = false; });
    helpRoot.querySelector('.faq-none').hidden = true;
  },
  mount(root) {
    helpRoot = root;
    root.innerHTML = `
      <div class="help-hero">
        <h1>How can we help?</h1>
        <div class="help-search">${icons.search}<input type="search" id="faq-q" placeholder="Search help: Gemini busy, stop the bot, Gmail" aria-label="Search help" autocomplete="off"></div>
      </div>
      <div class="help-topics">${TOPICS.map(([id, t, d, ic]) => `<a class="card help-topic" href="/docs#${id}" target="_blank" rel="noopener">
        <span class="opt-ic">${icons[ic] || icons.help}</span><b>${t}</b><span>${d}</span></a>`).join('')}</div>
      <section class="card">
        <div class="card-head"><h2>Common questions</h2><a class="btn btn-sm btn-ghost" href="/docs" target="_blank" rel="noopener">All documentation</a></div>
        ${FAQ.map(([q, a]) => `<details class="faq"><summary>${q}</summary><p>${a}</p></details>`).join('')}
        <p class="muted faq-none" hidden>No question matches. Try other words, or write to us below.</p>
      </section>
      <section class="card help-contact">
        <div>
          <p class="help-kicker">Support</p>
          <h2>Need help or found an issue?</h2>
          <p class="sub">Write to ${SITE.maker}, who builds ${SITE.name}. Say what you were doing and, if you can, add a screenshot.
            Replies usually come within a day.</p>
          <p class="sub">You can also ask other users on the <a href="#community">Community</a> page, or read the
            <a href="/docs" target="_blank" rel="noopener">documentation</a>.</p>
        </div>
        ${contactList()}
      </section>`;
    // Search: questions whose text matches stay; the first match opens
    root.querySelector('#faq-q').addEventListener('input', (e) => {
      const q = e.target.value.trim().toLowerCase();
      let shown = 0;
      root.querySelectorAll('details.faq').forEach((d) => {
        const hit = !q || d.textContent.toLowerCase().includes(q);
        d.hidden = !hit;
        d.open = !!q && hit && shown === 0;
        if (hit) shown += 1;
      });
      root.querySelector('.faq-none').hidden = shown > 0;
    });
  },
};
