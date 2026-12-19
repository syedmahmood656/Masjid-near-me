// Superadmin: add masjids and edit their details (name, address, city, phone, facilities).
import { S } from '../strings.js';
import { announce, h, toast } from '../ui.js';
import { adminApi } from './api.js';
import { errorBlock, facilityBoxes, field, loadingBlock, openDialog, textInput, withBusy } from './components.js';
import { FACILITY_KEYS, facilitiesPayload, parseCoords, textOrNull } from './forms.js';
import { debounce } from '../util.js';
import { masjidRows } from './dashboard.js';

/** Dialog used both to add a masjid (no `masjid`) and to edit one. */
export function openMasjidDialog({ masjid = null, onSaved }) {
  const editing = Boolean(masjid);
  const name = field(S.mName, textInput(masjid?.name, { maxlength: '255', required: true }));
  const address = field(S.mAddress, textInput(masjid?.address, { maxlength: '500' }), { wide: true });
  const city = field(S.mCity, textInput(masjid?.city, { maxlength: '120' }));
  const phone = field(S.mPhone, textInput(masjid?.phone, { type: 'tel', maxlength: '60', inputmode: 'tel' }));
  const lat = field(S.mLat, textInput('', { inputmode: 'decimal' }));
  const lng = field(S.mLng, textInput('', { inputmode: 'decimal' }));
  const facilities = facilityBoxes(masjid?.facilities ?? {}, FACILITY_KEYS);
  const formError = h('p', { class: 'form-error', role: 'alert', hidden: true });
  const submit = h('button', { class: 'btn btn-primary', type: 'submit' }, S.save);
  const cancel = h('button', { class: 'btn btn-ghost', type: 'button' }, S.cancel);

  const form = h(
    'form',
    { novalidate: true, class: 'dialog-form' },
    h('div', { class: 'form-grid' }, name.el, city.el, address.el, phone.el, !editing && lat.el, !editing && lng.el),
    editing ? h('p', { class: 'field-hint' }, S.mLocationFixed) : h('p', { class: 'field-hint' }, S.mCoordsHint),
    h('p', { class: 'field-label' }, S.mFacilities),
    facilities.el,
    formError,
    h('div', { class: 'actions' }, cancel, submit),
  );
  const { close } = openDialog(editing ? S.mEditTitle : S.mAddTitle, form);
  cancel.addEventListener('click', close);
  name.control.focus();

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    formError.hidden = true;
    [name, lat, lng].forEach((f) => f.setError(''));
    const nameValue = name.control.value.trim();
    if (nameValue.length < 2) {
      name.setError(S.mNameRequired);
      name.control.focus();
      return;
    }
    const body = {
      name: nameValue,
      address: textOrNull(address.control.value),
      city: textOrNull(city.control.value),
      phone: textOrNull(phone.control.value),
      facilities: facilitiesPayload(facilities.values()),
    };
    if (!editing) {
      const coords = parseCoords(lat.control.value, lng.control.value);
      if (!coords) {
        lat.setError(S.mBadCoords);
        lat.control.focus();
        return;
      }
      Object.assign(body, coords);
    }
    try {
      const saved = await withBusy(submit, S.saving, () => (editing ? adminApi.updateMasjid(masjid.id, body) : adminApi.createMasjid(body)));
      close();
      toast(editing ? S.mUpdated : S.mCreated);
      onSaved(saved);
    } catch (error) {
      formError.textContent = error.message;
      formError.hidden = false;
    }
  });
}

export async function renderMasjids(root) {
  const title = h('h1', { id: 'view-title', tabindex: '-1' }, S.mTitle);
  const add = h('button', { class: 'btn btn-primary', type: 'button' }, S.mAdd);
  const search = h('input', { class: 'input', type: 'search', 'aria-label': S.dashSearch, placeholder: S.dashSearch });
  const results = h('div', { class: 'm-list' });
  root.replaceChildren(h('div', { class: 'view-head' }, title, add), search, results);
  document.title = `${S.mTitle} | ${S.adminTitle}`;

  const load = async () => {
    results.replaceChildren(loadingBlock());
    try {
      const data = await adminApi.masjids({ q: search.value.trim(), limit: 100 });
      results.replaceChildren(
        ...masjidRows(data.items, {
          emptyText: S.dashEmptySearch,
          superView: true,
          onEdit: (m) => openMasjidDialog({ masjid: m, onSaved: load }),
        }),
      );
      announce(S.dashTotal(data.total));
    } catch (error) {
      results.replaceChildren(errorBlock(error.message, load));
    }
  };
  search.addEventListener('input', debounce(load, 300));
  add.addEventListener('click', () => openMasjidDialog({ onSaved: load }));
  await load();
}
