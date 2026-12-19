// DOM helpers and presentational components. Text is always set via textContent (never innerHTML),
// so masjid names coming from OpenStreetMap cannot inject markup.
import { S } from './strings.js';
import { directionLinks, fmt12, formatDistance, initialOf } from './util.js';

export const $ = (selector, root = document) => root.querySelector(selector);

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === false || value == null) continue;
    if (key === 'class') el.className = value;
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else el.setAttribute(key, value === true ? '' : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    el.append(child.nodeType ? child : document.createTextNode(child));
  }
  return el;
}

/** Fills static markup from strings.js: data-s (text), data-s-placeholder, data-s-aria. */
export function applyStrings(root = document) {
  document.title = S.pageTitle;
  root.querySelectorAll('[data-s]').forEach((el) => (el.textContent = S[el.dataset.s]));
  root.querySelectorAll('[data-s-html]').forEach((el) => (el.innerHTML = S[el.dataset.sHtml]));
  root.querySelectorAll('[data-s-placeholder]').forEach((el) => el.setAttribute('placeholder', S[el.dataset.sPlaceholder]));
  root.querySelectorAll('[data-s-aria]').forEach((el) => el.setAttribute('aria-label', S[el.dataset.sAria]));
}

export function announce(message) {
  $('#status').textContent = message;
}

let toastTimer;
export function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.add('is-visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('is-visible'), 3500);
}

const ICONS = {
  wudu: '<path d="M12 3c3 4 6 7 6 10a6 6 0 0 1-12 0c0-3 3-6 6-10z"/>',
  womens_section: '<circle cx="12" cy="6" r="3"/><path d="M12 11l-5 9h10z"/>',
  parking: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M10 17V8h3a2.5 2.5 0 0 1 0 5h-3"/>',
  wheelchair: '<circle cx="10" cy="5" r="2"/><path d="M10 8v6h5l3 5M10 11h5M8 14a4 4 0 1 0 5 5"/>',
  ac: '<path d="M12 3v18M4.5 7.5l15 9M19.5 7.5l-15 9"/>',
  janaza_facility: '<path d="M15 3a9 9 0 1 0 6 12A7 7 0 0 1 15 3z"/>',
  pin: '<path d="M12 21s-6-5.6-6-10a6 6 0 0 1 12 0c0 4.4-6 10-6 10z"/><circle cx="12" cy="11" r="2"/>',
  nav: '<path d="M4 12l16-8-8 16-2-6z"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
  phone: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A15 15 0 0 1 3 6a2 2 0 0 1 2-2z"/>',
  share: '<circle cx="18" cy="5" r="2.5"/><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="19" r="2.5"/><path d="M8.2 10.8l7.6-4.4M8.2 13.2l7.6 4.4"/>',
};

export function icon(name) {
  const wrap = h('span', { class: 'icon', 'aria-hidden': 'true' });
  wrap.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
  return wrap;
}

function placeholder(name) {
  return h('div', { class: 'ph', 'aria-hidden': 'true' }, h('span', { class: 'ph-letter' }, initialOf(name)));
}

export function masjidMedia(masjid) {
  const box = h('div', { class: 'card-media' });
  if (!masjid.photo_url) {
    box.append(placeholder(masjid.name));
    return box;
  }
  const img = h('img', { src: masjid.photo_url, alt: '', loading: 'lazy', decoding: 'async' });
  const credit = photoCredit(masjid.photo_credit);
  img.addEventListener(
    'error',
    () => {
      img.replaceWith(placeholder(masjid.name));
      credit?.remove(); // no photo, so no credit
    },
    { once: true },
  );
  box.append(img);
  if (credit) box.append(credit);
  return box;
}

/** Google requires the photo's author to be credited wherever the photo is shown. */
function photoCredit(credit) {
  if (!credit) return null;
  const label = S.photoCredit(credit.name);
  const safe = typeof credit.uri === 'string' && credit.uri.startsWith('https://');
  return safe
    ? h('a', { class: 'photo-credit', href: credit.uri, target: '_blank', rel: 'noopener noreferrer' }, label)
    : h('span', { class: 'photo-credit' }, label);
}

