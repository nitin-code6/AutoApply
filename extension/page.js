// Functions run inside the LinkedIn tab (chrome.scripting.executeScript). Each one must be self-contained:
// Chrome copies only the function's own source into the page.

// What the job page shows: signed out, already applied, closed, an Easy Apply button, or only a company-site Apply.
// Visibility is not required: in a minimized window LinkedIn's buttons exist but may not be laid out yet.
function JOBBOT_PAGE_STATE() {
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const shown = (e) => e.isConnected && getComputedStyle(e).display !== 'none' && !e.closest('[hidden], [aria-hidden=true]');
  const label = (e) => clean(`${e.getAttribute('aria-label') || ''} ${e.innerText || ''}`);
  const path = location.pathname;
  const signInPage = /^\/(login|authwall|checkpoint|uas|signup)/.test(path);
  const memberNav = document.querySelector('#global-nav, .global-nav, [data-test-global-nav], a[href*="/mynetwork/"]');
  const guestLinks = [...document.querySelectorAll('a, button')].some((e) => /^(join now|sign in)$/i.test(clean(e.innerText)));
  const controls = [...document.querySelectorAll('button, a, [role=button]')].filter(shown);
  const easy = controls.find((e) => /easy apply/i.test(label(e)) || e.matches('.jobs-apply-button[aria-label*="Easy" i]'));
  const external = !easy && controls.find((e) => /^apply( now)?$|apply on company (website|site)|^apply\b/i.test(label(e))
    && (e.matches('.jobs-apply-button, [data-live-test-job-apply-button], a[href*="externalApply"]') || /company/i.test(label(e))));
  // The panel that shows this job. In LinkedIn's two-pane view a list of other jobs comes first and can fill
  // thousands of characters (and show "Applied" on other jobs), so "closed" and "applied" are read here.
  const panel = document.querySelector('.jobs-search__job-details--container, .jobs-search__job-details, .jobs-details, '
    + '.job-view-layout, [class*="jobs-unified-top-card"], [class*="job-details-jobs"]');
  const own = clean(panel && panel.innerText);
  const text = (own.length > 200 ? own : clean(document.body.innerText)).slice(0, 60000).toLowerCase();
  return {
    url: location.href,
    signedOut: signInPage || (!memberNav && guestLinks),
    easy: !!easy,
    external: !!external,
    // Closed, or the posting is gone: LinkedIn says so, or shows its "not found" page instead of the job.
    closed: /no longer accepting applications|not (currently )?accepting applications|(this|the) job (is )?no longer available|job (you were|you're|you are) looking for|this job (has been|was) (removed|closed)|job (has )?expired|page (not found|doesn.?t exist)/.test(text),
    applied: !easy && /\bapplied\b.{0,40}\bago\b|application submitted|you applied/.test(text),
    loaded: text.length > 300,
    buttons: controls.map(label).filter((t) => /apply/i.test(t)).slice(0, 4),
    title: clean(document.title).slice(0, 80),
    seen: (own || clean((document.querySelector('main') || document.body).innerText)).slice(0, 160),  // for the log
  };
}

function JOBBOT_CLICK_EASY_APPLY() {
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const label = (e) => clean(`${e.getAttribute('aria-label') || ''} ${e.innerText || ''}`);
  const easy = [...document.querySelectorAll('button, a, [role=button]')]
    .find((e) => e.isConnected && getComputedStyle(e).display !== 'none' && /easy apply/i.test(label(e)));
  if (!easy) return false;
  easy.scrollIntoView({ block: 'center' });
  // Clicked just after this returns: when the click opens a tab (which the extension closes at once), Chrome could
  // otherwise leave this call unanswered.
  setTimeout(() => easy.click(), 0);
  return true;
}

function JOBBOT_DIALOG_OPEN() {
  return [...document.querySelectorAll('dialog[open], [role=dialog], [aria-modal=true]')]
    .some((d) => {  // really shown, judged as the snapshot does: LinkedIn keeps hidden dialogs on the page
      const r = d.getBoundingClientRect(), s = getComputedStyle(d);
      return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'
        && d.querySelector('input, select, textarea, button');
    });
}

// Does the actions the server chose, on the elements numbered by JOBBOT_SNAPSHOT. Returns one line per action.
async function JOBBOT_ACT(actions, files) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const byIdx = (i) => document.querySelector(`[data-aj-idx="${Number(i)}"]`);
  const labelOf = (el) => clean(`${el.innerText || ''} ${el.getAttribute('aria-label') || ''} ${el.value || ''}`).slice(0, 50);
  const setValue = (el, v) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype
      : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, v);  // a plain assignment can be missed by the page's framework
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const key = (el, k) => {
    for (const type of ['keydown', 'keyup']) {
      el.dispatchEvent(new KeyboardEvent(type, { key: k, code: k, bubbles: true }));
    }
  };
  const scope = () => [...document.querySelectorAll('dialog[open], [role=dialog], [aria-modal=true]')]
    .filter((d) => d.getBoundingClientRect().height > 0).pop() || document.body;

  const select = async (el, i, value) => {
    const want = value.toLowerCase();
    if (el.tagName === 'SELECT') {
      const opts = [...el.options];
      const o = opts.find((x) => clean(x.text).toLowerCase() === want) || opts.find((x) => x.value.toLowerCase() === want)
        || opts.find((x) => clean(x.text).toLowerCase().includes(want));
      if (!o) return `no option matching '${value}' in [${i}]`;
      setValue(el, o.value);
      return `selected '${clean(o.text)}' in [${i}]`;
    }
    el.click();
    await sleep(500);
    const typed = el.tagName === 'INPUT' || el.tagName === 'TEXTAREA';
    const visibleOptions = () => [...document.querySelectorAll('[role=option], [role=listbox] li')]
      .filter((o) => o.getBoundingClientRect().height > 0 && clean(o.innerText));
    let options = [];
    if (typed) {
      el.focus();
      setValue(el, value);
      el.dispatchEvent(new KeyboardEvent('keyup', { key: value.slice(-1) || 'a', bubbles: true }));
      // suggestions come from LinkedIn's server: wait for them (up to 4 s), not a fixed time
      for (let t = 0; t < 16 && !options.length; t++) { await sleep(250); options = visibleOptions(); }
      if (!options.length && value.includes(',')) {  // "Bhopal, Madhya Pradesh, India" -> try just "Bhopal"
        setValue(el, value.split(',')[0].trim());
        for (let t = 0; t < 12 && !options.length; t++) { await sleep(250); options = visibleOptions(); }
      }
    } else {
      options = visibleOptions();
    }
    const city = want.split(',')[0].trim();
    const match = options.find((o) => clean(o.innerText).toLowerCase() === want)
      || options.find((o) => clean(o.innerText).toLowerCase().includes(want))
      || options.find((o) => clean(o.innerText).toLowerCase().startsWith(city));
    if (match) { match.click(); return `picked '${clean(match.innerText).slice(0, 60)}' from dropdown [${i}]`; }
    if (typed && options.length) { options[0].click(); return `typed '${value}' in [${i}] and chose the first suggestion; verify it`; }
    return `opened dropdown [${i}] but no option matched '${value}'; choose from the visible options`;
  };

  const upload = (el, a) => {
    let input = el && el.matches('input[type=file]') ? el : null;
    if (!input) input = (el && el.closest('div, section, form') || scope()).querySelector('input[type=file]') || scope().querySelector('input[type=file]');
    if (!input) return `upload failed: no file field near [${a.i}]`;
    let file;
    if (a.file === 'cover_letter') {
      file = new File([a.text || ''], 'Cover_letter.txt', { type: 'text/plain' });
    } else if (a.file === 'photo') {
      if (!files || !files.photo) return 'upload failed: the profile photo was not sent';
      const bytes = Uint8Array.from(atob(files.photo.data), (c) => c.charCodeAt(0));
      file = new File([bytes], files.photo.name, { type: files.photo.type });
    } else {
      if (!files || !files.resume) return 'upload failed: the resume was not sent';
      const bytes = Uint8Array.from(atob(files.resume.data), (c) => c.charCodeAt(0));
      file = new File([bytes], files.resume.name, { type: files.resume.type });
    }
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    return `uploaded ${file.name} via [${a.i}]`;
  };

  const results = [];
  for (const a of actions) {
    const el = a.i !== undefined && a.i !== null ? byIdx(a.i) : null;
    if (['fill', 'select', 'check', 'uncheck', 'click'].includes(a.type) && !el) {
      results.push(`${a.type} failed: element [${a.i}] is not on the page any more`);
      break;
    }
    try {
      if (el) el.scrollIntoView({ block: 'center' });
      if (a.type === 'fill') {
        const value = String(a.value ?? '');
        el.focus();
        if (el.isContentEditable) { el.textContent = value; el.dispatchEvent(new Event('input', { bubbles: true })); }
        else setValue(el, value);
        el.dispatchEvent(new Event('blur', { bubbles: true }));
        results.push(`filled [${a.i}] with '${value.slice(0, 60)}'`);
      } else if (a.type === 'select') {
        results.push(await select(el, a.i, String(a.value ?? '')));
      } else if (a.type === 'check') {
        const on = el.checked === true || el.getAttribute('aria-checked') === 'true';
        if (!on) el.click();
        results.push(`checked [${a.i}]`);
      } else if (a.type === 'uncheck') {
        const on = el.checked === true || el.getAttribute('aria-checked') === 'true';
        if (on) el.click();
        results.push(`unchecked [${a.i}]`);
      } else if (a.type === 'upload') {
        results.push(upload(el, a));
        await sleep(2000);
      } else if (a.type === 'click') {
        const label = labelOf(el);
        el.click();
        results.push(`clicked [${a.i}] '${label}'`);
      } else if (a.type === 'press') {
        key(document.activeElement || document.body, a.key || 'Enter');
        results.push(`pressed ${a.key || 'Enter'}`);
      } else if (a.type === 'scroll') {
        const box = [...scope().querySelectorAll('*')].find((e) => e.scrollHeight > e.clientHeight + 20
          && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) || document.scrollingElement;
        box.scrollBy(0, a.direction === 'up' ? -700 : 700);
        results.push('scrolled');
      } else if (a.type === 'wait') {
        await sleep(Math.min(Number(a.seconds) || 2, 10) * 1000);
        results.push('waited');
      } else {
        results.push(`unknown action type '${a.type}'`);
      }
    } catch (e) {
      results.push(`${a.type} failed: ${String(e && e.message || e).slice(0, 150)}`);
      break;
    }
    if (a.type === 'click' || a.type === 'press') break;
    await sleep(300);
  }
  return results;
}

