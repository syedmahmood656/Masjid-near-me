import { A, S } from '../../../js/strings.js';
import { h, masjidMedia, toast } from '../../../js/ui.js';
import { call } from './api.js';
import { clearErrors, confirmDialog, field, focusFirstError, section, setError, timeValue, withBusy } from './form.js';
import { masjidForm } from './masjid-form.js';

const PRAYERS = ['fajr', 'dhuhr', 'asr', 'maghrib', 'isha'];
const MAX_PHOTO = 3 * 1024 * 1024;

const timeInput = (value, label) => h('input', { class: 'input', type: 'time', step: '60', value: value ?? '', 'aria-label': label });
const save = (label = A.save) => h('button', { class: 'btn btn-primary', type: 'submit' }, label);

// ============================== daily ==============================
function dailyPanel(masjid) {
  const rows = PRAYERS.map((prayer) => {
    const current = masjid.daily.find((d) => d.prayer === prayer);
    const azaan = timeInput(current?.azaan_time, `${S.prayers[prayer]} ${A.azaan}`);
    const jamaat = timeInput(current?.jamaat_time, `${S.prayers[prayer]} ${A.jamaat}`);
    jamaat.id = `jamaat-${prayer}`; // setError() finds the message slot by this id
    jamaat.setAttribute('aria-describedby', `${jamaat.id}-err`);
    const clear = h('button', { class: 'icon-btn small', type: 'button', 'aria-label': A.clearPrayer(S.prayers[prayer]), onclick: () => { azaan.value = ''; jamaat.value = ''; setError(jamaat, ''); } }, h('span', { 'aria-hidden': 'true' }, '×'));
    return {
      prayer, azaan, jamaat,
      el: h('div', { class: 'time-row' }, h('strong', { class: 'time-label' }, S.prayers[prayer]), h('div', { class: 'time-pair' }, h('label', {}, h('span', { class: 'sub' }, A.azaan), azaan), h('label', {}, h('span', { class: 'sub' }, A.jamaat), jamaat)), clear, h('p', { class: 'field-error time-error', id: `${jamaat.id}-err`, role: 'alert' })),
    };
  });
  const message = h('p', { class: 'form-error', role: 'alert' });
  const button = save(A.saveTimings);
  const form = h('form', { class: 'stack', novalidate: true }, h('p', { class: 'hint' }, A.dailyHelp), ...rows.map((r) => r.el), message, button);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    clearErrors(form);
    for (const r of rows) {
      if (r.azaan.value && r.jamaat.value && r.jamaat.value < r.azaan.value) setError(r.jamaat, A.jamaatBeforeAzaan);
    }
    if (form.querySelector('[aria-invalid="true"]')) return focusFirstError(form);
    const body = { daily: rows.map((r) => ({ prayer: r.prayer, azaan_time: timeValue(r.azaan), jamaat_time: timeValue(r.jamaat) })) };
    const saved = await withBusy(button, () => call('PUT', `/masjids/${masjid.id}/timings`, { json: body }), { onError: (e) => (message.textContent = e.message) });
    if (saved) {
      saved.forEach((d) => { const r = rows.find((x) => x.prayer === d.prayer); r.azaan.value = d.azaan_time ?? ''; r.jamaat.value = d.jamaat_time ?? ''; });
      toast(A.timingsSaved);
    }
  });
  return form;
}

// ============================== jumu'ah ==============================
function jumuahPanel(masjid) {
  let shifts = masjid.jumuah.map((s) => ({ khutbah: s.khutbah_time ?? '', jamaat: s.jamaat_time ?? '', notes: s.notes ?? '' }));
  const list = h('div', { class: 'stack' });
  const message = h('p', { class: 'form-error', role: 'alert' });
  const add = h('button', { class: 'btn btn-secondary', type: 'button' }, A.addShift);
  const button = save(A.saveJumuah);

  function draw() {
    list.replaceChildren(
      ...(shifts.length ? shifts.map(card) : [h('p', { class: 'empty-note' }, A.noJumuah)]),
    );
    add.disabled = shifts.length >= 5;
  }
  function card(shift, index) {
    const khutbah = timeInput(shift.khutbah, A.khutbahTime);
    const jamaat = timeInput(shift.jamaat, A.jamaatTime);
    const notes = h('input', { class: 'input', maxlength: '200', value: shift.notes, placeholder: A.jumuahNotesPlaceholder });
    khutbah.addEventListener('input', () => (shift.khutbah = khutbah.value));
    jamaat.addEventListener('input', () => (shift.jamaat = jamaat.value));
    notes.addEventListener('input', () => (shift.notes = notes.value));
    return h(
      'div',
      { class: 'shift-card' },
      h('div', { class: 'shift-head' }, h('strong', {}, S.jumuahShift(index + 1)), h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => { shifts.splice(index, 1); draw(); } }, A.remove)),
      h('div', { class: 'two-col' }, field(A.khutbahTime, khutbah), field(A.jamaatTime, jamaat)),
      field(A.notes, notes),
    );
  }
  add.addEventListener('click', () => { shifts.push({ khutbah: '', jamaat: '', notes: '' }); draw(); list.querySelector('.shift-card:last-child input')?.focus(); });
  draw();

  const form = h('form', { class: 'stack', novalidate: true }, h('p', { class: 'hint' }, A.jumuahHelp), list, add, message, button);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    message.textContent = '';
    if (shifts.some((s) => !s.khutbah && !s.jamaat)) { message.textContent = A.shiftNeedsTime; return; }
    const body = { shifts: shifts.map((s) => ({ khutbah_time: s.khutbah || null, jamaat_time: s.jamaat || null, notes: s.notes.trim() || null })) };
    const saved = await withBusy(button, () => call('PUT', `/masjids/${masjid.id}/jumuah`, { json: body }), { onError: (e) => (message.textContent = e.message) });
    if (saved) { shifts = saved.map((s) => ({ khutbah: s.khutbah_time ?? '', jamaat: s.jamaat_time ?? '', notes: s.notes ?? '' })); draw(); toast(A.jumuahSaved); }
  });
  return form;
}

