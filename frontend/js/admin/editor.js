// Masjid editor: daily, Jumu'ah, Eid and photo, each saved on its own.
import { S } from '../strings.js';
import { announce, h, toast } from '../ui.js';
import { adminApi } from './api.js';
import { errorBlock, confirmDialog, field, formatWhen, loadingBlock, reportError, tabs, timeInput, textInput, withBusy } from './components.js';
import { MAX_SHIFTS, PRAYER_ORDER, buildDaily, buildEid, buildJumuah, photoProblem, yearInZone } from './forms.js';
import { openMasjidDialog } from './masjids.js';

export async function renderEditor(root, { id, user }) {
  root.replaceChildren(loadingBlock());
  let masjid;
  let timings;
  try {
    [masjid, timings] = await Promise.all([adminApi.masjid(id), adminApi.timings(id)]);
  } catch (error) {
    root.replaceChildren(
      error.status === 403 || error.status === 404
        ? errorBlock(error.status === 403 ? S.notYourMasjid : S.notFound)
        : errorBlock(error.message, () => renderEditor(root, { id, user })),
    );
    return;
  }

  const state = { masjid, timings };
  const title = h('h1', { id: 'view-title', tabindex: '-1' }, masjid.name);
  const sub = h('p', { class: 'muted' }, [masjid.address, masjid.city].filter(Boolean).join(', '));
  let editDetails = null;
  if (user.role === 'superadmin') {
    editDetails = h('button', { class: 'btn btn-ghost btn-sm', type: 'button' }, S.mEdit);
    editDetails.addEventListener('click', () =>
      openMasjidDialog({
        masjid: state.masjid,
        onSaved: (updated) => {
          state.masjid = updated;
          title.textContent = updated.name;
          sub.textContent = [updated.address, updated.city].filter(Boolean).join(', ');
        },
      }),
    );
  }

  root.replaceChildren(
    h('a', { class: 'back-link', href: '#/' }, `\u2190 ${S.back}`),
    h('div', { class: 'view-head' }, h('div', {}, title, sub), editDetails),
    tabs(
      [
        { key: 'daily', label: S.tabDaily, content: dailyPanel(state) },
        { key: 'jumuah', label: S.tabJumuah, content: jumuahPanel(state) },
        { key: 'eid', label: S.tabEid, content: eidPanel(state) },
        { key: 'photo', label: S.tabPhoto, content: photoPanel(state) },
      ],
      S.editorTabs,
    ),
  );
  document.title = `${masjid.name} | ${S.adminTitle}`;
  announce(masjid.name);
}

function updatedLine(state, iso) {
  return h('p', { class: 'muted updated' }, formatWhen(iso, state.timings.timezone));
}

/** Shows the first error key under its field and returns true if any exist. */
function showErrors(errors, fields) {
  let first = null;
  for (const [key, f] of Object.entries(fields)) {
    f.setError(errors[key] ? S[errors[key]] : '');
    if (errors[key] && !first) first = f.control;
  }
  if (first) {
    toast(S.fixErrors);
    first.focus();
  }
  return Boolean(first);
}

function actionBar(saveButton) {
  return h('div', { class: 'actions sticky-actions' }, saveButton);
}

