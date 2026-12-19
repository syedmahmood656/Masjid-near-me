// Superadmin: create users, deactivate/reactivate them, reset passwords.
import { S } from '../strings.js';
import { announce, h, toast } from '../ui.js';
import { adminApi } from './api.js';
import { confirmDialog, errorBlock, field, loadingBlock, openDialog, reportError, textInput, withBusy } from './components.js';
import { validEmail } from './forms.js';

const MIN_PASSWORD = 10;

function passwordInput() {
  return h('input', { class: 'input', type: 'password', autocomplete: 'new-password', minlength: String(MIN_PASSWORD), maxlength: '128' });
}

function openCreateDialog(onCreated) {
  const email = field(S.email, textInput('', { type: 'email', inputmode: 'email', autocapitalize: 'none', maxlength: '255' }));
  const password = field(S.password, passwordInput(), { hint: S.uPasswordHint });
  const role = h('select', { class: 'input' }, h('option', { value: 'organiser' }, S.roleLabel.organiser), h('option', { value: 'superadmin' }, S.roleLabel.superadmin));
  const roleField = field(S.uRole, role);
  const formError = h('p', { class: 'form-error', role: 'alert', hidden: true });
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, S.save);
  const cancel = h('button', { class: 'btn btn-ghost', type: 'button' }, S.cancel);
  const form = h('form', { novalidate: true, class: 'dialog-form' }, h('div', { class: 'form-grid' }, email.el, password.el, roleField.el), formError, h('div', { class: 'actions' }, cancel, submit));
  const { close } = openDialog(S.uAddTitle, form);
  cancel.addEventListener('click', close);
  email.control.focus();
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    formError.hidden = true;
    email.setError(validEmail(email.control.value) ? '' : S.uEmailRequired);
    password.setError(password.control.value.length >= MIN_PASSWORD ? '' : S.uPasswordShort);
    if (!validEmail(email.control.value)) return email.control.focus();
    if (password.control.value.length < MIN_PASSWORD) return password.control.focus();
    try {
      await withBusy(submit, S.saving, () => adminApi.createUser({ email: email.control.value.trim(), password: password.control.value, role: role.value }));
      close();
      toast(S.uCreated);
      onCreated();
    } catch (error) {
      formError.textContent = error.message;
      formError.hidden = false;
    }
  });
}

function openResetDialog(user, onDone) {
  const password = field(S.password, passwordInput(), { hint: S.uPasswordHint });
  const formError = h('p', { class: 'form-error', role: 'alert', hidden: true });
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, S.save);
  const cancel = h('button', { class: 'btn btn-ghost', type: 'button' }, S.cancel);
  const form = h('form', { novalidate: true, class: 'dialog-form' }, password.el, formError, h('div', { class: 'actions' }, cancel, submit));
  const { close } = openDialog(S.uResetTitle(user.email), form);
  cancel.addEventListener('click', close);
  password.control.focus();
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (password.control.value.length < MIN_PASSWORD) {
      password.setError(S.uPasswordShort);
      password.control.focus();
      return;
    }
    try {
      await withBusy(submit, S.saving, () => adminApi.updateUser(user.id, { password: password.control.value }));
      close();
      toast(S.uPasswordReset);
      onDone();
    } catch (error) {
      formError.textContent = error.message;
      formError.hidden = false;
    }
  });
}

export async function renderUsers(root, { user: me }) {
  const title = h('h1', { id: 'view-title', tabindex: '-1' }, S.uTitle);
  const add = h('button', { class: 'btn btn-primary', type: 'button' }, S.uAdd);
  const list = h('div', { class: 'm-list' });
  root.replaceChildren(h('div', { class: 'view-head' }, title, add), list);
  document.title = `${S.uTitle} | ${S.adminTitle}`;

  const load = async () => {
    list.replaceChildren(loadingBlock());
    try {
      const users = await adminApi.users();
      list.replaceChildren(...users.map((u) => row(u)));
      announce(`${users.length} ${S.uTitle}`);
    } catch (error) {
      list.replaceChildren(errorBlock(error.message, load));
    }
  };

  const row = (u) => {
    const isMe = u.id === me.id;
    const toggle = h('button', { class: 'btn btn-ghost btn-sm', type: 'button' }, u.is_active ? S.uDeactivate : S.uActivate);
    toggle.disabled = isMe && u.is_active; // you cannot lock yourself out
    toggle.addEventListener('click', async () => {
      if (u.is_active && !(await confirmDialog(S.uDeactivateConfirm(u.email), S.uDeactivate))) return;
      try {
        await adminApi.updateUser(u.id, { is_active: !u.is_active });
        toast(u.is_active ? S.uDeactivated : S.uActivated);
        await load();
      } catch (error) {
        reportError(error);
      }
    });
    const reset = h('button', { class: 'btn btn-secondary btn-sm', type: 'button' }, S.uResetPassword);
    reset.addEventListener('click', () => openResetDialog(u, load));
    const assigned = u.role === 'organiser' ? (u.masjids.length ? u.masjids.map((m) => m.name).join(', ') : S.uNoMasjids) : null;
    return h(
      'article',
      { class: 'm-row' },
      h(
        'div',
        { class: 'm-main' },
        h('h2', { class: 'm-name' }, u.email, isMe && h('span', { class: 'muted' }, ` ${S.uYou}`)),
        h('p', { class: 'm-meta' }, h('span', { class: 'chip-status' }, S.roleLabel[u.role]), h('span', { class: `chip-status ${u.is_active ? 'is-ok' : 'is-missing'}` }, u.is_active ? S.uActive : S.uInactive)),
        assigned && h('p', { class: 'muted' }, `${S.uMasjids}: ${assigned}`),
      ),
      h('div', { class: 'm-actions' }, reset, toggle),
    );
  };

  add.addEventListener('click', () => openCreateDialog(load));
  await load();
}
