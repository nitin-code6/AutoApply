// The toolbar popup: connect to AutoApply, start or stop applying, and see what the extension is doing.
const $ = (id) => document.getElementById(id);
const send = (cmd) => chrome.runtime.sendMessage({ cmd });
const IN_TAB = new URLSearchParams(location.search).has('tab');  // opened as a page, not the toolbar popup
const openTab = () => { chrome.tabs.create({ url: chrome.runtime.getURL('popup.html?tab=1') }); window.close(); };
document.body.classList.toggle('tab', IN_TAB);

async function show() {
  const { key, show: showTab, draft } = await chrome.storage.local.get(['key', 'show', 'draft']);
  $('connect').hidden = !!key;
  $('main').hidden = !key;
  if (!key) {
    // Connecting means copying from the AutoApply site: in a tab, nothing closes when you switch to it.
    if (!IN_TAB) { openTab(); return; }
    $('code').value = draft || '';
    $('code').focus();
    return;
  }
  $('show').checked = !!showTab;
  if (await counts()) refresh();
  send('checkin');  // picks up a Start from AutoApply right away
}

async function counts() {
  const r = await send('me');
  if (r.error) { $('status').textContent = r.error; return false; }
  $('who').textContent = r.me.email;
  $('applied').textContent = `${r.me.applied_today}/${r.me.cap}`;
  $('applied-bar').style.width = `${r.me.cap ? Math.min(100, Math.round((100 * r.me.applied_today) / r.me.cap)) : 0}%`;
  $('queued').textContent = r.me.queued;
  const recent = r.me.recent || [];
  $('recent-box').hidden = !recent.length;
  $('recent').innerHTML = '';
  for (const j of recent) {  // textContent only: titles come from job posts
    const li = document.createElement('li');
    const when = (j.applied_at || '').replace('T', ' ').slice(0, 16);
    const tile = Object.assign(document.createElement('b'), { className: 'tile', textContent: (j.company || '?').trim().charAt(0).toUpperCase() });
    tile.setAttribute('aria-hidden', 'true');
    li.append(tile, Object.assign(document.createElement('span'), { textContent: `${j.title} · ${j.company}` }),
      Object.assign(document.createElement('small'), { textContent: when }));
    $('recent').append(li);
  }
  return true;
}

let lastStatus = '';
async function refresh() {
  const s = await send('state');
  if (s.status !== lastStatus && lastStatus) counts();  // something happened: update the numbers
  lastStatus = s.status;
  $('status').textContent = s.status;
  $('btn-stop').disabled = !s.running;
  $('live').classList.toggle('on', !!s.running);  // a spinner while it works, a grey dot when idle
}

$('btn-connect').addEventListener('click', async () => {
  const error = $('connect-error');
  error.hidden = true;
  // The code from Setup is "<AutoApply address>#<key>".
  const code = $('code').value.trim();
  const cut = code.indexOf('#');
  let origin = '';
  try { origin = new URL(code.slice(0, cut)).origin; } catch { origin = ''; }
  const key = cut > 0 ? code.slice(cut + 1).trim() : '';
  if (!origin || !key) {
    error.textContent = 'Paste the whole connection code from the Setup page (use its Copy button).';
    error.hidden = false;
    return;
  }
  await chrome.storage.local.set({ site: origin, key });
  const r = await send('me');
  if (r.error) {
    await chrome.storage.local.remove('key');
    error.textContent = r.error;
    error.hidden = false;
    return;
  }
  await chrome.storage.local.remove('draft');
  show();
});
// Chrome closes the popup when you click elsewhere: keep what was pasted.
$('code').addEventListener('input', (e) => chrome.storage.local.set({ draft: e.target.value }));
$('code').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('btn-connect').click(); });

$('btn-dashboard').addEventListener('click', async () => {
  const { site } = await chrome.storage.local.get('site');
  chrome.tabs.create({ url: `${site}/app#dashboard` });
  window.close();
});
$('btn-stop').addEventListener('click', async () => { await send('stop'); setTimeout(refresh, 300); });
$('show').addEventListener('change', (e) => chrome.storage.local.set({ show: e.target.checked }));
$('btn-tab').addEventListener('click', openTab);
$('btn-disconnect').addEventListener('click', async () => {
  await send('disconnect');  // AutoApply then shows "not connected", and this code stops working
  await chrome.storage.local.remove(['key']);
  show();
});

show();
setInterval(() => { if (!$('main').hidden) refresh(); }, 1500);
