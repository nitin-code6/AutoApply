// The public pages' header: signed-in visitors see "Open the app" in place of Sign in and Get started free.
fetch('/api/auth/status', { credentials: 'same-origin' })
  .then((r) => (r.ok ? r.json() : null))
  .then((r) => {
    if (!r || !r.signed_in) return;
    const signin = document.getElementById('signin');
    if (signin) signin.hidden = true;
    const cta = document.getElementById('cta-top');
    if (cta) { cta.textContent = 'Open the app'; cta.href = '/app'; }
  })
  .catch(() => { /* offline: the header stays as it is */ })
  .finally(() => document.documentElement.classList.add('auth-known'));