// ============================== eid ==============================
function eidPanel(masjid) {
  const thisYear = new Date().getFullYear();
  let entries = masjid.eid.map((e) => ({ type: e.eid_type, year: String(e.year), takbeer: e.takbeer_time ?? '', jamaat: e.jamaat_time ?? '', place: e.location_note ?? '', notes: e.notes ?? '' }));
  const list = h('div', { class: 'stack' });
  const message = h('p', { class: 'form-error', role: 'alert' });
  const add = h('button', { class: 'btn btn-secondary', type: 'button' }, A.addEid);
  const button = save(A.saveEid);

  function draw() {
    list.replaceChildren(...(entries.length ? entries.map(card) : [h('p', { class: 'empty-note' }, A.noEid)]));
    add.disabled = entries.length >= 20;
  }
  function card(entry, index) {
    const type = h('select', { class: 'input' }, h('option', { value: 'fitr' }, A.eidFitr), h('option', { value: 'adha' }, A.eidAdha));
    type.value = entry.type;
    const year = h('input', { class: 'input', type: 'number', min: '2000', max: '2100', value: entry.year, inputmode: 'numeric' });
    const takbeer = timeInput(entry.takbeer, A.takbeerTime);
    const jamaat = timeInput(entry.jamaat, A.jamaatTime);
    const place = h('input', { class: 'input', maxlength: '200', value: entry.place, placeholder: A.eidPlacePlaceholder });
    const notes = h('input', { class: 'input', maxlength: '500', value: entry.notes });
    type.addEventListener('change', () => (entry.type = type.value));
    year.addEventListener('input', () => (entry.year = year.value));
    takbeer.addEventListener('input', () => (entry.takbeer = takbeer.value));
    jamaat.addEventListener('input', () => (entry.jamaat = jamaat.value));
    place.addEventListener('input', () => (entry.place = place.value));
    notes.addEventListener('input', () => (entry.notes = notes.value));
    return h(
      'div',
      { class: 'shift-card' },
      h('div', { class: 'shift-head' }, h('strong', {}, `#${index + 1}`), h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => { entries.splice(index, 1); draw(); } }, A.remove)),
      h('div', { class: 'two-col' }, field(A.eidType, type), field(A.year, year)),
      h('div', { class: 'two-col' }, field(A.takbeerTime, takbeer), field(A.jamaatTime, jamaat)),
      field(A.eidPlace, place),
      field(A.notes, notes),
    );
  }
  add.addEventListener('click', () => { entries.push({ type: 'fitr', year: String(thisYear), takbeer: '', jamaat: '', place: '', notes: '' }); draw(); list.querySelector('.shift-card:last-child select')?.focus(); });
  draw();

  const form = h('form', { class: 'stack', novalidate: true }, h('p', { class: 'hint' }, A.eidHelp), list, add, message, button);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    message.textContent = '';
    const years = entries.map((e) => Number(e.year));
    if (years.some((y) => !Number.isInteger(y) || y < 2000 || y > 2100)) { message.textContent = A.yearInvalid; return; }
    if (entries.some((e) => !e.takbeer && !e.jamaat)) { message.textContent = A.eidNeedsTime; return; }
    if (new Set(entries.map((e) => `${e.type}-${e.year}`)).size !== entries.length) { message.textContent = A.eidDuplicate; return; }
    const body = { entries: entries.map((e) => ({ eid_type: e.type, year: Number(e.year), takbeer_time: e.takbeer || null, jamaat_time: e.jamaat || null, location_note: e.place.trim() || null, notes: e.notes.trim() || null })) };
    const saved = await withBusy(button, () => call('PUT', `/masjids/${masjid.id}/eid`, { json: body }), { onError: (e) => (message.textContent = e.message) });
    if (saved) { entries = saved.map((e) => ({ type: e.eid_type, year: String(e.year), takbeer: e.takbeer_time ?? '', jamaat: e.jamaat_time ?? '', place: e.location_note ?? '', notes: e.notes ?? '' })); draw(); toast(A.eidSaved); }
  });
  return form;
}

