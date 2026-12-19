// Create/edit form for a masjid's basic details, including a map to set its exact location.
import { A, S } from '../../../js/strings.js';
import { h, toast } from '../../../js/ui.js';
import { clearErrors, field, focusFirstError, setError, withBusy } from './form.js';

const PHONE = /^[0-9+()\-\s.]{5,40}$/;
const TELANGANA = [17.9, 79.6]; // only the starting view of the picker map
const FACILITY_KEYS = Object.keys(S.facilities);
const pin = () => L.divIcon({ className: 'pin pin-masjid', html: '<span></span>', iconSize: [30, 40], iconAnchor: [15, 36] });

export function masjidForm({ masjid = null, submitLabel, onSubmit }) {
  const name = h('input', { class: 'input', maxlength: '255', required: true, value: masjid?.name ?? '' });
  const address = h('input', { class: 'input', maxlength: '500', value: masjid?.address ?? '' });
  const city = h('input', { class: 'input', maxlength: '120', value: masjid?.city ?? '' });
  const phone = h('input', { class: 'input', type: 'tel', maxlength: '40', value: masjid?.phone ?? '', autocomplete: 'off' });
  const boxes = Object.fromEntries(FACILITY_KEYS.map((key) => [key, h('input', { type: 'checkbox', id: `fac-${key}`, checked: Boolean(masjid?.facilities?.[key]) })]));

  // ----- location picker -----
  const lat = h('input', { class: 'input', type: 'number', step: 'any', inputmode: 'decimal', value: masjid?.lat ?? '' });
  const lng = h('input', { class: 'input', type: 'number', step: 'any', inputmode: 'decimal', value: masjid?.lng ?? '' });
  const mapEl = h('div', { class: 'picker-map', role: 'application', 'aria-label': A.pickerMapLabel });
  const placeInput = h('input', { class: 'input', type: 'search', maxlength: '200', placeholder: A.pickerSearchPlaceholder, 'aria-label': A.pickerSearch });
  const placeResults = h('ul', { class: 'geo-results' });
  const placeStatus = h('p', { class: 'hint', role: 'status' });
  let map;
  let marker;

  function setPoint(latlng, { zoom } = {}) {
    lat.value = latlng.lat.toFixed(6);
    lng.value = latlng.lng.toFixed(6);
    if (marker) marker.setLatLng(latlng);
    else {
      marker = L.marker(latlng, { icon: pin(), draggable: true, alt: A.pickerMarker }).addTo(map);
      marker.on('dragend', () => setPoint(marker.getLatLng()));
    }
    if (zoom) map.setView(latlng, zoom);
  }

  function syncFromInputs() {
    const [a, b] = [parseFloat(lat.value), parseFloat(lng.value)];
    if (Number.isFinite(a) && Number.isFinite(b) && Math.abs(a) <= 90 && Math.abs(b) <= 180) setPoint(L.latLng(a, b), { zoom: map.getZoom() });
  }
  lat.addEventListener('change', () => map && syncFromInputs());
  lng.addEventListener('change', () => map && syncFromInputs());

  const locate = h('button', { class: 'btn btn-secondary', type: 'button' }, A.useMyLocation);
  locate.addEventListener('click', () => {
    if (!('geolocation' in navigator)) return toast(S.geoUnsupported);
    locate.disabled = true;
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => { locate.disabled = false; setPoint(L.latLng(coords.latitude, coords.longitude), { zoom: 18 }); },
      () => { locate.disabled = false; toast(S.geoUnavailable); },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  });

  async function searchPlace() {
    const q = placeInput.value.trim();
    placeResults.replaceChildren();
    if (q.length < 3) { placeStatus.textContent = S.manualHint; return; }
    placeStatus.textContent = S.manualSearching;
    try {
      const res = await fetch(`/api/geocode?${new URLSearchParams({ q })}`);
      if (!res.ok) throw new Error(String(res.status));
      const places = await res.json();
      placeStatus.textContent = places.length ? A.pickerChoose : S.manualNoResults;
      placeResults.replaceChildren(
        ...places.map((p) => {
          const button = h('button', { type: 'button', class: 'place' }, h('strong', {}, p.name.split(',')[0]), h('span', {}, p.name.split(',').slice(1).join(',').trim()));
          button.addEventListener('click', () => { map.setView([p.lat, p.lng], 17); placeResults.replaceChildren(); placeStatus.textContent = A.pickerTapExact; });
          return h('li', {}, button);
        }),
      );
    } catch {
      placeStatus.textContent = S.manualUnavailable;
    }
  }
  placeInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); searchPlace(); } });

  // ----- submit -----
  const formError = h('p', { class: 'form-error', role: 'alert' });
  const submit = h('button', { class: 'btn btn-primary btn-lg', type: 'submit' }, submitLabel);
  const element = h(
    'form',
    { class: 'stack', novalidate: true },
    field(A.masjidName, name),
    field(A.address, address),
    h('div', { class: 'two-col' }, field(A.city, city), field(A.phone, phone, { hint: A.phoneHint })),
    h('fieldset', { class: 'facility-set' }, h('legend', {}, A.facilities), ...FACILITY_KEYS.map((key) => h('label', { class: 'check', for: `fac-${key}` }, boxes[key], S.facilities[key]))),
    h(
      'fieldset',
      { class: 'location-set' },
      h('legend', {}, A.location),
      h('p', { class: 'hint' }, A.locationHelp),
      h('div', { class: 'picker-search' }, placeInput, h('button', { class: 'btn btn-secondary', type: 'button', onclick: searchPlace }, A.pickerSearch)),
      placeStatus,
      placeResults,
      mapEl,
      h('div', { class: 'two-col' }, field(A.latitude, lat), field(A.longitude, lng)),
      locate,
    ),
    formError,
    submit,
  );

  element.addEventListener('submit', async (event) => {
    event.preventDefault();
    clearErrors(element);
    const [a, b] = [parseFloat(lat.value), parseFloat(lng.value)];
    if (name.value.trim().length < 2) setError(name, A.nameTooShort);
    if (phone.value.trim() && !PHONE.test(phone.value.trim())) setError(phone, A.phoneInvalid);
    if (!Number.isFinite(a) || Math.abs(a) > 90) setError(lat, A.latitudeInvalid);
    if (!Number.isFinite(b) || Math.abs(b) > 180) setError(lng, A.longitudeInvalid);
    if (element.querySelector('[aria-invalid="true"]')) return focusFirstError(element);
    const payload = {
      name: name.value.trim(), address: address.value.trim() || null, city: city.value.trim() || null, phone: phone.value.trim() || null,
      facilities: Object.fromEntries(FACILITY_KEYS.map((key) => [key, boxes[key].checked])), lat: a, lng: b,
    };
    await withBusy(submit, () => onSubmit(payload), { onError: (e) => (formError.textContent = e.message) });
  });

  return {
    element,
    /** Call once the form is in the document (the map needs a visible container to size itself). */
    mount() {
      map = L.map(mapEl).setView(masjid ? [masjid.lat, masjid.lng] : TELANGANA, masjid ? 17 : 7);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: S.mapAttribution }).addTo(map);
      map.on('click', (e) => setPoint(e.latlng));
      if (masjid) setPoint(L.latLng(masjid.lat, masjid.lng));
      requestAnimationFrame(() => map.invalidateSize());
    },
    destroy() { map?.remove(); map = null; },
  };
}
