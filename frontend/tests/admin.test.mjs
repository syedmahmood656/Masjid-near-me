import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  buildDaily, buildEid, buildJumuah, detailMessage, facilitiesPayload, parseCoords, photoProblem, textOrNull, timeOrNull, validEmail, yearInZone,
} from '../js/admin/forms.js';

test('timeOrNull normalises and empties', () => {
  assert.equal(timeOrNull(''), null);
  assert.equal(timeOrNull(undefined), null);
  assert.equal(timeOrNull('05:20'), '05:20');
  assert.equal(timeOrNull('16:30:15'), '16:30');
  assert.equal(timeOrNull('5:20'), null);
});

test('textOrNull trims', () => {
  assert.equal(textOrNull('  Urdu '), 'Urdu');
  assert.equal(textOrNull('   '), null);
});

test('buildDaily keeps empty prayers (so they are cleared) and flags jamaat before azaan', () => {
  const ok = buildDaily([{ prayer: 'fajr', azaan: '05:00', jamaat: '05:20' }, { prayer: 'asr', azaan: '', jamaat: '' }]);
  assert.deepEqual(ok.errors, {});
  assert.deepEqual(ok.payload.timings[1], { prayer: 'asr', azaan_time: null, jamaat_time: null });
  const bad = buildDaily([{ prayer: 'isha', azaan: '20:00', jamaat: '19:50' }]);
  assert.deepEqual(bad.errors, { isha: 'jamaatBeforeAzaan' });
});

test('buildDaily allows jamaat only, or azaan only', () => {
  const r = buildDaily([{ prayer: 'fajr', azaan: '', jamaat: '05:20' }, { prayer: 'dhuhr', azaan: '12:30', jamaat: '' }]);
  assert.deepEqual(r.errors, {});
});

test('buildJumuah requires a time on each shift and orders khutbah before jamaat', () => {
  const r = buildJumuah([{ khutbah: '', jamaat: '', notes: 'x' }, { khutbah: '13:30', jamaat: '13:00', notes: '' }, { khutbah: '13:00', jamaat: '13:30', notes: ' Urdu ' }]);
  assert.deepEqual(r.errors, { 0: 'jumuahNeedsTime', 1: 'jamaatBeforeKhutbah' });
  assert.equal(r.payload.shifts[2].notes, 'Urdu');
  assert.deepEqual(buildJumuah([]).payload, { shifts: [] });
});

test('buildEid skips untouched rows and flags notes without a time', () => {
  const r = buildEid([
    { eid_type: 'fitr', year: 2027, takbeer: '', jamaat: '', location: '', notes: '' },
    { eid_type: 'adha', year: 2027, takbeer: '', jamaat: '07:30', location: 'Eidgah ground', notes: '' },
    { eid_type: 'fitr', year: 2028, takbeer: '', jamaat: '', location: 'Eidgah', notes: '' },
  ]);
  assert.equal(r.payload.entries.length, 1);
  assert.deepEqual(r.payload.entries[0], { eid_type: 'adha', year: 2027, takbeer_time: null, jamaat_time: '07:30', location_note: 'Eidgah ground', notes: null });
  assert.deepEqual(r.errors, { 'fitr-2028': 'eidNeedsTime' });
});

test('facilitiesPayload always sends every known key as a boolean', () => {
  assert.deepEqual(facilitiesPayload({ wudu: true }), { wudu: true, womens_section: false, parking: false, wheelchair: false, ac: false, janaza_facility: false });
});

test('yearInZone uses the masjid timezone, not the browser', () => {
  const justAfterNewYearInIndia = new Date('2026-12-31T19:00:00Z'); // 00:30 on 1 Jan 2027 in Kolkata
  assert.equal(yearInZone('Asia/Kolkata', justAfterNewYearInIndia), 2027);
  assert.equal(yearInZone('UTC', justAfterNewYearInIndia), 2026);
});

test('photoProblem checks presence, type and size', () => {
  assert.equal(photoProblem(null), 'photoPick');
  assert.equal(photoProblem({ type: 'application/pdf', size: 10 }), 'photoWrongType');
  assert.equal(photoProblem({ type: 'image/gif', size: 10 }), 'photoWrongType');
  assert.equal(photoProblem({ type: 'image/png', size: 3 * 1024 * 1024 + 1 }), 'photoTooBig');
  assert.equal(photoProblem({ type: 'image/webp', size: 3 * 1024 * 1024 }), null);
});

test('parseCoords validates ranges', () => {
  assert.deepEqual(parseCoords('18.4386', '79.1288'), { lat: 18.4386, lng: 79.1288 });
  assert.equal(parseCoords('', '79'), null);
  assert.equal(parseCoords('91', '79'), null);
  assert.equal(parseCoords('18', '181'), null);
  assert.equal(parseCoords('abc', '79'), null);
});

test('validEmail and detailMessage', () => {
  assert.equal(validEmail(' a@b.org '), true);
  assert.equal(validEmail('nope'), false);
  assert.equal(detailMessage({ detail: 'Too many' }, 'x'), 'Too many');
  assert.equal(detailMessage({ detail: [{ msg: 'Value error, fajr: jamaat cannot be earlier than azaan' }] }, 'x'), 'fajr: jamaat cannot be earlier than azaan');
  assert.equal(detailMessage(null, 'fallback'), 'fallback');
});
