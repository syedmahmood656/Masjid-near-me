import { A } from '../../js/strings.js';
import { $, h, toast } from '../../js/ui.js';
import { renderEditor, renderNewMasjid } from './editor.js';
import { renderLogin } from './login.js';
import { renderMasjidList } from './masjids.js';
import { restoreSession, session, signOut } from './api.js';
import { renderAssignments, renderUsers } from './users.js';

const root = $('#admin-root');
const userArea = $('#user-area');
let cleanup = null;
let routeToken = 0;

const isSuper = () => session.user?.role === 'superadmin';
const navigate = (hash) => { location.hash = hash; };

function parseRoute(hash) {
  if (hash === '#/masjid/new') return { name: 'new' };
  let m = /^#\/masjid\/(\d+)(?:\/(daily|jumuah|eid|photo|details|organisers))?$/.exec(hash);
  if (m) return { name: 'editor', id: Number(m[1]), tab: m[2] ?? 'daily' };
  if (hash === '#/users') return { name: 'users' };
  if (hash === '#/assignments') return { name: 'assignments' };
  return { name: 'list' };
}

function renderNav(current) {
  const links = isSuper()
    ? [['#/', A.navMasjids, 'list'], ['#/users', A.navUsers, 'users'], ['#/assignments', A.navAssignments, 'assignments']]
    : [['#/', A.navMyMasjids, 'list']];
  return h('nav', { class: 'admin-nav', 'aria-label': A.mainNav }, ...links.map(([href, label, name]) => h('a', { href, 'aria-current': current === name || (current === 'editor' || current === 'new') && name === 'list' ? 'page' : false }, label)));
}

async function route() {
  const mine = ++routeToken;
  cleanup?.();
  cleanup = null;
  const r = parseRoute(location.hash);
  if (!isSuper() && ['new', 'users', 'assignments'].includes(r.name)) {
    toast(A.notAllowed);
    return navigate('#/');
  }
  const view = h('div', { class: 'view' });
  $('#admin-nav').replaceChildren(renderNav(r.name));
  root.replaceChildren(view);
  const ctx = { user: session.user, isSuper: isSuper(), navigate };
  let result;
  if (r.name === 'new') result = renderNewMasjid(view, ctx);
  else if (r.name === 'editor') result = await renderEditor(view, { ...ctx, id: r.id, tab: r.tab });
  else if (r.name === 'users') result = renderUsers(view, ctx);
  else if (r.name === 'assignments') result = renderAssignments(view, ctx);
  else result = renderMasjidList(view, ctx);
  if (mine !== routeToken) result?.(); // navigated away while loading
  else cleanup = result ?? null;
  window.scrollTo(0, 0);
  const heading = view.querySelector('h1');
  heading?.setAttribute('tabindex', '-1');
}

function showApp() {
  userArea.replaceChildren(
    h('span', { class: 'who' }, session.user.email, h('span', { class: 'role' }, isSuper() ? A.roleSuperadmin : A.roleOrganiser)),
    h('button', { class: 'header-btn', type: 'button', onclick: () => { signOut(); showLogin(); } }, A.signOut),
  );
  userArea.hidden = false;
  window.addEventListener('hashchange', route);
  route();
}

function showLogin(notice = '') {
  window.removeEventListener('hashchange', route);
  cleanup?.();
  cleanup = null;
  routeToken++;
  userArea.hidden = true;
  $('#admin-nav').replaceChildren();
  history.replaceState(null, '', location.pathname);
  renderLogin(root, { notice, onSignedIn: showApp });
}

window.addEventListener('admin:signed-out', () => showLogin(A.sessionExpired));

document.title = A.pageTitle;
$('#brand-logo').addEventListener('error', (e) => (e.target.hidden = true));
restoreSession().then((user) => (user ? showApp() : showLogin()));
