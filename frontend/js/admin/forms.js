// Pure helpers for the admin forms (no DOM), unit-tested with `node --test`.
export const PRAYER_ORDER = ['fajr', 'dhuhr', 'asr', 'maghrib', 'isha'];
export const FACILITY_KEYS = ['wudu', 'womens_section', 'parking', 'wheelchair', 'ac', 'janaza_facility'];
export const MAX_SHIFTS = 5;
export const MAX_PHOTO_BYTES = 3 * 1024 * 1024;
const PHOTO_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

/** "" -> null, "16:30" or "16:30:00" -> "16:30" */
export function timeOrNull(value) {
  const m = /^(\d{2}):(\d{2})/.exec((value ?? '').trim());
  return m ? `${m[1]}:${m[2]}` : null;
}

export function textOrNull(value) {
  const trimmed = (value ?? '').trim();
  return trimmed || null;
}

/** True when both times are set and the second is earlier than the first (HH:MM strings compare correctly). */
export function isBefore(later, earlier) {
  return Boolean(later && earlier && later < earlier);
}

/** rows: [{ prayer, azaan, jamaat }] -> { payload, errors: { [prayer]: 'jamaatBeforeAzaan' } } */
export function buildDaily(rows) {
  const errors = {};
  const timings = rows.map((row) => {
    const azaan_time = timeOrNull(row.azaan);
    const jamaat_time = timeOrNull(row.jamaat);
    if (isBefore(jamaat_time, azaan_time)) errors[row.prayer] = 'jamaatBeforeAzaan';
    return { prayer: row.prayer, azaan_time, jamaat_time };
  });
  return { payload: { timings }, errors };
}

/** rows: [{ khutbah, jamaat, notes }] -> { payload, errors: { [index]: key } } */
export function buildJumuah(rows) {
  const errors = {};
  const shifts = rows.map((row, i) => {
    const khutbah_time = timeOrNull(row.khutbah);
    const jamaat_time = timeOrNull(row.jamaat);
    if (!khutbah_time && !jamaat_time) errors[i] = 'jumuahNeedsTime';
    else if (isBefore(jamaat_time, khutbah_time)) errors[i] = 'jamaatBeforeKhutbah';
    return { khutbah_time, jamaat_time, notes: textOrNull(row.notes) };
  });
  return { payload: { shifts }, errors };
}

/** rows: [{ eid_type, year, takbeer, jamaat, location, notes }]. Rows with nothing filled in are left out. */
export function buildEid(rows) {
  const errors = {};
  const entries = [];
  for (const row of rows) {
    const takbeer_time = timeOrNull(row.takbeer);
    const jamaat_time = timeOrNull(row.jamaat);
    const location_note = textOrNull(row.location);
    const notes = textOrNull(row.notes);
    const key = `${row.eid_type}-${row.year}`;
    if (!takbeer_time && !jamaat_time) {
      if (location_note || notes) errors[key] = 'eidNeedsTime';
      continue;
    }
    if (isBefore(jamaat_time, takbeer_time)) errors[key] = 'jamaatBeforeKhutbah';
    entries.push({ eid_type: row.eid_type, year: row.year, takbeer_time, jamaat_time, location_note, notes });
  }
  return { payload: { entries }, errors };
}

export function facilitiesPayload(checked) {
  return Object.fromEntries(FACILITY_KEYS.map((key) => [key, Boolean(checked[key])]));
}

/** Current calendar year in an IANA timezone (the masjid's, not the browser's). */
export function yearInZone(timeZone, date = new Date()) {
  return Number(new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric' }).format(date));
}

/** Validates a chosen photo before upload; returns an error key from strings.js or null. */
export function photoProblem(file) {
  if (!file) return 'photoPick';
  if (!PHOTO_TYPES.has(file.type)) return 'photoWrongType';
  if (file.size > MAX_PHOTO_BYTES) return 'photoTooBig';
  return null;
}

/** Latitude/longitude fields -> { lat, lng } or null when missing or out of range. */
export function parseCoords(latText, lngText) {
  const lat = Number((latText ?? '').trim());
  const lng = Number((lngText ?? '').trim());
  if (!(latText ?? '').trim() || !(lngText ?? '').trim()) return null;
  if (!Number.isFinite(lat) || !Number.isFinite(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
  return { lat, lng };
}

export function validEmail(value) {
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test((value ?? '').trim());
}

/** Turns a FastAPI error body into one readable sentence. */
export function detailMessage(body, fallback) {
  const detail = body?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((d) => String(d.msg ?? '').replace(/^Value error,\s*/i, ''))
      .filter(Boolean)
      .join(' ');
  }
  return fallback;
}
