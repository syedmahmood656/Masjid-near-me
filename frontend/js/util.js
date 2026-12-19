// Pure helpers (no DOM), unit-tested with `node --test`.

/** "16:30" or "16:30:00" -> "4:30 PM" */
export function fmt12(time24) {
  const m = /^(\d{1,2}):(\d{2})/.exec(time24 ?? '');
  if (!m) return '';
  const h = Number(m[1]);
  const suffix = h >= 12 ? 'PM' : 'AM';
  return `${h % 12 || 12}:${m[2]} ${suffix}`;
}

export function formatDistance(meters) {
  if (meters < 1000) return `${Math.max(10, Math.round(meters / 10) * 10)} m`;
  return `${(meters / 1000).toFixed(1)} km`;
}

const GENERIC_WORDS = new Set([
  'masjid', 'mosque', 'jama', 'jame', 'jamia', 'jamea', 'e', 'i', 'ul', 'al', 'the', 'of', 'a', 'o', 'ki',
]);

/** First letter of the most distinctive word in a masjid name, for generated placeholders. */
export function initialOf(name) {
  const words = (name ?? '').split(/[\s\-_,.()]+/).filter(Boolean);
  const word = words.find((w) => !GENERIC_WORDS.has(w.toLowerCase())) ?? words[0] ?? '?';
  return Array.from(word)[0].toUpperCase();
}

const coord = (p) => `${p.lat.toFixed(6)},${p.lng.toFixed(6)}`;

/** Navigation links; the origin is included only when we know one. */
export function directionLinks(dest, origin = null) {
  const d = coord(dest);
  const o = origin ? coord(origin) : null;
  const google = new URL('https://www.google.com/maps/dir/');
  google.searchParams.set('api', '1');
  if (o) google.searchParams.set('origin', o);
  google.searchParams.set('destination', d);
  const apple = new URL('https://maps.apple.com/');
  if (o) apple.searchParams.set('saddr', o);
  apple.searchParams.set('daddr', d);
  const osm = new URL('https://www.openstreetmap.org/directions');
  osm.searchParams.set('engine', 'fossgis_osrm_car');
  osm.searchParams.set('route', `${o ?? ''};${d}`);
  return { google: google.href, apple: apple.href, osm: osm.href };
}

export function debounce(fn, ms) {
  let timer;
  const wrapped = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
  wrapped.cancel = () => clearTimeout(timer);
  return wrapped;
}

/** Short label from a Nominatim display name: "Charminar, Hyderabad, ..." -> "Charminar" */
export function shortPlaceName(displayName) {
  return displayName.split(',')[0].trim() || displayName;
}

export function roundCoord(value) {
  return Math.round(value * 1e4) / 1e4; // ~11 m: plenty for "nearby", and less precise than needed
}

// ---------- timings & detail view ----------

/** "16:30" or "16:30:00" -> minutes since midnight, or null */
export function toMinutes(time24) {
  const m = /^(\d{1,2}):(\d{2})/.exec(time24 ?? '');
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

/** Minutes since midnight right now in an IANA timezone (the masjid's, not the browser's). */
export function minutesNowInZone(timeZone, date = new Date()) {
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(date);
  const get = (type) => Number(parts.find((p) => p.type === type).value);
  return get('hour') * 60 + get('minute');
}

/**
 * Which of today's five prayers is next? Uses the jamaat time, falling back to the azaan time.
 * After the last prayer of the day it returns the earliest one, flagged as tomorrow.
 * Returns null when no times have been entered.
 */
export function nextPrayer(daily, nowMinutes) {
  const entries = daily
    .map((d) => ({ prayer: d.prayer, at: toMinutes(d.jamaat_time) ?? toMinutes(d.azaan_time) }))
    .filter((e) => e.at !== null);
  if (!entries.length) return null;
  const upcoming = entries.filter((e) => e.at > nowMinutes).sort((a, b) => a.at - b.at);
  if (upcoming.length) return { prayer: upcoming[0].prayer, tomorrow: false };
  return { prayer: entries.sort((a, b) => a.at - b.at)[0].prayer, tomorrow: true };
}

/** ISO timestamp -> "12 Dec 2026" in the given timezone */
export function formatUpdated(iso, timeZone) {
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone }).format(new Date(iso));
}

/** Phone number -> tel: link (digits and a leading +), or null if it doesn't look like a number */
export function telHref(phone) {
  const cleaned = (phone ?? '').trim().replace(/(?!^\+)[^\d]/g, '');
  return cleaned.replace(/\D/g, '').length >= 5 ? `tel:${cleaned}` : null;
}

/** Shareable deep link to one masjid, built from the current page URL */
export function masjidUrl(baseHref, id) {
  const url = new URL(baseHref);
  url.search = '';
  url.hash = `/masjid/${id}`;
  return url.href;
}

