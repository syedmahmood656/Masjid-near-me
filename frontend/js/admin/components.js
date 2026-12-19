// Small shared building blocks for the admin panel. Text is always set through textContent.
import { S } from '../strings.js';
import { h, toast } from '../ui.js';

let counter = 0;
export const uid = (prefix) => `${prefix}-${++counter}`;

/** A labelled control with optional hint and an error message that screen readers announce. */
export function field(label, control, { hint, wide = false } = {}) {
  if (!control.id) control.id = uid('f');
  const hintEl = hint ? h('p', { class: 'field-hint', id: `${control.id}-hint` }, hint) : null;
  const errorEl = h('p', { class: 'field-error', id: `${control.id}-err`, role: 'alert', hidden: true });
  control.setAttribute('aria-describedby', [hintEl && hintEl.id, errorEl.id].filter(Boolean).join(' '));
  const el = h('div', { class: `field${wide ? ' field-wide' : ''}` }, h('label', { class: 'field-label', for: control.id }, label), control, hintEl, errorEl);
  return {
    el,
    control,
    setError(message) {
      errorEl.textContent = message ?? '';
      errorEl.hidden = !message;
      control.toggleAttribute('aria-invalid', Boolean(message));
    },
  };
}

export const textInput = (value = '', attrs = {}) => {
  const input = h('input', { class: 'input', type: 'text', autocomplete: 'off', ...attrs });
  input.value = value ?? '';
  return input;
};

export const timeInput = (value = '') => {
  const input = h('input', { class: 'input input-time', type: 'time', step: '60' });
  input.value = (value ?? '').slice(0, 5);
  return input;
};

/** Disables a button while an async action runs, showing a busy label. */
export async function withBusy(button, busyLabel, action) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = busyLabel;
  try {
    return await action();
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

export function formatWhen(iso, timeZone) {
  if (!iso) return S.neverUpdated;
  const text = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone }).format(new Date(iso));
  return S.lastUpdated(text);
}

export function loadingBlock() {
  return h('p', { class: 'loading', role: 'status' }, S.loading);
}

export function errorBlock(message, onRetry) {
  return h(
    'div',
    { class: 'message' },
    h('div', { class: 'message-art', 'aria-hidden': 'true' }),
    h('p', {}, message),
    onRetry && retryButton(onRetry),
  );
}

function retryButton(onRetry) {
  const button = h('button', { class: 'btn btn-secondary', type: 'button' }, S.tryAgain);
  button.addEventListener('click', onRetry);
  return button;
}

/** Opens a modal dialog with a title and body; removes itself from the page when closed. */
export function openDialog(title, body) {
  const titleId = uid('dlg-title');
  const closeBtn = h('button', { class: 'icon-btn', type: 'button', 'aria-label': S.close }, h('span', { 'aria-hidden': 'true' }, '\u00d7'));
  const dialog = h('dialog', { class: 'sheet admin-dialog', 'aria-labelledby': titleId }, h('div', { class: 'sheet-head' }, h('h2', { id: titleId }, title), closeBtn), body);
  closeBtn.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  return { dialog, close: () => dialog.close() };
}

/** Yes/no question as a dialog; resolves to true only when confirmed. */
export function confirmDialog(message, confirmLabel = S.confirm) {
  return new Promise((resolve) => {
    let answer = false;
    const yes = h('button', { class: 'btn btn-primary', type: 'button' }, confirmLabel);
    const no = h('button', { class: 'btn btn-ghost', type: 'button' }, S.cancel);
    const { dialog, close } = openDialog(S.confirm, h('div', {}, h('p', { class: 'confirm-text' }, message), h('div', { class: 'actions' }, no, yes)));
    yes.addEventListener('click', () => { answer = true; close(); });
    no.addEventListener('click', close);
    dialog.addEventListener('close', () => resolve(answer));
    no.focus();
  });
}

/** Accessible tab set: arrow keys, Home/End, roving tabindex. items: [{ key, label, content }] */
export function tabs(items, label) {
  const group = uid('tabs');
  const list = h('div', { class: 'tablist', role: 'tablist', 'aria-label': label });
  const buttons = [];
  const panels = [];
  const select = (index, focus = false) => {
    buttons.forEach((b, i) => {
      b.setAttribute('aria-selected', String(i === index));
      b.tabIndex = i === index ? 0 : -1;
      panels[i].hidden = i !== index;
    });
    if (focus) buttons[index].focus();
  };
  items.forEach((item, i) => {
    const button = h('button', { type: 'button', role: 'tab', id: `${group}-tab-${item.key}`, 'aria-controls': `${group}-panel-${item.key}` }, item.label);
    button.addEventListener('click', () => select(i));
    button.addEventListener('keydown', (event) => {
      const move = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: items.length - 1 }[event.key];
      if (move === undefined) return;
      event.preventDefault();
      select((move + items.length) % items.length, true);
    });
    buttons.push(button);
    panels.push(h('div', { class: 'tabpanel', role: 'tabpanel', id: `${group}-panel-${item.key}`, 'aria-labelledby': `${group}-tab-${item.key}`, tabindex: '0' }, item.content));
  });
  list.append(...buttons);
  select(0);
  return h('div', { class: 'tabs' }, list, panels);
}

export function reportError(error, fallback = S.serverError) {
  toast(error?.message || fallback);
}

export function facilityBoxes(selected = {}, keys) {
  const boxes = {};
  const list = h(
    'div',
    { class: 'facility-grid', role: 'group', 'aria-label': S.mFacilities },
    keys.map((key) => {
      const id = uid('fac');
      const box = h('input', { type: 'checkbox', id, checked: Boolean(selected[key]) });
      boxes[key] = box;
      return h('label', { class: 'check', for: id }, box, h('span', {}, S.facilities[key]));
    }),
  );
  return { el: list, values: () => Object.fromEntries(keys.map((k) => [k, boxes[k].checked])) };
}
