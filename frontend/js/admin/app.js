// Admin panel shell: sign-in state, hash router and navigation.
import { S } from '../strings.js';
import { $, applyStrings, h } from '../ui.js';
import { adminApi, setSessionEndHandler } from './api.js';
import { renderAssignments } from './assignments.js';
import { renderDashboard } from './dashboard.js';
import { renderEditor } from './editor.js';
import { renderLogin } from './login.js';
import { renderMasjids } from './masjids.js';
import { renderUsers } from './users.js';

const root = $('#admin-root');
let user = null;
let navToken = 0; // lets a slow view notice it has been navigated away from

const NAV = [
  { href: '#/', label: () => S.navDashboard, match: (p) => p === '/' || p.startsWith('/masjid/'), view: renderDashboard },
  { href: '#/masjids', label: () => S.navMasjids, match: (p) => p === '/masjids', view: renderMasjids, superOnly: true },
  { href: '#/users', label: () => S.navUsers, match: (p) => p === '/users', view: renderUsers, superOnly: true },
  { href: '#/assignments', label: () => S.navAssignments, match: (p) => p === '/assignments', view: renderAssignments, superOnly: true },
];

const currentPath = () => (location.hash.replace(/^#/, '') || '/').replace(/\/+$/, '') || '/';

function showLogin(notice = '') {
  user = null;
  root.replaceChildren(h('main', { id: 'admin-main', class: 'admin-main' }));
  renderLogin($('#admin-main'), {
    notice,
    onSignedIn: (signedIn) => {
      user = signedIn;
      if (!location.hash || location.hash === '#/login') location.hash = '#/';
      showShell();
    },
  });
}

function showShell() {
  const who = h('span', { class: 'who' }, user.email, h('span', { class: 'role-chip' }, S.roleLabel[user.role]));
  const signOut = h('button', { class: 'btn btn-ghost btn-sm', type: 'button' }, S.signOut);
  signOut.addEventListener('click', async () => {
    await adminApi.logout();
    location.hash = '#/';
    showLogin();
  });
  const items = NAV.filter((n) => !n.superOnly || user.role === 'superadmin');
  const nav = h('nav', { class: 'admin-nav', 'aria-label': S.navLabel }, items.map((n) => h('a', { href: n.href, dataset: { path: n.href } }, n.label())));
  root.replaceChildren(...[
    h('div', { class: 'admin-bar' }, who, signOut),
    items.length > 1 ? nav : null,
    h('main', { id: 'admin-main', class: 'admin-main' }),
  ].filter(Boolean)); // replaceChildren would otherwise turn a null into the text "null"
  route();
}

async function route() {
  if (!user) return;
  const path = currentPath();
  const main = $('#admin-main');
  if (!main) return;
  const token = ++navToken;
  const editor = /^\/masjid\/(\d+)$/.exec(path);

  document.querySelectorAll('.admin-nav a').forEach((a) => {
    const item = NAV.find((n) => n.href === a.dataset.path);
    if (item?.match(path)) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });

  const ctx = { user };
  if (editor) {
    await renderEditor(main, { id: Number(editor[1]), user });
  } else {
    const item = NAV.find((n) => n.match(path) && (!n.superOnly || user.role === 'superadmin'));
    if (!item) {
      location.hash = '#/';
      return;
    }
    await item.view(main, ctx);
  }
  if (token === navToken) {
    $('#view-title')?.focus({ preventScroll: false });
    window.scrollTo({ top: 0 });
  }
}

async function boot() {
  applyStrings();
  document.title = S.adminTitle;
  setSessionEndHandler(() => showLogin(S.sessionEnded));
  window.addEventListener('hashchange', route);
  const logo = $('#brand-logo');
  logo?.addEventListener('error', () => logo.remove(), { once: true });

  user = await adminApi.resume();
  if (user) showShell();
  else showLogin();
}

boot();
