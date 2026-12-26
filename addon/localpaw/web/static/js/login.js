// The sign-in page. The token goes in the request body, never in a URL.
const form = document.getElementById('login');
const msg = document.getElementById('msg');
const field = document.getElementById('token');
const go = document.getElementById('go');
const BASE = location.pathname.endsWith('/') ? location.pathname : location.pathname + '/';
const ALERT =
  '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M13,13H11V7H13M13,17H11V15H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z"/></svg>';

// Show a problem in the panel's own banner, mark the field invalid, and keep focus where the fix goes.
function problem(text, { lock = false } = {}) {
  msg.innerHTML = text ? `<div class="si-banner">${ALERT}<div></div></div>` : '';
  if (text) msg.querySelector('.si-banner div').textContent = text;
  if (text && !lock) field.setAttribute('aria-invalid', 'true');
  else field.removeAttribute('aria-invalid');
  field.disabled = lock;
  go.disabled = lock;
  if (!lock) field.focus();
}

form.addEventListener('submit', async e => {
  e.preventDefault();
  problem('');
  if (!field.value.trim()) {
    problem('Enter your panel token.');
    return;
  }
  let r;
  try {
    r = await fetch(BASE + 'api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-LocalPaw-CSRF': '1' },
      body: JSON.stringify({ token: field.value }),
    });
  } catch (err) {
    problem('Could not reach LocalPaw. Check the connection and try again.');
    return;
  }
  if (r.ok) location.reload();
  else if (r.status === 429)
    problem('Too many attempts. Sign-in is paused for 5 minutes for this address.', { lock: true });
  else if (r.status === 503)
    problem(
      'Panel sign-in is on, but no valid token is configured. Set panel_token (at least 24 characters) in the add-on options.',
      { lock: true },
    );
  else problem('That token was not accepted. Check for a missing or extra character.');
});
