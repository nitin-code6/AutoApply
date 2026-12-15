// Community: rate AutoApply, share results and experiences, suggest improvements, report issues. Every signed-in user can
// read posts and reply; the owner can hide posts and mark issues and suggestions as planned or fixed. Issues (and their
// replies and screenshot) are private: only the person who reported one and the owner see it.
import { api, busy, toast } from '../lib/api.js';
import { $, $$, esc, timeAgo } from '../lib/dom.js';
import { icons } from '../components/icons.js';
import { pager } from '../components/Pager.js';

const KINDS = [
  ['achievement', 'Achievement', 'An interview, an offer, a milestone', 'What did AutoApply help you achieve? For example: 3 interview calls in my first week.'],
  ['experience', 'Experience', 'How it has worked for you', 'How has AutoApply worked for you so far?'],
  ['suggestion', 'Suggestion', 'An idea to make it better', 'What would make AutoApply more useful for you?'],
  ['issue', 'Issue', 'Something that is not working', 'What went wrong? Include the page, what you clicked and what you saw.'],
];
const LABEL = Object.fromEntries(KINDS.map(([k, l]) => [k, l]));
const STATUS = { planned: 'Planned', fixed: 'Fixed' };
let el, data, kind = 'achievement', filter = '', sort = 'new';
const pages = pager('community', drawPosts);

const stars = (n, size = '') => `<span class="cm-stars ${size}" aria-label="${n} out of 5">${[1, 2, 3, 4, 5]
  .map((i) => `<span class="${i <= Math.floor(n + 0.25) ? 'on' : ''}">${icons.star}</span>`).join('')}</span>`;
const avatar = (name) => `<span class="cm-avatar" aria-hidden="true">${esc((name || '?')[0])}</span>`;

function ratingCard(r) {
  const most = Math.max(1, ...Object.values(r.spread));
  return `
    <div class="cm-rating-sum">
      ${r.average != null ? `<b class="cm-avg">${r.average}</b>` : ''}
      <div>${stars(r.average || 0, 'lg')}<p class="muted">${r.count ? `from ${r.count} user${r.count === 1 ? '' : 's'}` : 'No ratings yet'}</p></div>
    </div>
    <div class="cm-spread">${[5, 4, 3, 2, 1].map((n) => `
      <div class="cm-spread-row"><span>${n}</span><div class="rv-bar"><i style="width:${(r.spread[n] / most) * 100}%"></i></div><small>${r.spread[n]}</small></div>`).join('')}
    </div>
    <div class="cm-mine">
      <p><b>Your rating</b><span class="muted">${r.mine ? 'You can change it any time.' : 'How would you rate AutoApply?'}</span></p>
      <div class="cm-rate" role="radiogroup" aria-label="Your rating">${[1, 2, 3, 4, 5].map((i) => `
        <button class="${r.mine && i <= r.mine ? 'on' : ''}" data-rate="${i}" role="radio" aria-checked="${r.mine === i}" aria-label="${i} star${i === 1 ? '' : 's'}">${icons.star}</button>`).join('')}
      </div>
    </div>`;
}