/** "#/masjid/12" -> 12, anything else -> null */
export function parseRoute(hash) {
  const m = /^#\/masjid\/(\d+)$/.exec(hash ?? '');
  return m ? Number(m[1]) : null;
}

// ---------- Qibla / compass math (pure) ----------

export const KAABA = { lat: 21.4225, lng: 39.8262 };
export const ALIGN_TOLERANCE_DEG = 5;

const toRad = (d) => (d * Math.PI) / 180;
const toDeg = (r) => (r * 180) / Math.PI;

export function normalizeAngle(a) {
  const r = a % 360;
  return r < 0 ? r + 360 : r; // avoids adding 360 to positive angles (float noise)
}

/** Signed shortest rotation from `from` to `to`, in (-180, 180]; positive = clockwise. */
export function angleDiff(from, to) {
  const d = normalizeAngle(to - from);
  return d > 180 ? d - 360 : d;
}

/** Low-pass filter for compass headings that behaves across the 359 -> 0 wrap. */
export function smoothAngle(previous, next, k) {
  return previous == null ? next : normalizeAngle(previous + angleDiff(previous, next) * k);
}

/** Initial great-circle bearing from one point to another, degrees clockwise from true north. */
export function bearingTo(from, to) {
  const p1 = toRad(from.lat);
  const p2 = toRad(to.lat);
  const dl = toRad(to.lng - from.lng);
  const y = Math.sin(dl) * Math.cos(p2);
  const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
  return normalizeAngle(toDeg(Math.atan2(y, x)));
}

export function distanceKm(a, b) {
  const p1 = toRad(a.lat);
  const p2 = toRad(b.lat);
  const h = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(toRad(b.lng - a.lng) / 2) ** 2;
  return 2 * 6371.0088 * Math.asin(Math.sqrt(h));
}

/** Index 0..15 into a 16-point compass rose (N, NNE, NE, ...) */
export const windIndex = (deg) => Math.round(normalizeAngle(deg) / 22.5) % 16;

/** Points along the great circle between two places, as [lat, lng] with continuous longitudes. */
export function greatCirclePoints(a, b, steps = 64) {
  const vec = (p) => [Math.cos(toRad(p.lat)) * Math.cos(toRad(p.lng)), Math.cos(toRad(p.lat)) * Math.sin(toRad(p.lng)), Math.sin(toRad(p.lat))];
  const va = vec(a);
  const vb = vec(b);
  const omega = Math.acos(Math.min(1, Math.max(-1, va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2])));
  if (omega < 1e-9) return [[a.lat, a.lng], [b.lat, b.lng]];
  const points = [];
  let previousLng = a.lng;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const ka = Math.sin((1 - t) * omega) / Math.sin(omega);
    const kb = Math.sin(t * omega) / Math.sin(omega);
    const v = va.map((c, j) => ka * c + kb * vb[j]);
    let lng = toDeg(Math.atan2(v[1], v[0]));
    while (lng - previousLng > 180) lng -= 360; // keep the line continuous across the antimeridian
    while (lng - previousLng < -180) lng += 360;
    previousLng = lng;
    points.push([toDeg(Math.asin(v[2])), lng]);
  }
  return points;
}

/**
 * Compass heading (degrees clockwise from north) from DeviceOrientation alpha/beta/gamma.
 * Works held flat (uses the top edge of the phone) and held upright (uses the back camera
 * direction, the way people actually hold a phone to find Qibla).
 */
export function compassHeading(alpha, beta, gamma) {
  const cz = Math.cos(toRad(alpha));
  const sz = Math.sin(toRad(alpha));
  const cx = Math.cos(toRad(beta));
  const sx = Math.sin(toRad(beta));
  const cy = Math.cos(toRad(gamma));
  const sy = Math.sin(toRad(gamma));
  const top = [-sz * cx, cz * cx]; // [east, north] of the phone's top edge
  const back = [-(cz * sy + sz * sx * cy), -(sz * sy - cz * sx * cy)]; // of the rear camera direction
  const [east, north] = Math.hypot(...top) >= Math.hypot(...back) ? top : back;
  return normalizeAngle(toDeg(Math.atan2(east, north)));
}

/**
 * Heading from a deviceorientation / deviceorientationabsolute event, or null if the event does not
 * carry a real compass reading (relative-only sensors, desktop browsers firing null events).
 * `screenAngle` corrects for landscape.
 */
export function headingFromEvent(event, screenAngle = 0) {
  if (typeof event.webkitCompassHeading === 'number' && Number.isFinite(event.webkitCompassHeading)) {
    return normalizeAngle(event.webkitCompassHeading + screenAngle); // iOS
  }
  if (event.alpha == null || event.beta == null || event.gamma == null) return null;
  if (event.type !== 'deviceorientationabsolute' && event.absolute !== true) return null; // not magnetic-north referenced
  return normalizeAngle(compassHeading(event.alpha, event.beta, event.gamma) + screenAngle);
}
