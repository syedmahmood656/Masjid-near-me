import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  debounce, directionLinks, fmt12, formatDistance, formatUpdated, initialOf, masjidUrl, minutesNowInZone,
  nextPrayer, parseRoute, roundCoord, shortPlaceName, telHref, toMinutes,
  KAABA, angleDiff, bearingTo, compassHeading, distanceKm, greatCirclePoints, headingFromEvent, normalizeAngle, smoothAngle, windIndex,
} from '../js/util.js';

test('fmt12 converts 24h times to 12h AM/PM', () => {
  assert.equal(fmt12('16:30'), '4:30 PM');
  assert.equal(fmt12('16:30:00'), '4:30 PM');
  assert.equal(fmt12('00:05'), '12:05 AM');
  assert.equal(fmt12('12:00'), '12:00 PM');
  assert.equal(fmt12('05:15'), '5:15 AM');
  assert.equal(fmt12(null), '');
  assert.equal(fmt12('nonsense'), '');
});

test('formatDistance uses metres below 1 km and one-decimal km above', () => {
  assert.equal(formatDistance(177), '180 m');
  assert.equal(formatDistance(4), '10 m');
  assert.equal(formatDistance(999), '1000 m');
  assert.equal(formatDistance(1000), '1.0 km');
  assert.equal(formatDistance(2349), '2.3 km');
});

test('initialOf skips generic words and handles non-Latin names', () => {
  assert.equal(initialOf('Masjid-e-Ali'), 'A');
  assert.equal(initialOf('Mecca Masjid'), 'M');
  assert.equal(initialOf('Jama Masjid'), 'J');
  assert.equal(initialOf('Masjid'), 'M');
  assert.equal(initialOf('مسجد النور'), 'م');
  assert.equal(initialOf(''), '?');
});

test('directionLinks include the origin only when known', () => {
  const dest = { lat: 17.3604, lng: 78.4736 };
  const without = directionLinks(dest);
  assert.ok(!new URL(without.google).searchParams.has('origin'));
  assert.equal(new URL(without.google).searchParams.get('destination'), '17.360400,78.473600');
  assert.ok(!new URL(without.apple).searchParams.has('saddr'));
  assert.equal(new URL(without.osm).searchParams.get('route'), ';17.360400,78.473600');

  const origin = { lat: 17.4, lng: 78.5 };
  const withOrigin = directionLinks(dest, origin);
  assert.equal(new URL(withOrigin.google).searchParams.get('origin'), '17.400000,78.500000');
  assert.equal(new URL(withOrigin.apple).searchParams.get('saddr'), '17.400000,78.500000');
  assert.equal(new URL(withOrigin.osm).searchParams.get('route'), '17.400000,78.500000;17.360400,78.473600');
});

test('shortPlaceName and roundCoord', () => {
  assert.equal(shortPlaceName('Charminar, Hyderabad, Telangana, India'), 'Charminar');
  assert.equal(roundCoord(17.385044), 17.385);
  assert.equal(roundCoord(78.486671), 78.4867);
});

test('debounce only fires once after the quiet period and can be cancelled', async () => {
  let calls = 0;
  const fn = debounce(() => calls++, 30);
  fn(); fn(); fn();
  await new Promise((r) => setTimeout(r, 70));
  assert.equal(calls, 1);
  fn(); fn.cancel();
  await new Promise((r) => setTimeout(r, 70));
  assert.equal(calls, 1);
});

const daily = (jamaats) => ['fajr', 'dhuhr', 'asr', 'maghrib', 'isha'].map((prayer, i) => ({ prayer, azaan_time: null, jamaat_time: jamaats[i] ?? null }));
const day = daily(['05:15', '13:15', '16:30', '18:25', '20:00']);

test('toMinutes', () => {
  assert.equal(toMinutes('05:15'), 315);
  assert.equal(toMinutes('13:15:00'), 795);
  assert.equal(toMinutes(null), null);
});

