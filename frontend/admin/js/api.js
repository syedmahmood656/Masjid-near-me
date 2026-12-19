// Sign-in state and API calls for the admin panel.
// Access token: kept in memory only (15 minutes). Refresh token: localStorage (7 days), cleared on sign-out.
import { A } from '../../js/strings.js';

const REFRESH_KEY = 'namaz-admin:refresh';
let accessToken = null;
let refreshing = null;

export const session = { user: null };

export class ApiError extends Error {
  constructor(status, message, retryAfter = 0) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

const storage = {
  get: () => { try { return localStorage.getItem(REFRESH_KEY); } catch { return null; } },
  set: (value) => { try { localStorage.setItem(REFRESH_KEY, value); } catch { /* private mode: stay signed in for this tab only */ } },
  clear: () => { try { localStorage.removeItem(REFRESH_KEY); } catch { /* ignore */ } },
};

/** FastAPI errors are a string ("detail") or a list of field problems; turn either into one readable sentence. */
export function readableError(body) {
  const detail = body?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0];
    const where = (first.loc ?? []).filter((p) => typeof p === 'string' && !['body', 'daily', 'shifts', 'entries'].includes(p)).join(' ');
    const msg = String(first.msg ?? '').replace(/^Value error, /, '');
    return where ? `${where.replace(/_/g, ' ')}: ${msg}` : msg;
  }
  return A.genericError;
}

async function send(method, path, { json, form, auth = true } = {}) {
  const headers = { Accept: 'application/json' };
  if (json !== undefined) headers['Content-Type'] = 'application/json';
  if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`;
  try {
    return await fetch(`/api/admin${path}`, { method, headers, body: json !== undefined ? JSON.stringify(json) : form });
  } catch {
    throw new ApiError(0, A.networkError);
  }
}

function adopt(data) {
  accessToken = data.access_token;
  storage.set(data.refresh_token);
  session.user = data.user;
}

async function tryRefresh() {
  const token = storage.get();
  if (!token) return false;
  refreshing ??= (async () => {
    try {
      const res = await send('POST', '/refresh', { json: { refresh_token: token }, auth: false });
      if (!res.ok) return false;
      adopt(await res.json());
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

/** Authenticated JSON call. Refreshes an expired access token once; if that fails the user is signed out. */
export async function call(method, path, options = {}) {
  let res = await send(method, path, options);
  if (res.status === 401 && options.auth !== false) {
    if (await tryRefresh()) {
      res = await send(method, path, options);
    }
    if (res.status === 401) {
      signOut();
      window.dispatchEvent(new Event('admin:signed-out'));
    }
  }
  if (!res.ok) {
    let body = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    throw new ApiError(res.status, readableError(body), Number(res.headers.get('Retry-After')) || 0);
  }
  return res.status === 204 ? null : res.json();
}

export async function login(email, password) {
  adopt(await call('POST', '/login', { json: { email, password }, auth: false }));
  return session.user;
}

export async function restoreSession() {
  if (!(await tryRefresh())) return null;
  return session.user;
}

export function signOut() {
  accessToken = null;
  session.user = null;
  storage.clear();
}
