// Masjid detail sheet: timings tabs, directions, call, share, and #/masjid/<id> deep links.
import { api } from './api.js';
import { S } from './strings.js';
import { $, announce, facilityList, h, icon, masjidMedia, openDirections, toast } from './ui.js';
import { openQibla } from './qibla.js';
import { fmt12, formatUpdated, masjidUrl, minutesNowInZone, nextPrayer, parseRoute, telHref } from './util.js';

const PRAYERS = ['fajr', 'dhuhr', 'asr', 'maghrib', 'isha'];
let getOrigin = () => null;
let controller;
let openedByPush = false;
let currentId = null;

// ---------- small building blocks ----------
const timeCell = (t) => (t ? h('td', {}, fmt12(t)) : h('td', { class: 'unset', 'aria-label': S.notSet }, '–'));

function notAdded(title) {
  return h('div', { class: 'empty-note' }, h('strong', {}, title), h('p', {}, S.organisersCanAdd));
}

function updatedLine(iso, tz) {
  return iso ? h('p', { class: 'updated' }, S.lastUpdated(formatUpdated(iso, tz))) : null;
}

function dl(rows) {
  const filled = rows.filter(([, value]) => value);
  return h('dl', { class: 'facts' }, filled.map(([label, value]) => [h('dt', {}, label), h('dd', {}, value)]));
}

// ---------- panels ----------
function dailyPanel(t) {
  if (!t.daily.some((d) => d.azaan_time || d.jamaat_time)) return notAdded(S.timingsNotAdded);
  const next = nextPrayer(t.daily, minutesNowInZone(t.timezone));
  const rows = t.daily.map((d) => {
    const isNext = next?.prayer === d.prayer;
    return h(
      'tr',
      { class: isNext ? 'is-next' : false, 'aria-current': isNext ? 'true' : false },
      h('th', { scope: 'row' }, S.prayers[d.prayer], isNext && h('span', { class: 'badge' }, next.tomorrow ? S.nextTomorrowBadge : S.nextBadge)),
      timeCell(d.azaan_time),
      timeCell(d.jamaat_time),
    );
  });
  return h(
    'div',
    {},
    h('table', { class: 'timings' }, h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, S.colPrayer), h('th', { scope: 'col' }, S.colAzaan), h('th', { scope: 'col' }, S.colJamaat))), h('tbody', {}, rows)),
    updatedLine(t.daily_updated_at, t.timezone),
  );
}

function jumuahPanel(t) {
  if (!t.jumuah.length) return notAdded(S.jumuahNotAdded);
  return h(
    'div',
    {},
    t.jumuah.map((s) =>
      h('section', { class: 'shift' }, h('h4', {}, S.jumuahShift(s.shift)), dl([[S.khutbah, s.khutbah_time && fmt12(s.khutbah_time)], [S.jamaat, s.jamaat_time && fmt12(s.jamaat_time)], [S.notes, s.notes]])),
    ),
    updatedLine(t.jumuah_updated_at, t.timezone),
  );
}

function eidPanel(t) {
  if (!t.eid.length) return notAdded(S.eidNotAdded);
  return h(
    'div',
    {},
    t.eid.map((e) =>
      h('section', { class: 'shift' }, h('h4', {}, S.eidTitle(e.eid_type, e.year)), dl([[S.takbeer, e.takbeer_time && fmt12(e.takbeer_time)], [S.jamaat, e.jamaat_time && fmt12(e.jamaat_time)], [S.eidLocation, e.location_note], [S.notes, e.notes]])),
    ),
    updatedLine(t.eid_updated_at, t.timezone),
  );
}

/** Accessible tabs: roving tabindex, arrow keys / Home / End. */
function tabs(items) {
  const list = h('div', { class: 'tablist', role: 'tablist', 'aria-label': S.tabsLabel });
  const panels = [];
  const buttons = [];
  const select = (index, focus = false) => {
    buttons.forEach((b, i) => {
      b.setAttribute('aria-selected', String(i === index));
      b.tabIndex = i === index ? 0 : -1;
      panels[i].hidden = i !== index;
    });
    if (focus) buttons[index].focus();
  };
  items.forEach((item, i) => {
    const button = h('button', { type: 'button', role: 'tab', id: `tab-${item.key}`, 'aria-controls': `panel-${item.key}` }, item.label);
    button.addEventListener('click', () => select(i));
    button.addEventListener('keydown', (event) => {
      const move = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: items.length - 1 }[event.key];
      if (move === undefined) return;
      event.preventDefault();
      select((move + items.length) % items.length, true);
    });
    buttons.push(button);
    panels.push(h('div', { class: 'tabpanel', role: 'tabpanel', id: `panel-${item.key}`, 'aria-labelledby': `tab-${item.key}`, tabindex: '0' }, item.content));
  });
  list.append(...buttons);
  select(0);
  return h('div', { class: 'tabs' }, list, panels);
}

// ---------- sharing ----------
async function copyLink(url) {
  try {
    await navigator.clipboard.writeText(url);
    toast(S.linkCopied);
  } catch {
    toast(S.linkCopyFailed(url));
  }
}

