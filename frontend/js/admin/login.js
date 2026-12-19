import { S } from '../strings.js';
import { h } from '../ui.js';
import { adminApi } from './api.js';
import { field, textInput, withBusy } from './components.js';
import { validEmail } from './forms.js';

export function renderLogin(root, { notice = '', onSignedIn }) {
  const email = field(S.email, textInput('', { type: 'email', inputmode: 'email', autocomplete: 'username', autocapitalize: 'none', required: true }));
  const password = field(S.password, h('input', { class: 'input', type: 'password', autocomplete: 'current-password', required: true, maxlength: '200' }));
  const message = h('p', { class: 'form-error', role: 'alert', hidden: !notice }, notice);
  const submit = h('button', { class: 'btn btn-primary btn-lg btn-block', type: 'submit' }, S.signIn);
  const form = h('form', { class: 'login-card', novalidate: true }, h('h1', { id: 'view-title', tabindex: '-1' }, S.loginTitle), h('p', { class: 'muted' }, S.loginIntro), message, email.el, password.el, submit);
  root.replaceChildren(h('div', { class: 'login-wrap' }, form));
  document.title = `${S.signIn} | ${S.adminTitle}`;
  email.control.focus();

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    message.hidden = true;
    email.setError('');
    password.setError('');
    if (!validEmail(email.control.value)) {
      email.setError(S.uEmailRequired);
      email.control.focus();
      return;
    }
    if (!password.control.value) {
      password.setError(S.password);
      password.control.focus();
      return;
    }
    try {
      const user = await withBusy(submit, S.signingIn, () => adminApi.login(email.control.value.trim(), password.control.value));
      onSignedIn(user);
    } catch (error) {
      password.control.value = '';
      message.textContent = error.status === 429 ? S.loginBlocked(Math.max(1, Math.ceil(error.retryAfter / 60))) : error.status === 401 ? S.loginFailed : error.message;
      message.hidden = false;
      password.control.focus();
    }
  });
}
