import { formatSearchError, normalizeError } from '../shared/errors.js';
import { API_TIMEOUT_MS, HEALTH_TIMEOUT_MS } from '../shared/constants.js';
import { joinUrl, isOnline } from '../shared/utils.js';
import { getSettings } from '../storage/settings-store.js';
import { getSession } from '../storage/session-store.js';
import { ensureFreshAccessToken, signOut } from '../auth/auth-manager.js';

async function request(path, options = {}, { auth = true, timeout = API_TIMEOUT_MS } = {}) {
  const settings = await getSettings();
  if (!settings.backendUrl) {
    throw new Error('Configure a backend URL in extension settings before searching.');
  }
  if (!isOnline()) {
    throw new Error('You appear to be offline.');
  }

  const headers = new Headers(options.headers || {});
  headers.set('Content-Type', headers.get('Content-Type') || 'application/json');

  let session = await getSession();
  if (auth) {
    session = await ensureFreshAccessToken();
    if (session.accessToken) {
      headers.set('Authorization', `Bearer ${session.accessToken}`);
    }
    if (session.activeOrgId || settings.activeOrgId) {
      headers.set('X-Organization-Id', session.activeOrgId || settings.activeOrgId);
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  try {
    const response = await fetch(joinUrl(settings.backendUrl, path), {
      ...options,
      headers,
      signal: controller.signal,
    });

    if (response.status === 401 && auth) {
      const refreshed = await ensureFreshAccessToken({ forceRefresh: true });
      if (!refreshed.accessToken) {
        await signOut();
        throw new Error('Your session expired. Please sign in again.');
      }
      headers.set('Authorization', `Bearer ${refreshed.accessToken}`);
      const retry = await fetch(joinUrl(settings.backendUrl, path), {
        ...options,
        headers,
      });
      return parseResponse(retry);
    }

    return parseResponse(response);
  } catch (error) {
    if (error.name === 'AbortError') {
      throw new Error('The request timed out. Please try again.');
    }
    throw new Error(normalizeError(error, 'The backend request failed.'));
  } finally {
    clearTimeout(timer);
  }
}

async function parseResponse(response) {
  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json') ? await response.json().catch(() => ({})) : await response.text();
  if (!response.ok) {
    const message = typeof payload === 'string' ? payload : payload.error || payload.detail || response.statusText;
    throw new Error(message || 'The backend returned an error.');
  }
  return payload;
}

export async function search(query, filters = {}, topK = 5) {
  try {
    return await request((await getSettings()).searchPath, {
      method: 'POST',
      body: JSON.stringify({ query, filters, top_k: topK }),
    }, { auth: true });
  } catch (error) {
    throw new Error(formatSearchError(error));
  }
}

export async function getDocuments() {
  return request((await getSettings()).documentsPath, { method: 'GET' }, { auth: true });
}

export async function uploadDocument(file) {
  const settings = await getSettings();
  const session = await ensureFreshAccessToken();
  const formData = new FormData();
  formData.append('file', file);

  const headers = {};
  if (session.accessToken) headers.Authorization = `Bearer ${session.accessToken}`;

  const response = await fetch(joinUrl(settings.backendUrl, settings.uploadPath), {
    method: 'POST',
    body: formData,
    headers,
  });
  return parseResponse(response);
}

export async function checkHealth() {
  const settings = await getSettings();
  return request(settings.healthPath, { method: 'GET' }, { auth: false, timeout: HEALTH_TIMEOUT_MS });
}

export async function fetchProfile() {
  const settings = await getSettings();
  if (!settings.profilePath) return null;
  try {
    return await request(settings.profilePath, { method: 'GET' }, { auth: true });
  } catch (error) {
    if (/404/.test(error.message)) {
      return null;
    }
    throw error;
  }
}
