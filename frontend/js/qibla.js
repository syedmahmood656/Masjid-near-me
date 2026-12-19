// Qibla compass dialog. Sensor handling:
//  - iOS: DeviceOrientationEvent.requestPermission() (needs a tap) + event.webkitCompassHeading
//  - Android/Chrome: the `deviceorientationabsolute` event
//  - anything else / denied / no sensor: a fixed dial with the bearing, plus a map line to the Kaaba
import { S } from './strings.js';
import { $, h, icon } from './ui.js';
import {
  ALIGN_TOLERANCE_DEG, KAABA, angleDiff, bearingTo, distanceKm, greatCirclePoints, headingFromEvent,
  smoothAngle, windIndex,
} from './util.js';

const SENSOR_TIMEOUT_MS = 2500;
const SMOOTHING = 0.3;
const SVG_NS = 'http://www.w3.org/2000/svg';

let hooks = { origin: () => null, choosePlace: () => {} };
let ownFix = null; // a position found inside this dialog; kept in memory only, never stored or searched with
let session = null;

export function initQibla({ origin, choosePlace }) {
  hooks = { origin, choosePlace };
  const dialog = $('#dlg-qibla');
  $('#btn-qibla-icon').replaceChildren(icon('compass'));
  $('#btn-qibla').addEventListener('click', openQibla);
  dialog.addEventListener('close', stop);
}

export function openQibla() {
  const dialog = $('#dlg-qibla');
  stop();
  const origin = hooks.origin() ?? ownFix;
  if (origin) startCompass(origin);
  else renderNeedLocation();
  if (!dialog.open) dialog.showModal();
}

// ---------- step 1: we need to know where the user is ----------
function renderNeedLocation(message = '') {
  const body = $('#qibla-body');
  body.replaceChildren(
    h('p', { class: 'qibla-note' }, S.qiblaNeedLocation),
    message && h('p', { class: 'hero-message', role: 'status' }, message),
    h(
      'div',
      { class: 'qibla-actions' },
      h('button', { class: 'btn btn-primary btn-block', type: 'button', id: 'qibla-locate' }, S.useLocation),
      h('button', { class: 'btn btn-secondary btn-block', type: 'button', id: 'qibla-place' }, S.choosePlace),
    ),
  );
  $('#qibla-place').addEventListener('click', () => {
    $('#dlg-qibla').close();
    hooks.choosePlace();
  });
  $('#qibla-locate').addEventListener('click', (event) => {
    const button = event.currentTarget;
    if (!('geolocation' in navigator)) return renderNeedLocation(S.geoUnsupported);
    button.disabled = true;
    button.textContent = S.locating;
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        ownFix = { lat: coords.latitude, lng: coords.longitude, label: S.currentLocation, source: 'gps' };
        startCompass(ownFix);
      },
      (error) => renderNeedLocation(error.code === 1 ? S.geoDenied : error.code === 3 ? S.geoTimeout : S.geoUnavailable),
      { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 },
    );
  });
}

// ---------- the dial ----------
const polar = (radius, deg) => [radius * Math.sin((deg * Math.PI) / 180), -radius * Math.cos((deg * Math.PI) / 180)];

