import { A } from '../../../js/strings.js';
import { h } from '../../../js/ui.js';
import { login } from './api.js';
import { field, withBusy } from './form.js';

export function renderLogin(root, { notice = '', onSignedIn }) {
  const email = h('input', { class: 'input', type: 'email', autocomplete: 'username', required: true, autofocus: true, maxlength: '255' });
  const password = h('input', { class: 'input', type: 'password', autocomplete: 'current-password', required: true, maxlength: '128' });
  const error = h('p', { class: 'form-error', role: 'alert' });
  const submit = h('button', { class: 'btn btn-primary btn-block btn-lg', type: 'submit' }, A.signIn);

  const form = h(
    'form',
    { class: 'login-card', novalidate: true },
    h('h1', {}, A.signInTitle),
    h('p', { class: 'muted' }, A.signInHelp),
    notice && h('p', { class: 'hero-message', role: 'status' }, notice),
    field(A.email, email),
    field(A.password, password),
    error,
    submit,
  );
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    error.textContent = '';
    if (!email.value.trim() || !password.value) {
      error.textContent = A.enterEmailAndPassword;
      return;
    }
    const user = await withBusy(submit, () => login(email.value.trim(), password.value), { busyLabel: A.signingIn, onError: (e) => (error.textContent = e.message) });
    if (user) onSignedIn(user);
    else password.select();
  });
  root.replaceChildren(h('div', { class: 'login-wrap' }, form));
  email.focus();
}
