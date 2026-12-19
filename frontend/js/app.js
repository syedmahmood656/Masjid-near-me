import { api } from './api.js';
import { initDetail, openDetail } from './detail.js';
import * as map from './map.js';
import { initQibla } from './qibla.js';
import { clearSavedPlace, loadSavedPlace, savePlace, set, state, subscribe } from './state.js';
import { S } from './strings.js';
import { $, announce, applyStrings, h, openDirections, renderCard, renderMessage, renderSkeletons, toast } from './ui.js';
import { debounce, shortPlaceName } from './util.js';

const RADII = [1, 3, 5, 10];
let searchController;
let geocodeController;
let pendingPin = null;

// ---------- search ----------
async function runSearch() {
  if (!state.location) return;
  searchController?.abort();
  searchController = new AbortController();
  set({ status: 'loading', error: null, selectedId: null });
  announce(S.loadingResults);
  try {
    const data = await api.nearby(state.location, state.radius, searchController.signal);
    set({ results: data.masjids, status: 'ready' });
    announce(S.resultsLoaded(data.count));
  } catch (error) {
    if (error.name === 'AbortError') return;
    set({ status: 'error', error, results: [] });
    announce(S.errorTitle);
  }
}

const prefersReducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** On phones the hero pushes results below the fold, so bring a new search's results into view. */
function scrollTo(selector) {
  requestAnimationFrame(() => $(selector).scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' }));
}

function setLocation(location) {
  if (location.source !== 'gps') savePlace(location);
  endPinMode();
  set({ location });
  renderSavedPlace();
  runSearch();
  scrollTo('#discover');
}

// ---------- geolocation (only ever on a user click) ----------
function locate() {
  clearHeroMessage();
  if (!('geolocation' in navigator)) return geoFailed(S.geoUnsupported);
  const button = $('#btn-locate');
  button.disabled = true;
  button.textContent = S.locating;
  announce(S.locating);
  navigator.geolocation.getCurrentPosition(
    ({ coords }) => {
      resetLocateButton();
      setLocation({ lat: coords.latitude, lng: coords.longitude, label: S.currentLocation, source: 'gps' });
    },
    (error) => {
      resetLocateButton();
      geoFailed(error.code === 1 ? S.geoDenied : error.code === 3 ? S.geoTimeout : S.geoUnavailable);
    },
    { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 },
  );
}

function resetLocateButton() {
  const button = $('#btn-locate');
  button.disabled = false;
  button.textContent = S.useLocation;
}

function geoFailed(message) {
  const el = $('#hero-message');
  el.textContent = message;
  el.hidden = false;
  openManual();
}

const clearHeroMessage = () => ($('#hero-message').hidden = true);

// ---------- saved place chip ----------
function renderSavedPlace() {
  const place = loadSavedPlace();
  const box = $('#saved-place');
  box.hidden = !place;
  if (!place) return;
  $('#saved-place-label').textContent = S.savedPlace(place.label);
  box.dataset.lat = place.lat;
  box.dataset.lng = place.lng;
  box.dataset.label = place.label;
  box.dataset.source = place.source === 'pin' ? 'pin' : 'manual';
}

// ---------- manual location dialog ----------
function openManual() {
  const dialog = $('#dlg-manual');
  if (!dialog.open) dialog.showModal();
  $('#geo-input').focus();
}

function setGeoStatus(text) {
  $('#geo-status').textContent = text;
}

async function searchPlaces() {
  const q = $('#geo-input').value.trim();
  geocodeController?.abort();
  const list = $('#geo-results');
  if (q.length < 3) {
    list.replaceChildren();
    setGeoStatus(S.manualHint);
    return;
  }
  geocodeController = new AbortController();
  setGeoStatus(S.manualSearching);
  try {
    const places = await api.geocode(q, geocodeController.signal);
    list.replaceChildren(
      ...places.map((place) =>
        h('li', {}, h('button', { type: 'button', class: 'place', dataset: { lat: place.lat, lng: place.lng, name: place.name } }, h('strong', {}, shortPlaceName(place.name)), h('span', {}, place.name.split(',').slice(1).join(',').trim()))),
      ),
    );
    setGeoStatus(places.length ? '' : S.manualNoResults);
  } catch (error) {
    if (error.name === 'AbortError') return;
    list.replaceChildren();
    setGeoStatus(error.kind === 'rate' ? S.manualRateLimited : S.manualUnavailable);
  }
}

// ---------- pin dropping ----------
function startPinMode() {
  $('#dlg-manual').close();
  pendingPin = null;
  $('#pin-confirm').disabled = true;
  $('#pin-text').textContent = S.pinInstruction;
  set({ pinMode: true, view: 'map' });
  ensureMap();
  scrollTo('#discover');
  map.enablePin((latlng) => {
    pendingPin = latlng;
    $('#pin-confirm').disabled = false;
    $('#pin-text').textContent = S.pinPlaced;
  });
}

function endPinMode() {
  if (!state.pinMode) return;
  map.disablePin();
  pendingPin = null;
  set({ pinMode: false });
}

// ---------- rendering ----------
function ensureMap() {
  if (!map.isReady()) map.initMap($('#map'), { onSelect: (id) => select(id, { scroll: true }) });
  requestAnimationFrame(() => map.invalidate());
}

function select(id, { scroll = false } = {}) {
  set({ selectedId: id });
  if (scroll) $(`.card[data-id="${id}"]`)?.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
}

function renderResults() {
  const box = $('#results');
  $('#results-wrap').setAttribute('aria-busy', String(state.status === 'loading'));
  if (state.status === 'loading') return box.replaceChildren(...renderSkeletons());
  if (state.status === 'error') {
    box.replaceChildren(renderMessage({ title: S.errorTitle, text: state.error?.kind === 'network' ? S.errorNetwork : S.errorServer, actionLabel: S.tryAgain }));
    return;
  }
  if (state.status !== 'ready') return box.replaceChildren();
  if (!state.results.length) {
    const wider = RADII.find((r) => r > state.radius);
    box.replaceChildren(renderMessage({ title: S.emptyTitle, text: S.emptyText(state.radius), actionLabel: wider ? S.tryWider(wider) : null, actionRadius: wider }));
    return;
  }
  box.replaceChildren(...state.results.map((m) => renderCard(m, m.id === state.selectedId)));
}

function renderSummary() {
  const el = $('#summary');
  if (state.status !== 'ready' || !state.location) return (el.textContent = '');
  el.textContent = S.summary(state.results.length, state.radius, state.location.label);
}

function renderSelection() {
  document.querySelectorAll('.card.is-selected').forEach((c) => {
    c.classList.remove('is-selected');
    c.removeAttribute('aria-current');
  });
  const masjid = state.results.find((m) => m.id === state.selectedId);
  if (map.isReady()) map.highlight(state.selectedId);
  const peek = $('#map-peek');
  if (!masjid) return (peek.hidden = true);
  const card = $(`.card[data-id="${masjid.id}"]`);
  card?.classList.add('is-selected');
  card?.setAttribute('aria-current', 'true');
  peek.replaceChildren(renderCard(masjid, false));
  peek.hidden = false;
}

subscribe((changed) => {
  const has = (...keys) => keys.some((k) => changed.includes(k));

  if (has('location', 'pinMode')) {
    $('#discover').hidden = !(state.location || state.pinMode);
    if (!$('#discover').hidden) ensureMap();
    if (has('location') && state.location) map.showSearchArea(state.location, state.radius * 1000);
  }
  if (has('pinMode')) $('#pin-bar').hidden = !state.pinMode;
  if (has('view')) {
    $('#app').dataset.view = state.view;
    document.querySelectorAll('[data-view-btn]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.viewBtn === state.view)));
    requestAnimationFrame(() => map.isReady() && map.invalidate());
  }
  if (has('radius')) {
    document.querySelectorAll('[data-radius-chip]').forEach((c) => c.setAttribute('aria-checked', String(Number(c.dataset.radiusChip) === state.radius)));
    if (map.isReady() && state.location) map.showSearchArea(state.location, state.radius * 1000);
  }
  if (has('results', 'status', 'selectedId')) {
    if (has('results', 'status')) {
      renderResults();
      renderSummary();
      if (map.isReady()) map.showMasjids(state.results);
    }
    renderSelection();
  }
});

// ---------- wiring ----------
function renderRadiusChips() {
  $('#radius-chips').replaceChildren(
    ...RADII.map((km) =>
      h('button', { type: 'button', role: 'radio', class: 'chip', 'aria-checked': String(km === state.radius), dataset: { radiusChip: km } }, S.radiusOption(km)),
    ),
  );
}

function wire() {
  $('#btn-locate').addEventListener('click', locate);
  $('#btn-manual').addEventListener('click', openManual);

  $('#radius-chips').addEventListener('click', (event) => {
    const chip = event.target.closest('[data-radius-chip]');
    if (!chip) return;
    set({ radius: Number(chip.dataset.radiusChip) });
    runSearch();
  });

  document.querySelectorAll('[data-view-btn]').forEach((btn) =>
    btn.addEventListener('click', () => {
      set({ view: btn.dataset.viewBtn });
      requestAnimationFrame(() => map.invalidate());
    }),
  );

  const resultsHandler = (event) => {
    const card = event.target.closest('.card');
    const action = event.target.closest('[data-act]')?.dataset.act;
    if (action === 'message-action') {
      const radius = Number(event.target.closest('[data-act]').dataset.radius);
      if (radius) set({ radius });
      return runSearch();
    }
    if (!card?.dataset.id) return;
    const masjid = state.results.find((m) => m.id === Number(card.dataset.id));
    if (!masjid) return;
    if (action === 'details') return openDetail(masjid.id);
    if (action === 'directions') return openDirections(masjid, state.location);
    select(masjid.id);
    if (action === 'show-map') {
      set({ view: 'map' });
      requestAnimationFrame(() => {
        map.invalidate();
        map.highlight(masjid.id);
      });
    }
  };
  $('#results').addEventListener('click', resultsHandler);
  $('#map-peek').addEventListener('click', resultsHandler);

  // manual location dialog
  const dialog = $('#dlg-manual');
  const debounced = debounce(searchPlaces, 500);
  $('#geo-input').addEventListener('input', debounced);
  $('#geo-form').addEventListener('submit', (event) => {
    event.preventDefault();
    debounced.cancel();
    searchPlaces();
  });
  $('#geo-results').addEventListener('click', (event) => {
    const button = event.target.closest('.place');
    if (!button) return;
    dialog.close();
    setLocation({ lat: Number(button.dataset.lat), lng: Number(button.dataset.lng), label: shortPlaceName(button.dataset.name), source: 'manual' });
  });
  $('#btn-drop-pin').addEventListener('click', startPinMode);
  dialog.addEventListener('close', () => {
    geocodeController?.abort();
    debounced.cancel();
  });

  $('#pin-confirm').addEventListener('click', () => {
    if (pendingPin) setLocation({ lat: pendingPin.lat, lng: pendingPin.lng, label: S.droppedPin, source: 'pin' });
  });
  $('#pin-cancel').addEventListener('click', () => {
    endPinMode();
    if (!state.location) $('#discover').hidden = true;
  });

  // saved place chip
  $('#saved-place-use').addEventListener('click', () => {
    const { lat, lng, label, source } = $('#saved-place').dataset;
    setLocation({ lat: Number(lat), lng: Number(lng), label, source });
  });
  $('#saved-place-clear').addEventListener('click', () => {
    clearSavedPlace();
    renderSavedPlace();
    toast(S.savedPlaceCleared);
  });

  // dialogs: close on backdrop click
  document.querySelectorAll('dialog').forEach((d) =>
    d.addEventListener('click', (event) => {
      if (event.target === d) d.close();
    }),
  );

  // brand logo is optional
  const logo = $('#brand-logo');
  const hideLogo = () => (logo.hidden = true);
  logo.addEventListener('error', hideLogo);
  if (logo.complete && logo.naturalWidth === 0) hideLogo();
}

applyStrings();
renderRadiusChips();
renderSavedPlace();
wire();
initQibla({ origin: () => state.location, choosePlace: openManual });
initDetail({ origin: () => state.location });