function postHtml(p) {
  const owner = data.is_owner;
  const status = p.status ? `<span class="cm-status cm-${p.status}">${STATUS[p.status]}</span>` : '';
  return `
    <article class="cm-post${p.hidden ? ' is-hidden' : ''}" data-id="${p.id}">
      <button class="cm-vote${p.voted ? ' on' : ''}" data-act="helpful" ${p.mine ? 'disabled title="Your own post"' : 'title="Mark as helpful"'} aria-label="Helpful, ${p.helpful || 0}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 15 6-6 6 6"/></svg><b>${p.helpful || 0}</b></button>
      <div class="cm-main">
      <header class="cm-post-head">
        ${avatar(p.author)}
        <div class="cm-who"><b>${esc(p.author)}</b>${p.team ? '<span class="cm-team">Team</span>' : ''}
          ${p.stars ? stars(p.stars, 'sm') : ''}<small>${timeAgo(p.created_at)}${p.edited ? ' · edited' : ''}</small></div>
        <div class="cm-tags"><span class="cm-kind cm-k-${p.kind}">${LABEL[p.kind]}</span>${status}${p.hidden ? '<span class="cm-status">Hidden</span>' : ''}
          ${p.private ? '<span class="cm-status" title="Only the person who reported it and the AutoApply team see this">Private</span>' : ''}</div>
      </header>
      <div class="cm-body" data-body>${esc(p.body)}</div>
      ${p.screenshot ? `<a class="cm-shot" href="/api/community/posts/${p.id}/screenshot" target="_blank" rel="noopener" title="Open the screenshot">
        <img src="/api/community/posts/${p.id}/screenshot" alt="Screenshot attached to this issue" loading="lazy"></a>` : ''}
      <div class="cm-actions">
        <button class="btn btn-sm btn-ghost" data-act="reply">Reply${p.replies.length ? ` <b>${p.replies.length}</b>` : ''}</button>
        ${p.mine ? '<button class="btn btn-sm btn-ghost" data-act="edit">Edit</button>' : ''}
        ${p.mine && p.private && !p.screenshot ? `<label class="btn btn-sm btn-ghost">${icons.image} Add screenshot
          <input type="file" data-act="add-shot" accept="image/jpeg,image/png" hidden></label>` : ''}
        ${p.mine || owner ? '<button class="btn btn-sm btn-ghost btn-danger" data-act="delete">Delete</button>' : ''}
        ${owner ? `<span class="cm-owner">
          ${['issue', 'suggestion'].includes(p.kind) ? `<select data-act="status" aria-label="Status">
            <option value="">No status</option><option value="planned"${p.status === 'planned' ? ' selected' : ''}>Planned</option>
            <option value="fixed"${p.status === 'fixed' ? ' selected' : ''}>Fixed</option></select>` : ''}
          <button class="btn btn-sm btn-ghost" data-act="hide">${p.hidden ? 'Show' : 'Hide'}</button></span>` : ''}
      </div>
      <div class="cm-replies">${p.replies.map((r) => `
        <div class="cm-reply${r.hidden ? ' is-hidden' : ''}" data-reply="${r.id}">
          ${avatar(r.author)}
          <div><div class="cm-who"><b>${esc(r.author)}</b>${r.team ? '<span class="cm-team">Team</span>' : ''}<small>${timeAgo(r.created_at)}</small>
            ${r.hidden ? '<span class="cm-status">Hidden</span>' : ''}</div>
            <div class="cm-body">${esc(r.body)}</div>
            ${r.mine || owner ? `<div class="cm-actions">${r.mine || owner ? '<button class="btn btn-sm btn-ghost btn-danger" data-act="del-reply">Delete</button>' : ''}
              ${owner ? `<button class="btn btn-sm btn-ghost" data-act="hide-reply">${r.hidden ? 'Show' : 'Hide'}</button>` : ''}</div>` : ''}
          </div>
        </div>`).join('')}
        <form class="cm-reply-form" hidden><textarea rows="2" maxlength="${data.limits.reply}" placeholder="Write a reply"></textarea>
          <div class="row"><button class="btn btn-sm btn-primary" type="submit">Reply</button><button class="btn btn-sm" type="button" data-act="cancel">Cancel</button></div></form>
      </div>
      </div>
    </article>`;
}

function render() {
  $('#cm-rating', el).innerHTML = ratingCard(data.rating);
  $$('[data-rate]', el).forEach((b) => b.addEventListener('click', () => busy(b, async () => {
    const r = await api('/api/community/rating', { method: 'PUT', json: { stars: Number(b.dataset.rate) } });
    data.rating = r.rating;
    render();
    toast('Thanks for rating AutoApply');
  })));
  drawPosts();
  $$('[data-filter]', el).forEach((b) => { b.classList.toggle('active', b.dataset.filter === filter); b.classList.toggle('on', b.dataset.filter === filter); });
}

// One page of the posts.
function drawPosts() {
  const list = $('#cm-list', el);
  const shown = pages.slice(data.posts, `${filter}|${sort}`);
  list.innerHTML = shown.length ? shown.map(postHtml).join('')
    : `<div class="empty">${filter ? `No ${LABEL[filter].toLowerCase()} posts yet.` : 'No posts yet. Be the first to share.'}</div>`;
  $$('.cm-post', list).forEach(bindPost);
}