export function facilityList(facilities) {
  const known = Object.keys(S.facilities).filter((key) => facilities?.[key]);
  if (!known.length) return null;
  return h(
    'ul',
    { class: 'facilities', 'aria-label': S.facilitiesLabel },
    known.map((key) => h('li', { title: S.facilities[key] }, icon(key), h('span', {}, S.facilities[key]))),
  );
}

export function renderCard(masjid, selected) {
  const where = [masjid.address, masjid.city].filter(Boolean).join(', ');
  const next = masjid.next_jamaat
    ? h('p', { class: 'next has-time' }, S.nextJamaat(S.prayers[masjid.next_jamaat.prayer], fmt12(masjid.next_jamaat.time)))
    : h('p', { class: 'next' }, masjid.has_timings ? '' : S.timingsNotAdded);
  return h(
    'article',
    { class: `card${selected ? ' is-selected' : ''}`, dataset: { id: masjid.id }, 'aria-current': selected ? 'true' : false },
    masjidMedia(masjid),
    h(
      'div',
      { class: 'card-body' },
      h('div', { class: 'card-head' }, h('h3', { class: 'card-title' }, h('button', { class: 'title-btn', type: 'button', dataset: { act: 'details' } }, masjid.name)), h('span', { class: 'dist' }, formatDistance(masjid.distance_m))),
      where && h('p', { class: 'addr' }, where),
      facilityList(masjid.facilities),
      next,
      h(
        'div',
        { class: 'card-actions' },
        h('button', { class: 'btn btn-primary btn-sm', type: 'button', dataset: { act: 'details' } }, S.viewTimings),
        h('button', { class: 'btn btn-secondary btn-sm', type: 'button', dataset: { act: 'directions' } }, icon('nav'), S.getDirections),
        h('button', { class: 'btn btn-ghost btn-sm show-map-btn', type: 'button', dataset: { act: 'show-map' } }, icon('pin'), S.showOnMap),
      ),
    ),
  );
}

export function renderSkeletons(count = 4) {
  return Array.from({ length: count }, () =>
    h('div', { class: 'card skeleton', 'aria-hidden': 'true' }, h('div', { class: 'card-media' }), h('div', { class: 'card-body' }, h('div', { class: 'sk-line w60' }), h('div', { class: 'sk-line w90' }), h('div', { class: 'sk-line w40' }))),
  );
}

export function renderMessage({ title, text, actionLabel, actionRadius }) {
  return h(
    'div',
    { class: 'message' },
    h('div', { class: 'message-art', 'aria-hidden': 'true' }),
    h('h3', {}, title),
    h('p', {}, text),
    actionLabel && h('button', { class: 'btn btn-secondary', type: 'button', dataset: { act: 'message-action', radius: actionRadius ?? '' } }, actionLabel),
  );
}

/** Fills and opens the directions chooser for one masjid. */
export function openDirections(masjid, origin) {
  const dialog = $('#dlg-directions');
  const links = directionLinks(masjid, origin);
  const from = origin ? (origin.source === 'gps' ? S.directionsFromHere : S.directionsFromPlace(origin.label)) : '';
  $('#directions-dest', dialog).textContent = masjid.name;
  $('#directions-from', dialog).textContent = from;
  const list = $('#directions-links', dialog);
  list.replaceChildren(
    ...[
      [S.directionsGoogle, links.google],
      [S.directionsApple, links.apple],
      [S.directionsOsm, links.osm],
    ].map(([label, href]) =>
      h('li', {}, h('a', { class: 'btn btn-secondary btn-block', href, target: '_blank', rel: 'noopener' }, label, h('span', { class: 'sr-only' }, ` ${S.opensInNewTab}`))),
    ),
  );
  dialog.showModal();
}
