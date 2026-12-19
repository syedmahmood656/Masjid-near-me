// Dashboard: the masjids the signed-in user manages (superadmins see all, with search).
import { S } from '../strings.js';
import { announce, h } from '../ui.js';
import { debounce } from '../util.js';
import { adminApi } from './api.js';
import { errorBlock, loadingBlock } from './components.js';

/**
 * Rows for a list of masjids. In the Masjids tab (`onEdit`) each row has an Edit details button;
 * on the dashboard each row links to the timings editor.
 */
export function masjidRows(items, { emptyText, onEdit = null, superView = false }) {
  if (!items.length) return [h('div', { class: 'message' }, h('div', { class: 'message-art', 'aria-hidden': 'true' }), h('p', {}, emptyText))];
  return items.map((m) => {
    const where = [m.address, m.city].filter(Boolean).join(', ');
    const action = onEdit
      ? (() => {
          const button = h('button', { class: 'btn btn-secondary btn-sm', type: 'button' }, S.mEdit);
          button.addEventListener('click', () => onEdit(m));
          return button;
        })()
      : null;
    return h(
      'article',
      { class: 'm-row' },
      h(
        'div',
        { class: 'm-main' },
        h('h2', { class: 'm-name' }, m.name),
        where && h('p', { class: 'muted' }, where),
        h(
          'p',
          { class: 'm-meta' },
          h('span', { class: `chip-status ${m.has_timings ? 'is-ok' : 'is-missing'}` }, m.has_timings ? S.timingsAdded : S.timingsNotAddedAdmin),
          superView && h('span', { class: 'chip-status' }, S.mSourceLabel[m.source] ?? m.source),
        ),
      ),
      h('div', { class: 'm-actions' }, action, h('a', { class: 'btn btn-primary btn-sm', href: `#/masjid/${m.id}` }, S.editTimings)),
    );
  });
}

const PAGE = 50;

export async function renderDashboard(root, { user }) {
  const isSuper = user.role === 'superadmin';
  const title = h('h1', { id: 'view-title', tabindex: '-1' }, isSuper ? S.dashTitleSuper : S.dashTitleOrganiser);
  const search = h('input', { class: 'input', type: 'search', 'aria-label': S.dashSearch, placeholder: S.dashSearch });
  const list = h('div', { class: 'm-list' });
  const more = h('button', { class: 'btn btn-secondary', type: 'button', hidden: true }, S.loadMore);
  root.replaceChildren(title, h('div', { class: 'search-row' }, search), list, h('div', { class: 'actions' }, more));
  document.title = `${title.textContent} | ${S.adminTitle}`;

  let offset = 0;
  const load = async (append = false) => {
    if (!append) {
      offset = 0;
      list.replaceChildren(loadingBlock());
    }
    try {
      const data = await adminApi.masjids({ q: search.value.trim(), limit: PAGE, offset });
      const empty = search.value.trim() ? S.dashEmptySearch : S.dashEmptyOrganiser;
      const rows = masjidRows(data.items, { emptyText: empty, superView: isSuper });
      if (append) list.append(...rows);
      else list.replaceChildren(...rows);
      offset += data.items.length;
      more.hidden = offset >= data.total;
      announce(S.dashTotal(data.total));
    } catch (error) {
      list.replaceChildren(errorBlock(error.message, () => load()));
    }
  };
  search.addEventListener('input', debounce(() => load(), 300));
  more.addEventListener('click', () => load(true));
  await load();
}