function bindPost(card) {
  const id = card.dataset.id, base = `/api/community/posts/${id}`;
  const act = (name, fn) => card.querySelector(`:scope > .cm-actions [data-act=${name}]`)?.addEventListener(
    name === 'status' ? 'change' : 'click', (e) => busy(e.currentTarget, () => fn(e.currentTarget)));
  act('helpful', async () => { await api(`${base}/helpful`, { method: 'POST' }); await load(); });
  card.querySelector(':scope > .cm-actions [data-act=add-shot]')?.addEventListener('change', (e) =>
    busy(e.target.closest('label'), async () => {  // a screenshot added to your own issue later
      const file = e.target.files[0];
      if (!file) return;
      const form = new FormData();
      form.append('file', file);
      await api(`${base}/screenshot`, { method: 'POST', body: form });
      toast('Screenshot added. Only you and the AutoApply team can see it.');
      await load();
    }));
  act('delete', async () => {
    if (!confirm('Delete this post and its replies?')) return;
    await api(base, { method: 'DELETE' }); toast('Post deleted'); await load();
  });
  act('hide', async () => { const p = data.posts.find((x) => String(x.id) === id); await api(`${base}/hidden`, { method: 'PUT', json: { hidden: !p.hidden } }); await load(); });
  act('status', async (s) => { await api(`${base}/status`, { method: 'PUT', json: { status: s.value } }); toast('Status updated'); await load(); });
  act('edit', async () => {
    const body = card.querySelector('[data-body]');
    if (card.querySelector('.cm-edit')) return;
    const p = data.posts.find((x) => String(x.id) === id);
    body.innerHTML = `<form class="cm-edit"><textarea rows="4" maxlength="${data.limits.post}">${esc(p.body)}</textarea>
      <div class="row"><button class="btn btn-sm btn-primary" type="submit">Save</button><button class="btn btn-sm" type="button">Cancel</button></div></form>`;
    const form = body.querySelector('form');
    form.querySelector('button[type=button]').addEventListener('click', () => { body.textContent = p.body; });
    form.addEventListener('submit', (e) => { e.preventDefault(); busy(form.querySelector('[type=submit]'), async () => {
      await api(base, { method: 'PATCH', json: { body: form.querySelector('textarea').value } }); toast('Post updated'); await load();
    }); });
  });
  const form = card.querySelector('.cm-reply-form');
  act('reply', async () => { form.hidden = false; form.querySelector('textarea').focus(); });
  form.querySelector('[data-act=cancel]').addEventListener('click', () => { form.hidden = true; });
  form.addEventListener('submit', (e) => { e.preventDefault(); busy(form.querySelector('[type=submit]'), async () => {
    await api(`${base}/replies`, { method: 'POST', json: { body: form.querySelector('textarea').value } }); await load();
  }); });
  card.querySelectorAll('[data-reply]').forEach((r) => {
    const rid = r.dataset.reply, reply = data.posts.find((x) => String(x.id) === id).replies.find((x) => String(x.id) === rid);
    r.querySelector('[data-act=del-reply]')?.addEventListener('click', (e) => busy(e.currentTarget, async () => {
      if (!confirm('Delete this reply?')) return;
      await api(`/api/community/replies/${rid}`, { method: 'DELETE' }); await load();
    }));
    r.querySelector('[data-act=hide-reply]')?.addEventListener('click', (e) => busy(e.currentTarget, async () => {
      await api(`/api/community/replies/${rid}/hidden`, { method: 'PUT', json: { hidden: !reply.hidden } }); await load();
    }));
  });
}

// The screenshot chosen for a new issue (from the picker, a drop or a paste), shown as a preview before posting.
let chosenShot = null;
function setShot(file) {
  if (file && !/^image\/(png|jpeg)$/.test(file.type)) { toast('Choose a JPG or PNG picture.', { error: true }); return; }
  if (file && file.size > 5 * 1024 * 1024) { toast('The screenshot is larger than 5 MB.', { error: true }); return; }
  chosenShot = file || null;
  const img = $('#cm-preview-img', el);
  if (img.src) URL.revokeObjectURL(img.src);
  $('#cm-preview', el).hidden = !file;
  $('#cm-drop', el).hidden = !!file;
  if (file) {
    img.src = URL.createObjectURL(file);
    $('#cm-shot-name', el).textContent = file.name || 'Pasted screenshot';
    $('#cm-shot-size', el).textContent = `${Math.max(1, Math.round(file.size / 1024))} KB`;
  } else {
    img.removeAttribute('src');
    $('#cm-shot', el).value = '';
  }
}

function drawComposer() {
  const k = KINDS.find(([v]) => v === kind);
  $$('[data-kind]', el).forEach((b) => { const on = b.dataset.kind === kind; b.classList.toggle('active', on); b.setAttribute('aria-checked', on); });
  $('#cm-text', el).placeholder = k[3];
  $('#cm-hint', el).textContent = kind === 'issue'
    ? 'Private: only you and the AutoApply team see an issue, its replies and its screenshot. Never include passwords, keys or connection codes.'
    : 'Everyone signed in to AutoApply can read this. Your name shows as first name and last initial.';
  $('#cm-shot-row', el).hidden = kind !== 'issue';
}

async function load() {
  try {
    data = await api(`/api/community?kind=${filter}&sort=${sort}`);
    render();
  } catch (e) { toast(e.message, { error: true }); }
}