// "Meet the hiring team" on a job page: [{name, title, profile}], plus the company's LinkedIn page link.
function JOBBOT_HIRING_TEAM() {
  const company = [...document.querySelectorAll('a[href*="/company/"]')].find((a) => a.innerText.trim());
  // The label is plain text (not always a heading); take the innermost element saying it.
  const label = [...document.querySelectorAll('h1,h2,h3,h4,p,span,div')]
    .filter((e) => /^meet the hiring team$/i.test((e.innerText || '').trim())).pop();
  const people = [];
  if (label) {
    let box = label.parentElement;
    const after = (n) => label.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING;
    while (box && ![...box.querySelectorAll('a[href*="/in/"]')].some(after) && box.parentElement) box = box.parentElement;
    const seen = new Set();
    [...(box ? box.querySelectorAll('a[href*="/in/"]') : [])].filter(after).forEach((a) => {
      const url = a.href.split('?')[0].replace(/\/$/, '');
      const lines = a.innerText.split('\n').map((s) => s.trim()).filter(Boolean);
      if (seen.has(url) || !lines.length) return;
      seen.add(url);
      people.push({ name: lines[0].replace(/\s*[•·].*$/, '').trim(),
        title: lines.find((l) => l.length > 25 && !/^•/.test(l)) || '', profile: url });
    });
  }
  return { team: people.slice(0, 2), company: company ? company.href.split('?')[0] : '' };
}

