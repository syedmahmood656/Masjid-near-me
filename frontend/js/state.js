// Tiny observable store. `set` tells subscribers which keys changed.
const listeners = new Set();

export const state = {
  location: null, // { lat, lng, label, source: 'gps' | 'manual' | 'pin' } - held in memory only
  radius: 3,
  view: 'list', // mobile only: 'list' | 'map'
  status: 'idle', // idle | loading | ready | error
  results: [],
  error: null,
  selectedId: null,
  pinMode: false,
};

export function set(patch) {
  const changed = Object.keys(patch).filter((key) => state[key] !== patch[key]);
  Object.assign(state, patch);
  if (changed.length) listeners.forEach((fn) => fn(changed));
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

// The only thing remembered between visits: the last manually chosen place, on this device.
const KEY = 'namaz-finder:last-place';

export function loadSavedPlace() {
  try {
    const place = JSON.parse(localStorage.getItem(KEY));
    return place && Number.isFinite(place.lat) && Number.isFinite(place.lng) && place.label ? place : null;
  } catch {
    return null;
  }
}

export function savePlace(place) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ lat: place.lat, lng: place.lng, label: place.label, source: place.source }));
  } catch {
    /* storage unavailable (private mode): remembering is optional */
  }
}

export function clearSavedPlace() {
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}
