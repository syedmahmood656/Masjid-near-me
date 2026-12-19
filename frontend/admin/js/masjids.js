import { A } from '../../../js/strings.js';
import { h } from '../../../js/ui.js';
import { debounce } from '../../../js/util.js';
import { call } from './api.js';

const PAGE = 50;

export function renderMasjidList(root, { user, isSuper }) {
  let query = '';
  let loaded = 0;
  let total = 0;
  let token = 0;

  const list = h('div', { class: 'row-list', role: 'list' });
  const more = h('button', { class: 'btn btn-secondary', type: 'button', hidden: true }, A.loadMore);
  const status = h('p', { class: 'muted', role: 'status' });

  async function load(reset) {
    const mine = ++token;
    if (reset) {
      loaded = 0;
      list.replaceChildren();
    }
    status.textContent = A.loading;
    try {
      const data = await call('GET', `/masjids?${new URLSearchParams({ q: query, limit: PAGE, offset: loaded })}`);
      if (mine !== token) return;
      total = data.total;
      list.append(...data.items.map(row));
      loaded += data.items.length;
      more.hidden = loaded >= total;
      status.textContent = total ? A.masjidCount(total) : isSuper ? (query ? A.noMatches : A.noMasjidsYet) : A.noAssignments;
    } catch (error) {
      if (mine === token) status.textContent = error.message;
    }
  }

  const row = (m) =>
    h(
      'a',
      { class: 'row', href: `#/masjid/${m.id}`, role: 'listitem' },
      h('span', { class: 'row-main' }, h('strong', {}, m.name), h('span', { class: 'muted' }, [m.city, m.address].filter(Boolean).join(' · ') || A.noAddress)),
      h('span', { class: `badge-pill ${m.source}` }, m.source === 'osm' ? A.sourceOsm : A.sourceManual),
    );

  const search = h('input', { class: 'input', type: 'search', 'aria-label': A.searchMasjids, placeholder: A.searchMasjids, maxlength: '100' });
  search.addEventListener('input', debounce(() => { query = search.value.trim(); load(true); }, 350));
  more.addEventListener('click', () => load(false));

  root.replaceChildren(
    h('div', { class: 'view-head' }, h('h1', {}, isSuper ? A.navMasjids : A.navMyMasjids), isSuper && h('a', { class: 'btn btn-primary', href: '#/masjid/new' }, A.addMasjid)),
    isSuper && h('div', { class: 'toolbar' }, search),
    status,
    list,
    h('div', { class: 'center' }, more),
  );
  load(true);
  return () => { token++; };
}
