import { roundCoord } from './util.js';

export class ApiError extends Error {
  constructor(kind, status = 0) {
    super(kind);
    this.kind = kind; // 'network' | 'rate' | 'notfound' | 'server'
    this.status = status;
  }
}

async function getJSON(path, params, signal) {
  let response;
  try {
    const query = params ? `?${new URLSearchParams(params)}` : '';
    response = await fetch(`/api${path}${query}`, {
      signal,
      headers: { Accept: 'application/json' },
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('network');
  }
  if (!response.ok) throw new ApiError(response.status === 429 ? 'rate' : response.status === 404 ? 'notfound' : 'server', response.status);
  return response.json();
}

export const api = {
  nearby: ({ lat, lng }, radiusKm, signal) =>
    getJSON('/masjids/nearby', { lat: roundCoord(lat), lng: roundCoord(lng), radius_km: radiusKm }, signal),
  geocode: (q, signal) => getJSON('/geocode', { q }, signal),
  masjid: (id, signal) => getJSON(`/masjids/${id}`, null, signal),
  timings: (id, signal) => getJSON(`/masjids/${id}/timings`, null, signal),
};