// ---------- daily ----------
function dailyPanel(state) {
  const byPrayer = Object.fromEntries(state.timings.daily.map((d) => [d.prayer, d]));
  const rows = PRAYER_ORDER.map((prayer) => {
    const azaan = field(S.azaan, timeInput(byPrayer[prayer]?.azaan_time));
    const jamaat = field(S.jamaat, timeInput(byPrayer[prayer]?.jamaat_time));
    const clear = h('button', { class: 'btn btn-ghost btn-sm', type: 'button', 'aria-label': S.clearRowFor(S.prayers[prayer]) }, S.clearRow);
    clear.addEventListener('click', () => {
      azaan.control.value = '';
      jamaat.control.value = '';
      jamaat.setError('');
    });
    const el = h('fieldset', { class: 'time-row' }, h('legend', {}, S.prayers[prayer]), h('div', { class: 'row-fields' }, azaan.el, jamaat.el, clear));
    return { prayer, azaan, jamaat, el };
  });
  const updated = updatedLine(state, state.timings.daily_updated_at);
  const save = h('button', { class: 'btn btn-primary', type: 'submit' }, S.save);
  const form = h('form', { novalidate: true }, h('p', { class: 'muted' }, S.dailyIntro), rows.map((r) => r.el), updated, actionBar(save));
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const { payload, errors } = buildDaily(rows.map((r) => ({ prayer: r.prayer, azaan: r.azaan.control.value, jamaat: r.jamaat.control.value })));
    if (showErrors(errors, Object.fromEntries(rows.map((r) => [r.prayer, r.jamaat])))) return;
    try {
      const saved = await withBusy(save, S.saving, () => adminApi.saveDaily(state.masjid.id, payload));
      state.timings = saved;
      updated.textContent = formatWhen(saved.daily_updated_at, saved.timezone);
      toast(S.saved);
    } catch (error) {
      reportError(error);
    }
  });
  return form;
}

// ---------- jumu'ah ----------
function jumuahPanel(state) {
  let shifts = state.timings.jumuah.map((s) => ({ khutbah: s.khutbah_time ?? '', jamaat: s.jamaat_time ?? '', notes: s.notes ?? '' }));
  const list = h('div', { class: 'shift-list' });
  const add = h('button', { class: 'btn btn-secondary', type: 'button' }, S.addShift);
  const updated = updatedLine(state, state.timings.jumuah_updated_at);
  const save = h('button', { class: 'btn btn-primary', type: 'submit' }, S.save);
  let fields = [];

  const readDom = () => {
    shifts = fields.map((f) => ({ khutbah: f.khutbah.control.value, jamaat: f.jamaat.control.value, notes: f.notes.control.value }));
  };
  const draw = (focusLast = false) => {
    fields = shifts.map((shift, index) => {
      const khutbah = field(S.khutbah, timeInput(shift.khutbah));
      const jamaat = field(S.jamaat, timeInput(shift.jamaat));
      const notes = field(S.jumuahNote, textInput(shift.notes, { maxlength: '200' }), { wide: true });
      const remove = h('button', { class: 'btn btn-ghost btn-sm', type: 'button', 'aria-label': `${S.remove} ${S.adminJumuahShift(index + 1)}` }, S.remove);
      remove.addEventListener('click', () => {
        readDom();
        shifts.splice(index, 1);
        draw();
      });
      const el = h('fieldset', { class: 'time-row' }, h('legend', {}, S.adminJumuahShift(index + 1)), h('div', { class: 'row-fields' }, khutbah.el, jamaat.el, remove), notes.el);
      return { khutbah, jamaat, notes, el };
    });
    list.replaceChildren(...(fields.length ? fields.map((f) => f.el) : [h('p', { class: 'muted' }, S.jumuahEmpty)]));
    add.disabled = shifts.length >= MAX_SHIFTS;
    if (focusLast && fields.length) fields.at(-1).khutbah.control.focus();
  };
  add.addEventListener('click', () => {
    readDom();
    shifts.push({ khutbah: '', jamaat: '', notes: '' });
    draw(true);
  });
  draw();

  const form = h('form', { novalidate: true }, h('p', { class: 'muted' }, S.jumuahIntro), list, add, updated, actionBar(save));
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    readDom();
    const { payload, errors } = buildJumuah(shifts);
    fields.forEach((f) => f.jamaat.setError(''));
    if (showErrors(errors, Object.fromEntries(fields.map((f, i) => [i, f.jamaat])))) return;
    try {
      const saved = await withBusy(save, S.saving, () => adminApi.saveJumuah(state.masjid.id, payload));
      state.timings = saved;
      updated.textContent = formatWhen(saved.jumuah_updated_at, saved.timezone);
      toast(S.saved);
    } catch (error) {
      reportError(error);
    }
  });
  return form;
}

