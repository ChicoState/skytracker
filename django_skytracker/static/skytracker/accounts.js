for (const input of document.querySelectorAll('input[type="password"]')) {
  if (input.name === 'recovery_code') continue;
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'secondary visibility-toggle';
  toggle.textContent = 'Show password';
  toggle.setAttribute('aria-controls', input.id);
  const label = input.labels[0]?.textContent.replace(/:$/, '') || 'Password';
  toggle.setAttribute('aria-label', 'Show ' + label.toLowerCase());
  toggle.addEventListener('click', () => {
    const visible = input.type === 'password';
    input.type = visible ? 'text' : 'password';
    const action = visible ? 'Hide' : 'Show';
    toggle.textContent = action + ' password';
    toggle.setAttribute('aria-label', action + ' ' + label.toLowerCase());
  });
  input.after(toggle);
}

const password = document.querySelector('input[autocomplete="new-password"]');
const confirmation = password?.form.querySelector(
  'input[name="password2"], input[name="new_password2"]'
);
if (password && confirmation) {
  const feedback = document.createElement('p');
  feedback.className = 'password-feedback';
  feedback.setAttribute('role', 'status');
  confirmation.parentElement.after(feedback);
  function updateFeedback() {
    const feedbackParts = [];
    const minimum = Number(password.form.dataset.passwordMinimum);
    if (password.value && minimum) {
      feedbackParts.push([...password.value].length < minimum
        ? 'Use at least ' + minimum + ' characters.'
        : 'Minimum length met.');
    }
    if (confirmation.value) {
      feedbackParts.push(password.value === confirmation.value ? 'Passwords match.' : 'Passwords differ.');
    }
    const text = feedbackParts.join(' ');
    if (feedback.textContent !== text) feedback.textContent = text;
  }
  password.addEventListener('input', updateFeedback);
  confirmation.addEventListener('input', updateFeedback);
}

const recoveryCodes = document.getElementById('recovery-codes');
const copyButton = document.querySelector('[data-copy-codes]');
const copyStatus = document.querySelector('[data-copy-status]');
if (copyButton && navigator.clipboard) {
  copyButton.hidden = false;
  copyButton.addEventListener('click', async () => {
    const codes = [...recoveryCodes.querySelectorAll('code')].map(code => code.textContent);
    try {
      await navigator.clipboard.writeText(codes.join('\n'));
      copyStatus.textContent = 'Recovery codes copied. Store them somewhere private.';
    } catch {
      copyStatus.textContent = 'Clipboard unavailable. Select and copy the codes manually.';
    }
  });
}

if (recoveryCodes) {
  window.addEventListener('pagehide', () => {
    // Some browsers restore pages from memory even with Cache-Control: no-store.
    recoveryCodes.replaceChildren();
    copyButton.hidden = true;
    copyStatus.textContent = 'Recovery codes are hidden. You can generate a new set from Security.';
  });
}