function buildDialSvg(bearing) {
  const [zx1, zy1] = polar(102, -ALIGN_TOLERANCE_DEG);
  const [zx2, zy2] = polar(102, ALIGN_TOLERANCE_DEG);
  let ticks = '';
  for (let a = 0; a < 360; a += 5) {
    const major = a % 45 === 0;
    const mid = a % 15 === 0;
    const [x1, y1] = polar(98, a);
    const [x2, y2] = polar(major ? 84 : mid ? 89 : 93, a);
    ticks += `<line x1="${x1.toFixed(2)}" y1="${y1.toFixed(2)}" x2="${x2.toFixed(2)}" y2="${y2.toFixed(2)}" class="tick${major ? ' major' : ''}"/>`;
  }
  const L = S.compassLetters;
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '-112 -126 224 238');
  svg.setAttribute('class', 'qibla-dial');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', S.compassDialLabel);
  svg.innerHTML = `
    <path class="zone" d="M ${zx1.toFixed(2)} ${zy1.toFixed(2)} A 102 102 0 0 1 ${zx2.toFixed(2)} ${zy2.toFixed(2)}"/>
    <g id="qibla-dial-rotor" transform="rotate(0)">
      <circle class="dial-face" r="98"/>
      ${ticks}
      <text class="dial-letter north" x="0" y="-68">${L.n}</text>
      <text class="dial-letter" x="68" y="0">${L.e}</text>
      <text class="dial-letter" x="0" y="72">${L.s}</text>
      <text class="dial-letter" x="-68" y="0">${L.w}</text>
      <g transform="rotate(${bearing.toFixed(2)})">
        <line class="needle" x1="0" y1="0" x2="0" y2="-62"/>
        <g transform="translate(0 -76)">
          <rect class="kaaba" x="-10" y="-10" width="20" height="20" rx="3"/>
          <rect class="kaaba-band" x="-10" y="-5" width="20" height="4"/>
        </g>
      </g>
    </g>
    <polygon class="top-marker" points="0,-122 -8,-108 8,-108"/>
    <circle class="hub" r="6"/>`;
  return svg;
}

// ---------- step 2: the compass ----------
function startCompass(origin) {
  const bearing = bearingTo(origin, KAABA);
  const km = Math.round(distanceKm(origin, KAABA));
  const dir = S.winds[windIndex(bearing)];
  const svg = buildDialSvg(bearing);

  const els = {
    status: h('p', { class: 'qibla-status', id: 'qibla-status' }),
    facing: h('p', { class: 'qibla-facing', id: 'qibla-facing' }),
    live: h('p', { class: 'sr-only', id: 'qibla-live', role: 'status', 'aria-live': 'polite' }),
    actions: h('div', { class: 'qibla-actions', id: 'qibla-actions' }),
    mapBox: h('div', { class: 'qibla-map-wrap', hidden: true }, h('div', { id: 'qibla-map', class: 'qibla-map', role: 'region', 'aria-label': S.qiblaMapLabel })),
  };

  $('#qibla-body').replaceChildren(
    h('p', { class: 'qibla-origin' }, S.qiblaFrom(origin.label)),
    h('div', { class: 'qibla-stage', id: 'qibla-stage' }, svg),
    h('div', { class: 'qibla-readout' }, h('p', { class: 'qibla-bearing', 'aria-label': S.qiblaBearingLabel }, h('strong', { id: 'qibla-degrees' }, `${Math.round(bearing)}°`), ' ', h('span', {}, dir)), h('p', { class: 'muted' }, S.qiblaDistance(km))),
    els.status,
    els.facing,
    els.live,
    els.actions,
    els.mapBox,
    h('p', { class: 'qibla-hint' }, S.calibrationHint),
    h('p', { class: 'qibla-hint' }, S.northNote),
  );

  session = { bearing, origin, els, svg, rotor: svg.querySelector('#qibla-dial-rotor'), mode: 'waiting', smooth: null, aligned: false, frame: 0, timer: 0, listener: null, eventName: null, map: null };

  const needsPermission = typeof DeviceOrientationEvent !== 'undefined' && typeof DeviceOrientationEvent.requestPermission === 'function';
  if (needsPermission) {
    setMode('needs-permission');
    els.actions.replaceChildren(h('button', { class: 'btn btn-primary btn-block', type: 'button', id: 'qibla-enable' }, icon('compass'), S.enableCompass));
    $('#qibla-enable').addEventListener('click', async () => {
      try {
        const result = await DeviceOrientationEvent.requestPermission();
        if (!session) return;
        if (result === 'granted') listen();
        else setMode('static', S.compassDenied);
      } catch {
        if (session) setMode('static', S.compassUnavailable);
      }
    });
  } else if (typeof window.DeviceOrientationEvent === 'undefined') {
    setMode('static', S.compassUnavailable);
  } else {
    listen();
  }
}

