// Admin API client. The short-lived access token lives only in memory; the refresh token is an
// HttpOnly cookie the page cannot read, so a page reload quietly signs back in.
import { S } from '../strings.js';
import { detailMessage } from './forms.js';

export class AdminApiError extends Error {
  constructor(status, message, retryAfter = 0) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

let accessToken = null;
let refreshing = null;
let onSessionEnd = () => {};

export const setSessionEndHandler = (fn) => { onSessionEnd = fn; };

async function send(method, path, { body, form, params } = {}) {
  const headers = { Accept: 'application/json' };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  const query = params ? `?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null))}` : '';
  let response;
  try {
    response = await fetch(`/api/admin${path}${query}`, { method, headers, body: payload, credentials: 'same-origin' });
  } catch {
    throw new AdminApiError(0, S.networkError);
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new AdminApiError(response.status, detailMessage(data, S.serverError), Number(response.headers.get('retry-after')) || 0);
  }
  return data;
}

async function refreshSession() {
  refreshing ??= send('POST', '/refresh')
    .then((data) => { accessToken = data.access_token; return data; })
    .finally(() => { refreshing = null; });
  return refreshing;
}

async function call(method, path, options) {
  try {
    return await send(method, path, options);
  } catch (error) {
    if (!(error instanceof AdminApiError) || error.status !== 401) throw error;
    try {
      await refreshSession();
    } catch {
      accessToken = null;
      onSessionEnd();
      throw error;
    }
    return send(method, path, options); // one retry with the new token
  }
}

export const adminApi = {
  async login(email, password) {
    const data = await send('POST', '/login', { body: { email, password } });
    accessToken = data.access_token;
    return data.user;
  },
  /** Silent sign-in from the refresh cookie; resolves to the user or null. */
  async resume() {
    try {
      return (await refreshSession()).user;
    } catch {
      return null;
    }
  },
  async logout() {
    try { await send('POST', '/logout'); } finally { accessToken = null; }
  },
  me: () => call('GET', '/me'),
  masjids: (params) => call('GET', '/masjids', { params }),
  masjid: (id) => call('GET', `/masjids/${id}`),
  timings: (id) => call('GET', `/masjids/${id}/timings`),
  saveDaily: (id, body) => call('PUT', `/masjids/${id}/timings`, { body }),
  saveJumuah: (id, body) => call('PUT', `/masjids/${id}/jumuah`, { body }),
  saveEid: (id, body) => call('PUT', `/masjids/${id}/eid`, { body }),
  uploadPhoto: (id, file) => {
    const form = new FormData();
    form.append('file', file);
    return call('POST', `/masjids/${id}/photo`, { form });
  },
  removePhoto: (id) => call('DELETE', `/masjids/${id}/photo`),
  // superadmin
  createMasjid: (body) => call('POST', '/masjids', { body }),
  updateMasjid: (id, body) => call('PATCH', `/masjids/${id}`, { body }),
  users: () => call('GET', '/users'),
  createUser: (body) => call('POST', '/users', { body }),
  updateUser: (id, body) => call('PATCH', `/users/${id}`, { body }),
  organisers: (masjidId) => call('GET', `/masjids/${masjidId}/organisers`),
  assign: (masjidId, userId) => call('POST', `/masjids/${masjidId}/organisers`, { body: { user_id: userId } }),
  unassign: (masjidId, userId) => call('DELETE', `/masjids/${masjidId}/organisers/${userId}`),
};