export default {
  id: 'community',
  title: 'Community',
  icon: 'community',
  mount(root) {
    el = root;
    el.innerHTML = `
      <section class="card cm-compose" id="cm-compose" hidden>
        <div class="card-head"><div><h2>Share with the community</h2>
          <p class="sub">Post a result, your experience, an idea, or a problem you're facing. Others can reply and mark posts helpful.</p></div></div>
        <div class="cm-kinds" role="radiogroup" aria-label="Kind of post">${KINDS.map(([v, l, h]) => `
          <button class="cm-kind-opt" data-kind="${v}" role="radio"><b>${l}</b><span>${h}</span></button>`).join('')}</div>
        <form id="cm-form">
          <textarea id="cm-text" rows="4" maxlength="2000"></textarea>
          <div class="cm-attach" id="cm-shot-row" hidden>
            <label class="cm-drop" id="cm-drop">
              <input type="file" id="cm-shot" accept="image/jpeg,image/png" hidden>
              <span class="cm-drop-icon">${icons.image}</span>
              <span><b>Add a screenshot</b><small>Click, drag a picture here, or paste it into the text box. JPG or PNG, up to 5 MB.</small></span>
            </label>
            <div class="cm-preview" id="cm-preview" hidden>
              <img id="cm-preview-img" alt="Screenshot to attach">
              <span><b id="cm-shot-name"></b><small id="cm-shot-size"></small></span>
              <button class="btn btn-sm btn-ghost" type="button" id="cm-shot-remove">Remove</button>
            </div>
          </div>
          <div class="cm-form-foot"><small class="muted" id="cm-hint"></small><span class="row"><small class="muted" id="cm-count">0 / 2000</small>
            <button class="btn btn-primary" type="submit" id="cm-post">Post</button></span></div>
        </form>
      </section>
      <section class="card cm-feed">
        <div class="cm-feed-head">
          <div class="seg" role="group" aria-label="Show">
            <button type="button" class="tab" data-filter="">All</button>${KINDS.map(([v, l]) => `<button type="button" class="tab" data-filter="${v}">${l}s</button>`).join('')}
          </div>
          <span class="muted cm-private-note">Problems you report are private to you and the site owner</span>
          <select id="cm-sort" aria-label="Sort posts"><option value="new">Newest first</option><option value="helpful">Most helpful</option></select>
        </div>
        <div id="cm-list"></div>
      </section>
      <section class="card cm-top">
        <div class="card-head"><div><h2>Rate AutoApply</h2>
          <p class="sub">Your rating helps others decide, and helps us see what to improve.</p></div></div>
        <div class="cm-rating" id="cm-rating"></div>
      </section>`;
    $('#cm-list', el).after(pages.el);
    const actions = el.parentElement?.querySelector('[data-page-actions]');
    (actions || el).insertAdjacentHTML('afterbegin', `<button class="btn btn-primary" id="cm-new">${icons.plus || '+'} New post</button>`);
    (el.parentElement || el).querySelector('#cm-new').addEventListener('click', () => {
      const box = $('#cm-compose', el);
      box.hidden = !box.hidden;
      if (!box.hidden) { box.scrollIntoView({ behavior: 'smooth', block: 'start' }); $('#cm-text', el).focus(); }
    });
    $$('[data-kind]', el).forEach((b) => b.addEventListener('click', () => { kind = b.dataset.kind; drawComposer(); }));
    $$('[data-filter]', el).forEach((b) => b.addEventListener('click', () => { filter = b.dataset.filter; load(); }));
    $('#cm-sort', el).addEventListener('change', (e) => { sort = e.target.value; load(); });
    const text = $('#cm-text', el);
    text.addEventListener('input', () => { $('#cm-count', el).textContent = `${text.value.length} / 2000`; });
    $('#cm-shot', el).addEventListener('change', (e) => setShot(e.target.files[0]));
    $('#cm-shot-remove', el).addEventListener('click', () => setShot(null));
    const drop = $('#cm-drop', el);
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); setShot(e.dataTransfer.files[0]); });
    text.addEventListener('paste', (e) => {  // a screenshot copied to the clipboard
      const file = [...(e.clipboardData?.files || [])].find((f) => /^image\/(png|jpeg)$/.test(f.type));
      if (file && kind === 'issue') { e.preventDefault(); setShot(file); }
    });
    $('#cm-form', el).addEventListener('submit', (e) => {
      e.preventDefault();
      busy($('#cm-post', el), async () => {
        const shot = kind === 'issue' ? chosenShot : null;
        const { id } = await api('/api/community/posts', { method: 'POST', json: { kind, body: text.value } });
        if (shot) {
          const form = new FormData();
          form.append('file', shot);
          await api(`/api/community/posts/${id}/screenshot`, { method: 'POST', body: form });
        }
        text.value = '';
        setShot(null);
        $('#cm-count', el).textContent = '0 / 2000';
        $('#cm-compose', el).hidden = true;
        toast(kind === 'issue' ? 'Reported privately. The AutoApply team has been notified.' : 'Posted');
        filter = '';
        await load();
      });
    });
    drawComposer();
  },
  onOpen() { filter = ''; sort = 'new'; $('#cm-sort', el).value = 'new'; $('#cm-compose', el).hidden = true; },
  onShow: load,
};
