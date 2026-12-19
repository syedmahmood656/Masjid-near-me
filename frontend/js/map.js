// Leaflet wrapper. `L` is the global from vendor/leaflet/leaflet.js.
import { S } from './strings.js';

const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const DEFAULT_CENTER = [17.385, 78.4867]; // Hyderabad: only used before any location is known

// Teardrop pins: the tip is ~36px below the icon's top, so that is the anchor.
const pinIcon = (cls) =>
  L.divIcon({ className: `pin ${cls}`, html: '<span></span>', iconSize: [30, 40], iconAnchor: [15, 36] });
// The "you are here" dot is centred on its coordinates.
const meIcon = L.divIcon({ className: 'pin pin-me', html: '<span></span>', iconSize: [22, 22], iconAnchor: [11, 11] });

let map;
let masjidLayer;
let meMarker;
let radiusCircle;
let tempPin;
let masjidMarkers = new Map();
let onMapClick = null;
let pendingFit = null; // bounds set while the map was hidden (zero size)

export function initMap(element, { onSelect }) {
  if (map) return;
  map = L.map(element, { zoomControl: true, attributionControl: true }).setView(DEFAULT_CENTER, 11);
  L.tileLayer(TILES, { maxZoom: 19, attribution: S.mapAttribution }).addTo(map);
  masjidLayer = L.layerGroup().addTo(map);
  map.on('click', (event) => onMapClick?.(event.latlng));
  map.__onSelect = onSelect;
}

export const isReady = () => Boolean(map);

export function invalidate() {
  if (!map) return;
  map.invalidateSize();
  if (pendingFit && map.getContainer().clientWidth > 0) {
    map.fitBounds(pendingFit, { animate: false });
    pendingFit = null;
  }
}

export function showSearchArea(location, radiusM) {
  meMarker?.remove();
  radiusCircle?.remove();
  if (!location) return;
  // Not interactive: it often sits on top of the nearest masjid and must never swallow its taps.
  meMarker = L.marker([location.lat, location.lng], { icon: meIcon, interactive: false, keyboard: false, zIndexOffset: 1000 }).addTo(map);
  radiusCircle = L.circle([location.lat, location.lng], {
    radius: radiusM,
    color: '#2E7D5B',
    weight: 1.5,
    fillColor: '#2E7D5B',
    fillOpacity: 0.06,
    interactive: false,
  }).addTo(map);
  const bounds = radiusCircle.getBounds().pad(0.08);
  if (map.getContainer().clientWidth > 0) {
    pendingFit = null;
    map.fitBounds(bounds, { animate: false });
  } else {
    pendingFit = bounds;
  }
}

export function showMasjids(masjids) {
  masjidLayer.clearLayers();
  masjidMarkers = new Map();
  for (const m of masjids) {
    const marker = L.marker([m.lat, m.lng], { icon: pinIcon('pin-masjid'), title: m.name, alt: m.name });
    marker.on('click', () => map.__onSelect?.(m.id));
    marker.addTo(masjidLayer);
    masjidMarkers.set(m.id, marker);
  }
}

export function highlight(id) {
  for (const [markerId, marker] of masjidMarkers) {
    marker.getElement()?.classList.toggle('is-selected', markerId === id);
    marker.setZIndexOffset(markerId === id ? 900 : 0);
  }
  const marker = masjidMarkers.get(id);
  if (marker && !map.getBounds().contains(marker.getLatLng())) map.panTo(marker.getLatLng());
}

export function enablePin(callback) {
  onMapClick = (latlng) => {
    if (!tempPin) {
      tempPin = L.marker(latlng, { icon: pinIcon('pin-drop'), draggable: true, alt: S.droppedPin }).addTo(map);
      tempPin.on('dragend', () => callback(tempPin.getLatLng()));
    } else {
      tempPin.setLatLng(latlng);
    }
    callback(latlng);
  };
  map.getContainer().classList.add('is-picking');
}

export function disablePin() {
  onMapClick = null;
  tempPin?.remove();
  tempPin = null;
  map?.getContainer().classList.remove('is-picking');
}

export function resetView() {
  map.setView(DEFAULT_CENTER, 11);
}