function setMode(mode, message = '') {
  if (!session) return;
  session.mode = mode;
  const { els } = session;
  els.status.textContent = { 'needs-permission': S.compassPermissionNote, waiting: S.compassWaiting, live: '', static: message }[mode];
  els.status.classList.toggle('is-warning', mode === 'static');
  if (mode !== 'needs-permission') els.actions.replaceChildren();
  if (mode === 'static') {
    session.smooth = null;
    session.rotor.setAttribute('transform', 'rotate(0)');
    $('#qibla-stage').classList.remove('is-aligned');
    els.facing.textContent = S.fixedBearing(Math.round(session.bearing));
    els.mapBox.hidden = false;
    drawMap();
  } else if (mode !== 'live') {
    els.facing.textContent = '';
  }
}

function listen() {
  if (!session) return;
  const useAbsolute = 'ondeviceorientationabsolute' in window;
  session.eventName = useAbsolute ? 'deviceorientationabsolute' : 'deviceorientation';
  session.listener = onOrientation;
  window.addEventListener(session.eventName, onOrientation);
  setMode('waiting');
  session.timer = setTimeout(() => {
    if (session && session.mode === 'waiting') setMode('static', window.isSecureContext ? S.compassUnavailable : `${S.compassUnavailable} ${S.compassNeedsHttps}`);
  }, SENSOR_TIMEOUT_MS);
}

function onOrientation(event) {
  if (!session || session.mode === 'static') return;
  const heading = headingFromEvent(event, screen.orientation?.angle ?? 0);
  if (heading === null) return;
  if (session.mode !== 'live') {
    clearTimeout(session.timer);
    setMode('live');
  }
  session.smooth = smoothAngle(session.smooth, heading, SMOOTHING);
  if (!session.frame) session.frame = requestAnimationFrame(render);
}

function render() {
  if (!session) return;
  session.frame = 0;
  const heading = session.smooth;
  if (heading === null) return;
  session.rotor.setAttribute('transform', `rotate(${(-heading).toFixed(2)})`);

  const diff = angleDiff(heading, session.bearing); // + means the Qibla is to the right
  const aligned = Math.abs(diff) <= ALIGN_TOLERANCE_DEG;
  const { els } = session;
  els.facing.textContent = aligned ? S.alignedText : `${S.youFace(Math.round(heading))}. ${diff > 0 ? S.turnRight(Math.round(Math.abs(diff))) : S.turnLeft(Math.round(Math.abs(diff)))}`;
  $('#qibla-stage').classList.toggle('is-aligned', aligned);
  els.facing.classList.toggle('is-aligned', aligned);
  if (aligned !== session.aligned) {
    session.aligned = aligned;
    els.live.textContent = aligned ? S.alignedText : ''; // announced only when the state changes, not every frame
    if (aligned) navigator.vibrate?.(40);
  }
}

// ---------- fallback map: a great-circle line to the Kaaba ----------
function drawMap() {
  if (!session || session.map || typeof L === 'undefined') return;
  const { origin } = session;
  const map = L.map('qibla-map', { zoomControl: true, attributionControl: true });
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: S.mapAttribution }).addTo(map);
  const line = L.polyline(greatCirclePoints(origin, KAABA), { color: '#1F5C46', weight: 3, dashArray: '6 6' }).addTo(map);
  L.circleMarker([origin.lat, origin.lng], { radius: 7, color: '#C9A24B', fillColor: '#fff', fillOpacity: 1, weight: 4 }).addTo(map);
  L.circleMarker([KAABA.lat, KAABA.lng], { radius: 8, color: '#fff', fillColor: '#23302A', fillOpacity: 1, weight: 2 }).addTo(map);
  session.map = map;
  // The dialog may not have a size yet when this runs; fit once it does.
  requestAnimationFrame(() => {
    if (session?.map !== map) return;
    map.invalidateSize();
    map.fitBounds(line.getBounds().pad(0.25), { animate: false });
  });
}

function stop() {
  if (!session) return;
  clearTimeout(session.timer);
  cancelAnimationFrame(session.frame);
  if (session.listener) window.removeEventListener(session.eventName, session.listener);
  session.map?.remove();
  session = null;
}
