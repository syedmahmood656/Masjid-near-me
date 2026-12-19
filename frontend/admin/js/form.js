// Small form helpers shared by the admin views.
import { A } from '../../js/strings.js';
import { h, toast } from '../../js/ui.js';
import { ApiError } from './api.js';

let counter = 0;

/** A labelled input with a hint and an error slot (announced to screen readers when it fills). */
export function field(label, input, { hint } = {}) {
  const id = input.id || (input.id = `f${++counter}`);
  input.setAttribute('aria-describedby', `${id}-err${hint ? ` ${id}-hint` : ''}`);
  return h(
    'div',
    { class: 'field' },
    h('label', { class: 'field-label', for: id }, label),
    input,
    hint && h('p', { class: 'hint', id: `${id}-hint` }, hint),
    h('p', { class: 'field-error', id: `${id}-err`, role: 'alert' }),
  );
}

export function setError(input, message) {
  const slot = document.getElementById(`${input.id}-err`);
  if (slot) slot.textContent = message ?? '';
  if (message) input.setAttribute('aria-invalid', 'true');
  else input.removeAttribute('aria-invalid');
}

export function clearErrors(root) {
  root.querySelectorAll('[aria-invalid]').forEach((el) => setError(el, ''));
  root.querySelectorAll('.form-error').forEach((el) => (el.textContent = ''));
}

/** Focuses the first invalid field so keyboard and screen-reader users land on the problem. */
export function focusFirstError(root) {
  root.querySelector('[aria-invalid="true"]')?.focus();
}

/** Disables a button while a task runs (optionally showing `busyLabel`); API errors become a toast or go to `onError`. */
export async function withBusy(button, task, { onError, busyLabel } = {}) {
  const label = button.textContent;
  if (busyLabel) button.textContent = busyLabel;
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  try {
    return await task();
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (onError) onError(error);
    else toast(error.message);
    return undefined;
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
    button.textContent = label;
  }
}

export function confirmDialog(message, confirmLabel = A.confirm) {
  return new Promise((resolve) => {
    const dialog = h(
      'dialog',
      { class: 'sheet', 'aria-label': message },
      h('p', { class: 'confirm-text' }, message),
      h(
        'div',
        { class: 'actions-row' },
        h('button', { class: 'btn btn-ghost', type: 'button', onclick: () => dialog.close('cancel') }, A.cancel),
        h('button', { class: 'btn btn-primary', type: 'button', onclick: () => dialog.close('ok') }, confirmLabel),
      ),
    );
    dialog.addEventListener('close', () => {
      resolve(dialog.returnValue === 'ok');
      dialog.remove();
    });
    document.body.append(dialog);
    dialog.showModal();
  });
}

export const timeValue = (input) => input.value || null;

export function section(title, ...children) {
  return h('section', { class: 'panel-card' }, title && h('h3', {}, title), ...children);
}
