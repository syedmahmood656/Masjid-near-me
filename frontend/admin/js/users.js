import { A } from '../../../js/strings.js';
import { h, toast } from '../../../js/ui.js';
import { debounce } from '../../../js/util.js';
import { call } from './api.js';
import { clearErrors, confirmDialog, field, focusFirstError, section, setError, withBusy } from './form.js';

// Unambiguous characters (no 0/O, 1/l/I) so a password read out loud or typed from a screen is not misread.
const ALPHABET = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';

export function generatePassword(length = 14) {
  const bytes = new Uint32Array(length);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (n) => ALPHABET[n % ALPHABET.length]).join('');
}

const when = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

// ============================== users ==============================
export function renderUsers(root, { user: me }) {
  const listBox = h('div', { class: 'row-list' });
  const credentials = h('div', { class: 'credentials', hidden: true, role: 'status' });
  let users = [];

  // ----- add organiser -----
  const email = h('input', { class: 'input', type: 'email', autocomplete: 'off', maxlength: '255' });
  const password = h('input', { class: 'input', type: 'text', autocomplete: 'new-password', maxlength: '128', spellcheck: 'false' });
  const generate = h('button', { class: 'btn btn-secondary', type: 'button', onclick: () => { password.value = generatePassword(); } }, A.generatePassword);
  const message = h('p', { class: 'form-error', role: 'alert' });
  const create = h('button', { class: 'btn btn-primary', type: 'submit' }, A.createOrganiser);
  const form = h('form', { class: 'stack', novalidate: true }, field(A.email, email), field(A.password, password, { hint: A.passwordHint }), h('div', { class: 'actions-row' }, generate, create), message);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    clearErrors(form);
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email.value.trim())) setError(email, A.emailInvalid);
    if (password.value.length < 10) setError(password, A.passwordTooShort);
    if (form.querySelector('[aria-invalid="true"]')) return focusFirstError(form);
    const made = await withBusy(create, () => call('POST', '/users', { json: { email: email.value.trim(), password: password.value } }), { onError: (e) => (message.textContent = e.message) });
    if (!made) return;
    credentials.replaceChildren(h('strong', {}, A.shareDetails), h('p', {}, `${A.email}: ${made.email}`), h('p', {}, `${A.password}: `, h('code', {}, password.value)), h('p', { class: 'hint' }, A.shownOnce));
    credentials.hidden = false;
    form.reset();
    load();
  });

  // ----- list -----
  function userRow(u) {
    const toggle = h('button', { class: 'btn btn-ghost btn-sm', type: 'button' }, u.is_active ? A.deactivate : A.activate);
    toggle.addEventListener('click', async () => {
      if (u.is_active && !(await confirmDialog(A.deactivateConfirm(u.email), A.deactivate))) return;
      if (await withBusy(toggle, () => call('PATCH', `/users/${u.id}`, { json: { is_active: !u.is_active } }))) { toast(u.is_active ? A.deactivated : A.activated); load(); }
    });
    const reset = h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => resetPassword(u) }, A.resetPassword);
    const isOrganiser = u.role === 'organiser';
    return h(
      'div',
      { class: `row static${u.is_active ? '' : ' is-off'}`, role: 'listitem' },
      h('span', { class: 'row-main' }, h('strong', {}, u.email), h('span', { class: 'muted' }, `${isOrganiser ? A.roleOrganiser : A.roleSuperadmin} · ${isOrganiser ? A.masjidsAssigned(u.masjids.length) : A.allMasjids} · ${A.createdOn(when(u.created_at))}`), isOrganiser && u.masjids.length > 0 && h('span', { class: 'muted small' }, u.masjids.map((m) => m.name).join(', '))),
      u.is_active ? null : h('span', { class: 'badge-pill off' }, A.inactive),
      isOrganiser && h('span', { class: 'row-actions' }, reset, toggle),
    );
  }

  async function resetPassword(u) {
    const dialog = h('dialog', { class: 'sheet', 'aria-label': A.resetFor(u.email) });
    const input = h('input', { class: 'input', type: 'text', autocomplete: 'new-password', spellcheck: 'false', value: generatePassword() });
    const err = h('p', { class: 'form-error', role: 'alert' });
    const save = h('button', { class: 'btn btn-primary', type: 'submit' }, A.setPassword);
    const f = h('form', { class: 'stack', novalidate: true }, h('h2', {}, A.resetFor(u.email)), field(A.newPassword, input, { hint: A.passwordHint }), err, h('div', { class: 'actions-row' }, h('button', { class: 'btn btn-ghost', type: 'button', onclick: () => dialog.close() }, A.cancel), save));
    f.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (input.value.length < 10) return setError(input, A.passwordTooShort);
      const done = await withBusy(save, () => call('PATCH', `/users/${u.id}`, { json: { password: input.value } }), { onError: (e) => (err.textContent = e.message) });
      if (done) {
        dialog.close();
        credentials.replaceChildren(h('strong', {}, A.shareDetails), h('p', {}, `${A.email}: ${u.email}`), h('p', {}, `${A.password}: `, h('code', {}, input.value)), h('p', { class: 'hint' }, A.shownOnce));
        credentials.hidden = false;
        credentials.scrollIntoView({ block: 'nearest' });
      }
    });
    dialog.append(f);
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  }

  async function load() {
    try {
      users = await call('GET', '/users');
      listBox.replaceChildren(...users.map(userRow));
    } catch (error) {
      listBox.replaceChildren(h('p', { class: 'form-error' }, error.message));
    }
  }

  root.replaceChildren(h('h1', {}, A.navUsers), credentials, section(A.addOrganiser, h('p', { class: 'hint' }, A.addOrganiserHelp), form), section(A.allUsers, listBox));
  load();
  return () => {};
}