test('nextPrayer picks the first jamaat still ahead', () => {
  assert.deepEqual(nextPrayer(day, toMinutes('04:00')), { prayer: 'fajr', tomorrow: false });
  assert.deepEqual(nextPrayer(day, toMinutes('13:15')), { prayer: 'asr', tomorrow: false }); // at jamaat time it has started
  assert.deepEqual(nextPrayer(day, toMinutes('17:00')), { prayer: 'maghrib', tomorrow: false });
  assert.deepEqual(nextPrayer(day, toMinutes('20:30')), { prayer: 'fajr', tomorrow: true });
});

test('nextPrayer falls back to azaan time, skips empty prayers and handles no data', () => {
  const partial = [
    { prayer: 'fajr', azaan_time: '05:00', jamaat_time: null },
    { prayer: 'dhuhr', azaan_time: null, jamaat_time: null },
    { prayer: 'asr', azaan_time: '16:00', jamaat_time: '16:30' },
  ];
  assert.deepEqual(nextPrayer(partial, toMinutes('04:50')), { prayer: 'fajr', tomorrow: false }); // azaan used when no jamaat
  assert.deepEqual(nextPrayer(partial, toMinutes('05:00')), { prayer: 'asr', tomorrow: false });
  assert.deepEqual(nextPrayer(partial, toMinutes('17:00')), { prayer: 'fajr', tomorrow: true });
  assert.equal(nextPrayer(daily([]), 400), null);
});

test('minutesNowInZone uses the given timezone, not the browser one', () => {
  const instant = new Date('2026-12-13T06:30:00Z'); // 12:00 in India (UTC+5:30), 01:30 in New York
  assert.equal(minutesNowInZone('Asia/Kolkata', instant), 12 * 60);
  assert.equal(minutesNowInZone('America/New_York', instant), 90);
});

test('formatUpdated', () => {
  assert.equal(formatUpdated('2026-12-12T23:00:00Z', 'Asia/Kolkata'), '13 Dec 2026'); // already the 13th in India
});

test('telHref cleans numbers and rejects junk', () => {
  assert.equal(telHref('+91 98765 43210'), 'tel:+919876543210');
  assert.equal(telHref('040-2452 1234'), 'tel:04024521234');
  assert.equal(telHref('call me'), null);
  assert.equal(telHref(null), null);
  assert.equal(telHref('12'), null);
});

test('masjidUrl and parseRoute round-trip and ignore query strings', () => {
  const url = masjidUrl('https://namaz.example/app/?lat=17.3&lng=78.4#/masjid/3', 12);
  assert.equal(url, 'https://namaz.example/app/#/masjid/12');
  assert.equal(parseRoute(new URL(url).hash), 12);
  assert.equal(parseRoute('#/masjid/abc'), null);
  assert.equal(parseRoute(''), null);
  assert.equal(parseRoute('#/masjid/5/extra'), null);
});

// ---------- Qibla ----------
// Reference values were computed independently (Python) and match published Qibla tables (London 119, New York 58.5).
const CITIES = {
  Hyderabad: [{ lat: 17.385, lng: 78.4867 }, 282.729, 4069.5],
  Karimnagar: [{ lat: 18.4386, lng: 79.1288 }, 281.377, 4111.5],
  London: [{ lat: 51.5074, lng: -0.1278 }, 118.987, 4793.8],
  'New York': [{ lat: 40.7128, lng: -74.006 }, 58.482, 10306.3],
  Jakarta: [{ lat: -6.2088, lng: 106.8456 }, 295.152, 7920.1],
  Sydney: [{ lat: -33.8688, lng: 151.2093 }, 277.5, 13236.3],
};

test('bearingTo the Kaaba and distanceKm match reference values', () => {
  for (const [name, [place, bearing, km]] of Object.entries(CITIES)) {
    assert.ok(Math.abs(bearingTo(place, KAABA) - bearing) < 0.05, `${name} bearing ${bearingTo(place, KAABA)}`);
    assert.ok(Math.abs(distanceKm(place, KAABA) - km) < 0.5, `${name} distance`);
  }
});

