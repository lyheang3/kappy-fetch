'use strict';
const tokenInput = document.getElementById('token');
if (tokenInput && location.hash) {
  tokenInput.value = location.hash.slice(1);
  history.replaceState(null, '', '/join');
}
const csrf = () => document.querySelector('[name=csrfmiddlewaretoken]').value;
async function accountAction(data) {
  const response = await fetch('/api/admin', {method: 'POST', headers: {
    'Content-Type': 'application/json', 'X-CSRFToken': csrf()
  }, body: JSON.stringify(data)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Account action failed.');
  return result;
}
const inviteForm = document.getElementById('invite-form');
if (inviteForm) inviteForm.addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const result = await accountAction({action: 'invite', email: document.getElementById('email').value});
    document.getElementById('invite-result').textContent = 'Share privately (shown once): ' + location.origin + result.invite;
    inviteForm.reset();
  } catch (error) { document.getElementById('account-status').textContent = error.message; }
});
document.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', async () => {
  if (!confirm(button.textContent + ' for this account?')) return;
  try {
    await accountAction({action: button.dataset.action, user: Number(button.dataset.user)});
    location.reload();
  } catch (error) { document.getElementById('account-status').textContent = error.message; }
}));
