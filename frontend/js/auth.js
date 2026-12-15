// Sign in, sign up (email code + password), password reset, and Google sign-in.
import { bindToggle } from './lib/theme.js';

const $ = (s) => document.querySelector(s);
const ERRORS = {
  google_cancelled: 'Google sign-in was cancelled.',
  google_state: 'Google sign-in expired. Please try again.',
  google_token: 'Google sign-in failed. Please try again.',
  google_verify: 'Could not verify your Google account.',
  google_unverified: 'Your Google email is not verified.',
  disabled: 'This account has been disabled. Contact the site owner if you think this is a mistake.',
};
const GOOGLE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.8z"/><path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.1 0-5.8-2.1-6.7-5H1.3v3.1A12 12 0 0 0 12 24z"/><path fill="#FBBC05" d="M5.3 14.3a7.2 7.2 0 0 1 0-4.6V6.6H1.3a12 12 0 0 0 0 10.8z"/><path fill="#EA4335" d="M12 4.8c1.7 0 3.3.6 4.5 1.8l3.4-3.4A12 12 0 0 0 1.3 6.6l4 3.1c.9-2.9 3.6-4.9 6.7-4.9z"/></svg>';

let signupEmail = '', signupName = '', resetEmail = '';

function show(view) {
  document.querySelectorAll('[data-view]').forEach((s) => (s.hidden = s.dataset.view !== view));
  const titles = { signin: 'Sign in', signup: 'Create account', verify: 'Check your email', forgot: 'Reset password' };
  document.title = `${titles[view]} · AutoApply`;
  hideAlert();
  const first = document.querySelector(`[data-view="${view}"] input:not([type=hidden])`);
  if (first) setTimeout(() => first.focus(), 0);
}

function alertBox(message, ok = false) {
  const a = $('#alert');
  a.textContent = message;
  a.className = 'alert ' + (ok ? 'alert-ok' : 'alert-error');
  a.hidden = false;
}
const hideAlert = () => ($('#alert').hidden = true);

async function post(path, body) {
  const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new Error(typeof d === 'string' ? d : d?.[0]?.msg || 'Something went wrong. Please try again.');
  }
  return data;
}

function onSubmit(form, fn) {
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    hideAlert();
    try { await fn(); } catch (err) { alertBox(err.message); } finally { btn.disabled = false; }
  });
}

const goApp = () => location.assign('/app');

onSubmit($('#f-signin'), async () => {
  await post('/api/auth/login', { email: $('#si-email').value, password: $('#si-pass').value, remember: $('#si-remember').checked });
  goApp();
});

onSubmit($('#f-signup'), async () => {
  signupName = $('#su-name').value.trim();
  signupEmail = $('#su-email').value.trim();
  await post('/api/auth/signup/start', { email: signupEmail, name: signupName });
  $('#v-email').textContent = signupEmail;
  show('verify');
  alertBox(`We sent a code to ${signupEmail}.`, true);
  startResendCountdown();
});

onSubmit($('#f-verify'), async () => {
  await post('/api/auth/signup/verify', { email: signupEmail, name: signupName, code: $('#v-code').value, password: $('#v-pass').value });
  goApp();
});

// "Send a new code" waits out the server's one-minute pause, with a visible countdown.
const RESEND_AFTER = 60;
let resendTimer = null;
function startResendCountdown(seconds = RESEND_AFTER) {
  const btn = $('#resend');
  clearInterval(resendTimer);
  let left = seconds;
  const paint = () => {
    btn.disabled = left > 0;
    btn.textContent = left > 0 ? `Send a new code in 0:${String(left).padStart(2, '0')}` : 'Send a new code';
  };
  paint();
  resendTimer = setInterval(() => { left -= 1; paint(); if (left <= 0) clearInterval(resendTimer); }, 1000);
}

$('#resend').addEventListener('click', async () => {
  try {
    await post('/api/auth/signup/start', { email: signupEmail, name: signupName });
    alertBox('A new code is on its way.', true);
    startResendCountdown();
  } catch (err) {
    alertBox(err.message);
    const wait = /wait a minute/i.test(err.message);
    if (wait) startResendCountdown();
  }
});

onSubmit($('#f-forgot'), async () => {
  resetEmail = $('#fo-email').value.trim();
  await post('/api/auth/reset/start', { email: resetEmail });
  $('#f-forgot').hidden = true;
  $('#f-reset').hidden = false;
  alertBox(`If an account exists for ${resetEmail}, a code is on its way.`, true);
  $('#re-code').focus();
});

onSubmit($('#f-reset'), async () => {
  await post('/api/auth/reset/verify', { email: resetEmail, code: $('#re-code').value, password: $('#re-pass').value });
  goApp();
});

// Switch views without reloading.
document.querySelectorAll('[data-go]').forEach((a) => a.addEventListener('click', (e) => {
  e.preventDefault();
  const view = a.dataset.go;
  history.pushState(null, '', { signin: '/login', signup: '/signup', forgot: '/forgot' }[view]);
  if (view === 'forgot') { $('#f-forgot').hidden = false; $('#f-reset').hidden = true; }
  show(view);
}));

function initialView() {
  if (location.pathname.startsWith('/signup')) return 'signup';
  if (location.pathname.startsWith('/forgot')) return 'forgot';
  return 'signin';
}
window.addEventListener('popstate', () => show(initialView()));

// Google button (only when the server has Google sign-in set up) and any error from the Google redirect.
fetch('/api/auth/config').then((r) => r.json()).then((cfg) => {
  if (!cfg.google) return;
  document.querySelectorAll('[data-google]').forEach((box) => {
    box.innerHTML = `<a class="btn btn-google btn-lg" href="/api/auth/google/start">${GOOGLE_ICON} Continue with Google</a>
      <div class="divider">or</div>`;
  });
}).catch(() => {});

// Already signed in: go straight to the app.
fetch('/api/auth/status').then((r) => r.json()).then((r) => { if (r.signed_in) goApp(); }).catch(() => {});

bindToggle($('#theme'));
show(initialView());
const err = new URLSearchParams(location.search).get('error');
if (err) alertBox(ERRORS[err] || 'Sign-in failed. Please try again.');

// The password rule under each new-password field turns green once it is met (the server checks it again).
document.querySelectorAll('input[autocomplete="new-password"]').forEach((input) => {
  const hint = input.parentElement.querySelector('.hint');
  if (!hint) return;
  input.addEventListener('input', () => {
    const v = input.value;
    hint.classList.toggle('rule-ok', v.length >= 8 && new TextEncoder().encode(v).length <= 72 && !/^\d+$/.test(v) && !/^\p{L}+$/u.test(v));
  });
});