// ============================== photo ==============================
function photoPanel(masjid) {
  const preview = h('div', { class: 'photo-preview' });
  const input = h('input', { class: 'input', type: 'file', accept: 'image/jpeg,image/png,image/webp', id: 'photo-file' });
  const message = h('p', { class: 'form-error', role: 'alert' });
  const upload = h('button', { class: 'btn btn-primary', type: 'submit' }, A.uploadPhoto);
  const remove = h('button', { class: 'btn btn-ghost', type: 'button' }, A.removePhoto);

  function draw() {
    preview.replaceChildren(masjidMedia({ name: masjid.name, photo_url: masjid.photo_url }));
    remove.hidden = !masjid.photo_url;
  }
  draw();

  const form = h('form', { class: 'stack', novalidate: true }, h('p', { class: 'hint' }, A.photoHelp), preview, field(A.choosePhoto, input), message, h('div', { class: 'actions-row' }, upload, remove));
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    message.textContent = '';
    const file = input.files[0];
    if (!file) { message.textContent = A.noFileChosen; return; }
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) { message.textContent = A.photoType; return; }
    if (file.size > MAX_PHOTO) { message.textContent = A.photoTooBig; return; }
    const body = new FormData();
    body.append('file', file);
    const done = await withBusy(upload, () => call('POST', `/masjids/${masjid.id}/photo`, { form: body }), { busyLabel: A.uploading, onError: (e) => (message.textContent = e.message) });
    if (done) { masjid.photo_url = done.photo_url; input.value = ''; draw(); toast(A.photoSaved); }
  });
  remove.addEventListener('click', async () => {
    if (!(await confirmDialog(A.removePhotoConfirm, A.removePhoto))) return;
    const done = await withBusy(remove, () => call('DELETE', `/masjids/${masjid.id}/photo`));
    if (done) { masjid.photo_url = null; draw(); toast(A.photoRemoved); }
  });
  return form;
}

// ============================== details (superadmin) ==============================
function detailsPanel(masjid, ctx) {
  const form = masjidForm({
    masjid,
    submitLabel: A.saveDetails,
    onSubmit: async (payload) => {
      const updated = await call('PATCH', `/masjids/${masjid.id}`, { json: payload });
      Object.assign(masjid, updated);
      ctx.onRenamed(updated.name);
      toast(A.detailsSaved);
    },
  });
  return { element: form.element, mount: form.mount, destroy: form.destroy };
}

// ============================== organisers (superadmin) ==============================
function organisersPanel(masjid) {
  const list = h('ul', { class: 'plain-list' });
  const select = h('select', { class: 'input' });
  const addButton = h('button', { class: 'btn btn-primary', type: 'submit' }, A.assign);
  const message = h('p', { class: 'form-error', role: 'alert' });
  let assigned = masjid.organisers;

  async function loadChoices() {
    const users = await call('GET', '/users');
    const taken = new Set(assigned.map((o) => o.id));
    const options = users.filter((u) => u.role === 'organiser' && u.is_active && !taken.has(u.id));
    select.replaceChildren(h('option', { value: '' }, options.length ? A.chooseOrganiser : A.noOrganisersAvailable), ...options.map((u) => h('option', { value: u.id }, u.email)));
    addButton.disabled = !options.length;
  }
  function draw() {
    list.replaceChildren(
      ...(assigned.length
        ? assigned.map((o) =>
            h('li', {}, h('span', {}, o.email, !o.is_active && h('span', { class: 'badge-pill off' }, A.inactive)), h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: async (e) => {
              const next = await withBusy(e.currentTarget, () => call('DELETE', `/masjids/${masjid.id}/organisers/${o.id}`));
              if (next) { assigned = next; draw(); loadChoices(); toast(A.organiserRemoved); }
            } }, A.remove)),
          )
        : [h('li', { class: 'empty-note' }, A.noOrganisers)]),
    );
  }
  draw();
  loadChoices().catch((e) => (message.textContent = e.message));

  const form = h('form', { class: 'stack', novalidate: true }, h('p', { class: 'hint' }, A.organisersHelp), list, h('div', { class: 'picker-search' }, select, addButton), message);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!select.value) { message.textContent = A.chooseOrganiser; return; }
    message.textContent = '';
    const next = await withBusy(addButton, () => call('POST', `/masjids/${masjid.id}/organisers`, { json: { user_id: Number(select.value) } }), { onError: (e) => (message.textContent = e.message) });
    if (next) { assigned = next; draw(); loadChoices(); toast(A.organiserAdded); }
  });
  return form;
}