// ============================== assignments ==============================
export function renderAssignments(root) {
  const picker = h('select', { class: 'input', id: 'assign-user' });
  const assignedBox = h('ul', { class: 'plain-list' });
  const results = h('ul', { class: 'plain-list' });
  const status = h('p', { class: 'muted', role: 'status' });
  const search = h('input', { class: 'input', type: 'search', maxlength: '100', placeholder: A.searchMasjids, 'aria-label': A.searchMasjids });
  let organisers = [];
  let token = 0;

  const current = () => organisers.find((u) => String(u.id) === picker.value);

  function drawAssigned() {
    const user = current();
    assignedBox.replaceChildren(
      ...(!user ? [] : user.masjids.length
        ? user.masjids.map((m) => h('li', {}, h('span', {}, h('strong', {}, m.name), m.city && h('span', { class: 'muted' }, ` · ${m.city}`)), h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: async (e) => {
            if (await withBusy(e.currentTarget, () => call('DELETE', `/masjids/${m.id}/organisers/${user.id}`))) { toast(A.organiserRemoved); await reload(); }
          } }, A.remove)))
        : [h('li', { class: 'empty-note' }, A.noAssignmentsForUser)]),
    );
  }

  async function searchMasjids() {
    const mine = ++token;
    const user = current();
    results.replaceChildren();
    if (!user) return;
    try {
      const data = await call('GET', `/masjids?${new URLSearchParams({ q: search.value.trim(), limit: 20 })}`);
      if (mine !== token) return;
      const taken = new Set(user.masjid_ids);
      status.textContent = data.items.length ? '' : A.noMatches;
      results.replaceChildren(
        ...data.items.map((m) => h('li', {}, h('span', {}, h('strong', {}, m.name), m.city && h('span', { class: 'muted' }, ` · ${m.city}`)), taken.has(m.id)
          ? h('span', { class: 'badge-pill' }, A.alreadyAssigned)
          : h('button', { class: 'btn btn-secondary btn-sm', type: 'button', onclick: async (e) => {
              if (await withBusy(e.currentTarget, () => call('POST', `/masjids/${m.id}/organisers`, { json: { user_id: user.id } }))) { toast(A.organiserAdded); await reload(); }
            } }, A.assign))),
      );
    } catch (error) {
      status.textContent = error.message;
    }
  }

  async function reload() {
    const keep = picker.value;
    const users = await call('GET', '/users');
    organisers = users.filter((u) => u.role === 'organiser' && u.is_active);
    picker.replaceChildren(h('option', { value: '' }, organisers.length ? A.chooseOrganiser : A.noOrganisersAvailable), ...organisers.map((u) => h('option', { value: u.id }, u.email)));
    if (organisers.some((u) => String(u.id) === keep)) picker.value = keep;
    drawAssigned();
    searchMasjids();
  }

  picker.addEventListener('change', () => { drawAssigned(); searchMasjids(); });
  search.addEventListener('input', debounce(searchMasjids, 350));
  root.replaceChildren(
    h('h1', {}, A.navAssignments),
    h('p', { class: 'muted' }, A.assignmentsHelp),
    section(null, field(A.organiser, picker)),
    section(A.assignedMasjids, assignedBox),
    section(A.assignMore, search, status, results),
  );
  reload().catch((e) => (status.textContent = e.message));
  return () => { token++; };
}
