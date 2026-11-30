'use strict';

if (location.hash) {
  const tokenInput = document.getElementById('token');
  if (tokenInput) {
    tokenInput.value = location.hash.slice(1);
    history.replaceState(null, '', '/join');
  }
}
// Opening a second invite on /join can change only the fragment and reuse the previous form.
if (location.pathname === '/join') window.addEventListener('hashchange', () => {
  if (location.hash) location.reload();
});

function showError(element, message) {
  element.textContent = message;
  element.hidden = !message;
}

document.addEventListener('submit', async event => {
  const form = event.target;
  if (form.id !== 'join-form') return;
  event.preventDefault();
  const button = form.querySelector('button');
  if (button.disabled) return;
  button.disabled = true;
  try {
    const response = await fetch(form.action, {
      method: 'POST', body: new URLSearchParams(new FormData(form))
    });
    const next = new DOMParser().parseFromString(await response.text(), 'text/html');
    const panel = next.querySelector('[data-access-panel]');
    if (!panel) throw new Error('Reload your original invitation link and try again.');
    const retryForm = panel.querySelector('#join-form');
    if (retryForm) {
      // Keep secrets only in the open form when the server rejects a password.
      for (const name of ['token', 'new_password1', 'new_password2']) {
        retryForm.elements[name].value = form.elements[name].value;
      }
    }
    form.closest('[data-access-panel]').replaceWith(panel);
    document.title = next.title;
    (panel.querySelector('[aria-invalid="true"]') || panel.querySelector('#join-errors') || panel.querySelector('h1')).focus();
  } catch {
    const error = document.getElementById('join-errors');
    showError(error, 'Could not submit your password. Check your connection and reopen your original invitation if it has expired.');
    error.focus();
  } finally { button.disabled = false; }
});

async function accountAction(data) {
  const response = await fetch('/api/admin', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value},
    body: JSON.stringify(data)
  });
  if (response.status === 401) {
    location.replace('/login?expired=1');
    throw new Error('Your session has ended. Sign in again to continue.');
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'The account action failed. Reload to check the current state.');
  return result;
}

const inviteForm = document.getElementById('invite-form');
if (inviteForm) inviteForm.addEventListener('submit', async event => {
  event.preventDefault();
  const button = inviteForm.querySelector('button');
  if (button.disabled) return;
  const resultText = document.getElementById('invite-result');
  const inviteLink = document.getElementById('invite-link');
  const linkField = document.getElementById('invite-link-field');
  const errorText = document.getElementById('invite-error');
  const refreshMembers = document.getElementById('refresh-members');
  const email = document.getElementById('email').value.trim();
  showError(errorText, '');
  button.disabled = true;
  try {
    const result = await accountAction({action: 'invite', email});
    resultText.textContent = 'Copy this link before leaving. Share it privately with ' + email + '.';
    inviteLink.value = location.origin + result.invite;
    linkField.hidden = false;
    refreshMembers.hidden = false;
    inviteForm.reset();
    inviteLink.focus();
    inviteLink.select();
  } catch (error) { showError(errorText, error.message); }
  finally { button.disabled = false; }
});

document.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', async () => {
  const row = button.closest('.member-row');
  if (!confirm(button.textContent.trim() + ' for ' + row.querySelector('h3').textContent + '?')) return;
  const errorText = row.querySelector('[role="alert"]');
  showError(errorText, '');
  button.disabled = true;
  try {
    await accountAction({action: button.dataset.action, user: Number(button.dataset.user)});
    location.reload();
  } catch (error) {
    showError(errorText, error.message);
    button.disabled = false;
  }
}));
