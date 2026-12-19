// Superadmin: choose a masjid, then add or remove the organisers who may edit it.
import { S } from '../strings.js';
import { announce, h, toast } from '../ui.js';
import { debounce } from '../util.js';
import { adminApi } from './api.js';
import { confirmDialog, errorBlock, field, loadingBlock, reportError, withBusy } from './components.js';

export async function renderAssignments(root) {
  const title = h('h1', { id: 'view-title', tabindex: '-1' }, S.aTitle);
  const search = h('input', { class: 'input', type: 'search', 'aria-label': S.aSearch, placeholder: S.aSearch });
  const matches = h('ul', { class: 'pick-list', 'aria-label': S.aSearch });
  const detail = h('section', { class: 'assign-detail', 'aria-live': 'polite' }, h('p', { class: 'muted' }, S.aPick));
  root.replaceChildren(title, h('p', { class: 'muted' }, S.aIntro), search, matches, detail);
  document.title = `${S.aTitle} | ${S.adminTitle}`;

  let selected = null;

  const showMasjid = async (masjid) => {
    selected = masjid;
    detail.replaceChildren(loadingBlock());
    try {
      const [organisers, users] = await Promise.all([adminApi.organisers(masjid.id), adminApi.users()]);
      const assignedIds = new Set(organisers.map((o) => o.id));
      const candidates = users.filter((u) => u.role === 'organiser' && u.is_active && !assignedIds.has(u.id));

      const items = organisers.length
        ? organisers.map((o) => {
            const remove = h('button', { class: 'btn btn-ghost btn-sm', type: 'button', 'aria-label': `${S.remove} ${o.email}` }, S.remove);
            remove.addEventListener('click', async () => {
              if (!(await confirmDialog(S.aRemoveConfirm(o.email, masjid.name), S.remove))) return;
              try {
                await adminApi.unassign(masjid.id, o.id);
                toast(S.aUnassigned);
                await showMasjid(masjid);
              } catch (error) {
                reportError(error);
              }
            });
            return h('li', { class: 'assigned' }, h('span', {}, o.email, !o.is_active && h('span', { class: 'muted' }, ` (${S.uInactive})`)), remove);
          })
        : [h('li', { class: 'muted' }, S.aNone)];

      const select = h('select', { class: 'input' }, h('option', { value: '' }, S.aAddOption), candidates.map((u) => h('option', { value: String(u.id) }, u.email)));
      const picker = field(S.aAddLabel, select);
      const assign = h('button', { class: 'btn btn-primary', type: 'button' }, S.aAssign);
      assign.addEventListener('click', async () => {
        if (!select.value) {
          picker.setError(S.aAddOption);
          select.focus();
          return;
        }
        try {
          await withBusy(assign, S.saving, () => adminApi.assign(masjid.id, Number(select.value)));
          toast(S.aAssigned);
          await showMasjid(masjid);
        } catch (error) {
          reportError(error);
        }
      });

      detail.replaceChildren(
        h('h2', {}, S.aOrganisers(masjid.name)),
        h('ul', { class: 'assigned-list' }, items),
        candidates.length ? h('div', { class: 'assign-form' }, picker.el, assign) : h('p', { class: 'muted' }, S.aNoCandidates),
      );
      announce(S.aOrganisers(masjid.name));
    } catch (error) {
      detail.replaceChildren(errorBlock(error.message, () => showMasjid(masjid)));
    }
  };

  const find = async () => {
    try {
      const data = await adminApi.masjids({ q: search.value.trim(), limit: 8 });
      matches.replaceChildren(
        ...data.items.map((m) => {
          const button = h('button', { class: 'pick', type: 'button', 'aria-pressed': String(selected?.id === m.id) }, h('span', { class: 'm-name' }, m.name), m.city && h('span', { class: 'muted' }, ` ${m.city}`));
          button.addEventListener('click', () => {
            matches.querySelectorAll('.pick').forEach((b) => b.setAttribute('aria-pressed', 'false'));
            button.setAttribute('aria-pressed', 'true');
            showMasjid(m);
          });
          return h('li', {}, button);
        }),
      );
      if (!data.items.length) matches.replaceChildren(h('li', { class: 'muted' }, S.dashEmptySearch));
    } catch (error) {
      matches.replaceChildren(h('li', {}, error.message));
    }
  };
  search.addEventListener('input', debounce(find, 300));
  await find();
}