// ============================== the screen ==============================
export async function renderEditor(root, { id, tab, isSuper, navigate }) {
  root.replaceChildren(h('p', { class: 'muted', role: 'status' }, A.loading));
  let masjid;
  try {
    masjid = await call('GET', `/masjids/${id}`);
  } catch (error) {
    root.replaceChildren(h('div', { class: 'message' }, h('h2', {}, error.status === 403 || error.status === 404 ? A.cannotOpenMasjid : A.loadFailed), h('p', {}, error.message), h('a', { class: 'btn btn-secondary', href: '#/' }, A.backToList)));
    return undefined;
  }

  const title = h('h1', {}, masjid.name);
  const cleanups = [];
  const panels = [
    { key: 'daily', label: A.tabDaily, build: () => dailyPanel(masjid) },
    { key: 'jumuah', label: A.tabJumuah, build: () => jumuahPanel(masjid) },
    { key: 'eid', label: A.tabEid, build: () => eidPanel(masjid) },
    { key: 'photo', label: A.tabPhoto, build: () => photoPanel(masjid) },
  ];
  if (isSuper) {
    panels.push({ key: 'details', label: A.tabDetails, build: () => detailsPanel(masjid, { onRenamed: (n) => (title.textContent = n) }) });
    panels.push({ key: 'organisers', label: A.tabOrganisers, build: () => organisersPanel(masjid) });
  }

  const tablist = h('div', { class: 'tablist scroll', role: 'tablist', 'aria-label': A.sections });
  const body = h('div', { class: 'tabpanel', role: 'tabpanel', tabindex: '0' });
  let active = null;

  function select(key, { focus = false, updateUrl = true } = {}) {
    cleanups.splice(0).forEach((fn) => fn());
    active = panels.find((p) => p.key === key) ?? panels[0];
    [...tablist.children].forEach((b) => { const on = b.dataset.key === active.key; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; if (on && focus) b.focus(); });
    body.id = `panel-${active.key}`;
    body.setAttribute('aria-labelledby', `tab-${active.key}`);
    const built = active.build();
    if (built.element) { // a panel with a map
      body.replaceChildren(built.element);
      built.mount();
      cleanups.push(built.destroy);
    } else {
      body.replaceChildren(built);
    }
    if (updateUrl) history.replaceState(null, '', `#/masjid/${masjid.id}/${active.key}`);
  }

  panels.forEach((p, i) => {
    const button = h('button', { type: 'button', role: 'tab', id: `tab-${p.key}`, 'aria-controls': `panel-${p.key}`, dataset: { key: p.key } }, p.label);
    button.addEventListener('click', () => select(p.key));
    button.addEventListener('keydown', (event) => {
      const move = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: panels.length - 1 }[event.key];
      if (move === undefined) return;
      event.preventDefault();
      select(panels[(move + panels.length) % panels.length].key, { focus: true });
    });
    tablist.append(button);
  });

  root.replaceChildren(
    h('p', {}, h('a', { class: 'back-link', href: '#/' }, `← ${A.backToList}`)),
    h('div', { class: 'view-head' }, h('div', {}, title, h('p', { class: 'muted' }, [masjid.city, masjid.address].filter(Boolean).join(' · '))), h('a', { class: 'btn btn-ghost', href: `/#/masjid/${masjid.id}`, target: '_blank', rel: 'noopener' }, A.viewPublic)),
    h('div', { class: 'tabs' }, tablist, body),
  );
  select(tab, { updateUrl: false });
  return () => cleanups.splice(0).forEach((fn) => fn());
}

// ============================== add masjid (superadmin) ==============================
export function renderNewMasjid(root, { navigate }) {
  const form = masjidForm({
    submitLabel: A.createMasjid,
    onSubmit: async (payload) => {
      const created = await call('POST', '/masjids', { json: payload });
      toast(A.masjidCreated);
      navigate(`#/masjid/${created.id}/daily`);
    },
  });
  root.replaceChildren(h('p', {}, h('a', { class: 'back-link', href: '#/' }, `← ${A.backToList}`)), h('h1', {}, A.addMasjid), h('p', { class: 'muted' }, A.addMasjidHelp), section(null, form.element));
  form.mount();
  return form.destroy;
}