test('angle helpers wrap correctly', () => {
  assert.equal(normalizeAngle(-10), 350);
  assert.equal(normalizeAngle(725), 5);
  assert.equal(angleDiff(350, 10), 20);
  assert.equal(angleDiff(10, 350), -20);
  assert.equal(angleDiff(0, 180), 180);
  assert.equal(smoothAngle(350, 10, 0.5), 0); // crosses north the short way
  assert.equal(smoothAngle(null, 123, 0.3), 123);
  assert.ok(Math.abs(smoothAngle(100, 200, 0.25) - 125) < 1e-9);
});

test('windIndex maps degrees to the 16-point rose', () => {
  assert.equal(windIndex(0), 0);
  assert.equal(windIndex(359), 0);
  assert.equal(windIndex(90), 4);
  assert.equal(windIndex(270), 12); // W
  assert.equal(windIndex(282.7), 13); // WNW (Hyderabad's Qibla)
});

test('compassHeading: phone flat and upright', () => {
  const near = (a, b) => assert.ok(Math.abs(angleDiff(a, b)) < 0.01, `${a} vs ${b}`);
  near(compassHeading(0, 0, 0), 0); // flat, top edge north
  near(compassHeading(90, 0, 0), 270); // turned anticlockwise 90deg -> facing west
  near(compassHeading(270, 0, 0), 90);
  near(compassHeading(180, 0, 0), 180);
  near(compassHeading(0, 90, 0), 0); // upright, camera north
  near(compassHeading(90, 90, 0), 270);
  near(compassHeading(180, 90, 0), 180);
  near(compassHeading(0, 45, 0), 0); // tilted, still north
  near(compassHeading(90, 30, 10), compassHeading(90, 30, 10));
});

test('headingFromEvent accepts absolute / iOS readings and rejects the rest', () => {
  const close = (actual, expected) => assert.ok(Math.abs(angleDiff(actual, expected)) < 1e-6, `${actual} vs ${expected}`);
  close(headingFromEvent({ type: 'deviceorientationabsolute', alpha: 90, beta: 0, gamma: 0 }), 270);
  close(headingFromEvent({ type: 'deviceorientation', absolute: true, alpha: 270, beta: 0, gamma: 0 }), 90);
  assert.equal(headingFromEvent({ type: 'deviceorientation', webkitCompassHeading: 123.4 }), 123.4);
  assert.equal(headingFromEvent({ type: 'deviceorientation', webkitCompassHeading: 350 }, 90), 80);
  assert.equal(headingFromEvent({ type: 'deviceorientation', absolute: false, alpha: 10, beta: 0, gamma: 0 }), null); // relative sensor
  assert.equal(headingFromEvent({ type: 'deviceorientationabsolute', alpha: null, beta: null, gamma: null }), null); // desktop
  assert.equal(headingFromEvent({ type: 'deviceorientation', webkitCompassHeading: NaN }), null);
});

test('greatCirclePoints start/end at the places, stay continuous and lie on the circle', () => {
  const a = CITIES['New York'][0];
  const pts = greatCirclePoints(a, KAABA, 32);
  assert.deepEqual(pts[0].map((v) => Math.round(v * 1e4) / 1e4), [a.lat, a.lng]);
  assert.deepEqual(pts.at(-1).map((v) => Math.round(v * 1e4) / 1e4), [KAABA.lat, KAABA.lng]);
  const mid = { lat: pts[16][0], lng: pts[16][1] };
  assert.ok(Math.abs(distanceKm(a, mid) - distanceKm(mid, KAABA)) < 1); // midpoint is equidistant
  assert.ok(pts.every((p, i) => i === 0 || Math.abs(p[1] - pts[i - 1][1]) < 30));
  const pacific = greatCirclePoints({ lat: 35, lng: 170 }, { lat: 35, lng: -170 }, 16); // across the antimeridian
  assert.ok(pacific.every((p, i) => i === 0 || Math.abs(p[1] - pacific[i - 1][1]) < 30));
});