// Posts in LinkedIn search results, each on its own: [{url, author, author_title, text}].
function JOBBOT_POSTS() {
  let boxes = [...document.querySelectorAll('[data-urn*="urn:li:activity:"], [data-chameleon-result-urn*="urn:li:activity:"]')];
  if (!boxes.length) {  // LinkedIn changed its markup: find each post through a link to it, then its list item
    boxes = [...document.querySelectorAll('a[href*="urn:li:activity:"]')]
      .map((a) => a.closest('li, article, [role=article]')).filter(Boolean);
  }
  boxes = boxes.filter((b, i, all) => all.indexOf(b) === i && !all.some((o) => o !== b && o.contains(b)));  // outermost box of each post
  return boxes.slice(0, 20).map((b) => {
    const link = b.querySelector('a[href*="urn:li:activity:"]');
    const urn = (b.getAttribute('data-urn') || b.getAttribute('data-chameleon-result-urn') || (link && link.href) || '')
      .match(/urn:li:activity:\d+/);
    const actor = b.querySelector('a[href*="/in/"], a[href*="/company/"]');
    const name = b.querySelector('.update-components-actor__title span[aria-hidden="true"], .update-components-actor__name span[aria-hidden="true"]');
    const role = b.querySelector('.update-components-actor__description span[aria-hidden="true"]');
    const lines = actor ? actor.innerText.split('\n').map((s) => s.trim()).filter(Boolean) : [];
    return { url: urn ? `https://www.linkedin.com/feed/update/${urn[0]}/` : '',
      author: ((name && name.innerText) || lines[0] || '').replace(/\s*[•·].*$/, '').trim(),
      author_title: ((role && role.innerText) || '').trim().slice(0, 120),
      profile: actor ? actor.href.split('?')[0] : '', text: (b.innerText || '').slice(0, 4000) };
  });
}

// The visible text of a page area (a profile, its contact info, posts).
function JOBBOT_TEXT(selector) {
  const el = document.querySelector(selector) || document.body;
  return (el.innerText || '').slice(0, 20000);
}

// The Website link on a company's LinkedIn About page.
function JOBBOT_COMPANY_WEBSITE() {
  const links = [...document.querySelectorAll('main a[href]')];
  const byText = links.find((a) => /^https?:\/\//.test(a.innerText.trim()));
  if (byText) return byText.href;
  const wrapped = links.find((a) => a.href.includes('/safety/go/') || a.href.includes('/redir/redirect'));
  if (wrapped) return wrapped.href;
  return links.map((a) => a.href).find((h) => /^https?:/.test(h) && !/linkedin\.com|lnkd\.in/.test(h)) || '';
}