async function shareMasjid(masjid) {
  const url = masjidUrl(location.href, masjid.id);
  if (navigator.share) {
    try {
      await navigator.share({ title: masjid.name, text: S.shareText(masjid.name), url });
    } catch (error) {
      if (error.name !== 'AbortError') copyLink(url);
    }
    return;
  }
  copyLink(url);
}

// ---------- rendering ----------
function renderLoaded(masjid, timings) {
  const where = [masjid.address, masjid.city].filter(Boolean).join(', ');
  const tel = telHref(masjid.phone);
  const body = $('#detail-body');
  body.replaceChildren(
    masjidMedia(masjid),
    h(
      'div',
      { class: 'detail-content' },
      h('h2', { id: 'detail-title' }, masjid.name),
      where && h('p', { class: 'addr' }, where),
      masjid.phone && (tel ? h('p', { class: 'phone' }, icon('phone'), h('a', { href: tel }, masjid.phone)) : h('p', { class: 'phone' }, icon('phone'), masjid.phone)),
      facilityList(masjid.facilities),
      tabs([
        { key: 'daily', label: S.tabDaily, content: dailyPanel(timings) },
        { key: 'jumuah', label: S.tabJumuah, content: jumuahPanel(timings) },
        { key: 'eid', label: S.tabEid, content: eidPanel(timings) },
      ]),
      masjid.google_attribution && h('p', { class: 'muted source-note' }, S.googleAttribution),
    ),
  );

  const actions = $('#detail-actions');
  actions.replaceChildren(
    h('button', { class: 'btn btn-primary', type: 'button', dataset: { act: 'directions' } }, icon('nav'), S.getDirections),
    tel && h('a', { class: 'btn btn-secondary', href: tel }, icon('phone'), S.call),
    h('button', { class: 'btn btn-secondary', type: 'button', dataset: { act: 'share' } }, icon('share'), S.share),
    h('button', { class: 'btn btn-secondary', type: 'button', dataset: { act: 'qibla' } }, icon('compass'), S.qibla),
  );
  actions.hidden = false;
  actions.onclick = (event) => {
    const act = event.target.closest('[data-act]')?.dataset.act;
    if (act === 'directions') openDirections(masjid, getOrigin());
    if (act === 'share') shareMasjid(masjid);
    if (act === 'qibla') openQibla();
  };
  announce(masjid.name);
}

function renderSkeleton() {
  $('#detail-actions').hidden = true;
  $('#detail-body').replaceChildren(
    h('div', { class: 'skeleton', 'aria-hidden': 'true' }, h('div', { class: 'card-media' }), h('div', { class: 'detail-content' }, h('div', { class: 'sk-line w60' }), h('div', { class: 'sk-line w90' }), h('div', { class: 'sk-line w40' }))),
  );
  announce(S.detailLoading);
}

function renderProblem(error, id) {
  $('#detail-actions').hidden = true;
  const missing = error.kind === 'notfound';
  $('#detail-body').replaceChildren(
    h(
      'div',
      { class: 'detail-content' },
      h('div', { class: 'message' }, h('div', { class: 'message-art', 'aria-hidden': 'true' }), h('h2', { id: 'detail-title' }, missing ? S.notFoundTitle : S.detailErrorTitle), h('p', {}, missing ? S.notFoundText : error.kind === 'network' ? S.errorNetwork : S.errorServer), !missing && h('button', { class: 'btn btn-secondary', type: 'button', dataset: { act: 'retry' } }, S.tryAgain)),
    ),
  );
  $('#detail-body [data-act="retry"]')?.addEventListener('click', () => load(id));
}

async function load(id) {
  controller?.abort();
  controller = new AbortController();
  renderSkeleton();
  try {
    const [masjid, timings] = await Promise.all([api.masjid(id, controller.signal), api.timings(id, controller.signal)]);
    renderLoaded(masjid, timings);
  } catch (error) {
    if (error.name === 'AbortError') return;
    renderProblem(error, id);
  }
}

// ---------- open / close / routing ----------
export function openDetail(id, { push = true } = {}) {
  const dialog = $('#dlg-detail');
  currentId = id;
  if (push) {
    history.pushState({ masjid: id }, '', masjidUrl(location.href, id));
    openedByPush = true;
  }
  if (!dialog.open) dialog.showModal();
  $('#detail-body').scrollTop = 0;
  load(id);
}

function onRouteChange() {
  const id = parseRoute(location.hash);
  const dialog = $('#dlg-detail');
  if (id !== null) {
    if (!dialog.open || currentId !== id) openDetail(id, { push: false });
  } else if (dialog.open) {
    dialog.close();
  }
}

export function initDetail({ origin }) {
  getOrigin = origin;
  const dialog = $('#dlg-detail');
  $('#detail-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    controller?.abort();
    currentId = null;
    const pushed = openedByPush;
    openedByPush = false;
    if (parseRoute(location.hash) === null) return; // already navigated away (browser Back)
    if (pushed) history.back(); // pops the entry we pushed; popstate then sees no route
    else history.replaceState(null, '', location.pathname + location.search); // arrived via a shared link
  });
  window.addEventListener('popstate', onRouteChange);
  onRouteChange(); // a shared link opens straight to the masjid
}