// ---------- eid ----------
function eidPanel(state) {
  const year = yearInZone(state.timings.timezone);
  const existing = Object.fromEntries(state.timings.eid.map((e) => [`${e.eid_type}-${e.year}`, e]));
  const blocks = [];
  for (const y of [year, year + 1]) {
    for (const type of ['fitr', 'adha']) {
      const key = `${type}-${y}`;
      const e = existing[key];
      const takbeer = field(S.takbeer, timeInput(e?.takbeer_time));
      const jamaat = field(S.jamaat, timeInput(e?.jamaat_time));
      const location = field(S.adminEidLocation, textInput(e?.location_note, { maxlength: '200' }), { wide: true });
      const notes = field(S.eidNotes, textInput(e?.notes, { maxlength: '500' }), { wide: true });
      const el = h('fieldset', { class: 'time-row' }, h('legend', {}, S.eidFor(type === 'fitr' ? S.eidFitr : S.eidAdha, y)), h('div', { class: 'row-fields' }, takbeer.el, jamaat.el), location.el, notes.el);
      blocks.push({ key, eid_type: type, year: y, takbeer, jamaat, location, notes, el });
    }
  }
  const updated = updatedLine(state, state.timings.eid_updated_at);
  const save = h('button', { class: 'btn btn-primary', type: 'submit' }, S.save);
  const form = h('form', { novalidate: true }, h('p', { class: 'muted' }, S.eidIntro), blocks.map((b) => b.el), updated, actionBar(save));
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const { payload, errors } = buildEid(
      blocks.map((b) => ({ eid_type: b.eid_type, year: b.year, takbeer: b.takbeer.control.value, jamaat: b.jamaat.control.value, location: b.location.control.value, notes: b.notes.control.value })),
    );
    if (showErrors(errors, Object.fromEntries(blocks.map((b) => [b.key, b.jamaat])))) return;
    try {
      const saved = await withBusy(save, S.saving, () => adminApi.saveEid(state.masjid.id, payload));
      state.timings = saved;
      updated.textContent = formatWhen(saved.eid_updated_at, saved.timezone);
      toast(S.saved);
    } catch (error) {
      reportError(error);
    }
  });
  return form;
}

// ---------- photo ----------
function photoPanel(state) {
  const preview = h('div', { class: 'photo-preview' });
  const input = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', class: 'input' });
  const choose = field(S.photoChoose, input);
  const upload = h('button', { class: 'btn btn-primary', type: 'button' }, S.photoUpload);
  const remove = h('button', { class: 'btn btn-ghost', type: 'button' }, S.photoRemove);
  let objectUrl = null;

  const showCurrent = () => {
    const url = state.masjid.photo_url;
    preview.replaceChildren(url ? h('img', { src: url, alt: S.photoCurrent }) : h('p', { class: 'muted' }, S.photoNone));
    remove.hidden = !url;
  };
  showCurrent();

  input.addEventListener('change', () => {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    const file = input.files[0];
    const problem = file ? photoProblem(file) : null;
    choose.setError(problem ? S[problem] : '');
    if (file && !problem) {
      objectUrl = URL.createObjectURL(file);
      preview.replaceChildren(h('img', { src: objectUrl, alt: '' }));
    } else {
      showCurrent();
    }
  });
  upload.addEventListener('click', async () => {
    const file = input.files[0];
    const problem = photoProblem(file);
    if (problem) {
      choose.setError(S[problem]);
      input.focus();
      return;
    }
    try {
      state.masjid = await withBusy(upload, S.saving, () => adminApi.uploadPhoto(state.masjid.id, file));
      input.value = '';
      showCurrent();
      toast(S.photoUploaded);
    } catch (error) {
      choose.setError(error.message);
    }
  });
  remove.addEventListener('click', async () => {
    if (!(await confirmDialog(S.photoConfirmRemove, S.photoRemove))) return;
    try {
      state.masjid = await adminApi.removePhoto(state.masjid.id);
      showCurrent();
      toast(S.photoRemoved);
    } catch (error) {
      reportError(error);
    }
  });
  return h('div', {}, h('p', { class: 'muted' }, S.photoIntro), preview, choose.el, h('div', { class: 'actions' }, upload, remove));
}

