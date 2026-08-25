/**
 * API Service — Centralized client for all Django REST Framework endpoints.
 *
 * Every function returns { data, error } so components can handle both
 * success and failure without try/catch boilerplate.
 *
 * Uses Vite's dev-server proxy (/api → localhost:8000) so we don't need
 * absolute URLs or CORS preflight in development.
 */
import axios from 'axios';

const ACCESS_TOKEN_STORAGE_KEY = 'ks_access_token';
const REFRESH_TOKEN_STORAGE_KEY = 'ks_refresh_token';

const api = axios.create({
  baseURL: '/api',
  headers: { 'Content-Type': 'application/json' },
  timeout: 30000, // 30s — LLM generation can take a while
});

export function getAccessToken() {
  return localStorage.getItem(ACCESS_TOKEN_STORAGE_KEY) || '';
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY) || '';
}

export function hasStoredAuthTokens() {
  return Boolean(getAccessToken() || getRefreshToken());
}

export function setAuthTokens({ access, refresh }) {
  if (access) localStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, access);
  if (refresh) localStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, refresh);
}

export function clearAuthTokens() {
  localStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  localStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY);
}

api.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config || {};
    const refreshToken = getRefreshToken();

    if (
      error.response?.status === 401 &&
      refreshToken &&
      !originalRequest._retry &&
      !String(originalRequest.url || '').includes('/auth/')
    ) {
      originalRequest._retry = true;
      try {
        const refreshResponse = await axios.post('/api/auth/refresh/', { refresh: refreshToken });
        setAuthTokens({
          access: refreshResponse.data.access,
          refresh: refreshResponse.data.refresh || refreshToken,
        });
        originalRequest.headers = originalRequest.headers || {};
        originalRequest.headers.Authorization = `Bearer ${getAccessToken()}`;
        return api(originalRequest);
      } catch (refreshError) {
        clearAuthTokens();
        return Promise.reject(refreshError);
      }
    }

    if (error.response?.status === 401) {
      clearAuthTokens();
    }

    return Promise.reject(error);
  }
);

export async function loginUser(username, password) {
  try {
    const res = await api.post('/auth/login/', { username, password });
    setAuthTokens({ access: res.data.access, refresh: res.data.refresh });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.detail || err.response?.data?.error || 'Login failed' };
  }
}

export async function logoutUser() {
  const refresh = getRefreshToken();
  try {
    if (refresh) {
      await api.post('/auth/logout/', { refresh });
    }
  } catch (_) {
    // Ignore logout API failures; local logout should still succeed.
  } finally {
    clearAuthTokens();
  }
}

export async function getCurrentUser() {
  try {
    const res = await api.get('/users/me/');
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.detail || err.response?.data?.error || err.message };
  }
}

// ---------------------------------------------------------------------------
// SEARCH
// ---------------------------------------------------------------------------
export async function searchQuery(query, filters = {}, topK = 5) {
  try {
    const res = await api.post('/search/', { query, filters, top_k: topK });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

// ---------------------------------------------------------------------------
// DOCUMENTS
// ---------------------------------------------------------------------------
export async function getDocuments(filters = {}) {
  try {
    const params = {};
    if (filters.status) params.status = filters.status;
    if (filters.team_owner) params.team = filters.team_owner;
    if (filters.doc_category) params.category = filters.doc_category;
    const res = await api.get('/documents/', { params });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

export async function uploadDocument(formData) {
  try {
    const res = await api.post('/documents/upload/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30000, // upload request should return quickly after queueing
    });
    return { data: res.data, error: null };
  } catch (err) {
    const msg = err.response?.data?.message || err.response?.data?.error || err.message;
    return { data: err.response?.data || null, error: msg };
  }
}

export async function getDocumentDetail(id) {
  try {
    const res = await api.get(`/documents/${id}/`);
    return { data: res.data, error: null, status: res.status };
  } catch (err) {
    return {
      data: null,
      error: err.response?.data?.error || err.response?.data?.detail || err.message,
      status: err.response?.status || null,
    };
  }
}

export async function deleteDocument(id) {
  try {
    const res = await api.delete(`/documents/${id}/delete/`);
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

// ---------------------------------------------------------------------------
// FEEDBACK
// ---------------------------------------------------------------------------
export async function submitFeedback(searchId, rating, comment = '') {
  try {
    const res = await api.post('/feedback/', {
      search_id: searchId,
      rating,
      comment,
    });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

// ---------------------------------------------------------------------------
// ANALYTICS
// ---------------------------------------------------------------------------
export async function getAnalyticsSummary() {
  try {
    const res = await api.get('/analytics/summary/');
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

export async function getSearchVolume(days = 30) {
  try {
    const res = await api.get('/analytics/search-volume/', { params: { days } });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

export async function getTopQueries() {
  try {
    const res = await api.get('/analytics/top-queries/');
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

export async function getDocumentCoverage() {
  try {
    const res = await api.get('/analytics/document-coverage/');
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

export async function getConfidenceTrend(days = 30) {
  try {
    const res = await api.get('/analytics/confidence-trend/', { params: { days } });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
}

// ===========================================================================
// ORG CONFIG & SETUP
// ===========================================================================
// WHY RETURN { data, error } INSTEAD OF THROWING?
// Returning an object with { data, error } means callers never need try/catch blocks.
// This simplifies the UI component code significantly, forces explicit error handling
// (since you have to check the error property), and completely avoids unhandled
// promise rejection crashes.
// ===========================================================================

export const getOrgConfig = async () => {
  try {
    const res = await api.get('/org/config/');
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.response?.data?.message || err.message };
  }
};

export const uploadOrgConfig = async (file) => {
  try {
    const formData = new FormData();
    formData.append('config_file', file);
    const res = await api.post('/org/config/upload/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const updateOrgConfig = async (configJson) => {
  try {
    const res = await api.post('/org/config/upload/', configJson, {
      headers: { 'Content-Type': 'application/json' },
    });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const clearOrgConfig = async () => {
  try {
    const res = await api.delete('/org/config/');
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const startOrgSetup = async (payload) => {
  try {
    const res = await api.post('/org/setup/', payload);
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const getSetupStatus = async (jobId) => {
  try {
    const res = await api.get(`/org/setup/status/${jobId}/`);
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const startCodebaseSync = async (payload) => {
  try {
    const res = await api.post('/org/sync/', payload);
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const getCodebaseSyncStatus = async (taskId) => {
  try {
    const res = await api.get(`/org/sync/status/${taskId}/`);
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const getDocumentPage = async (documentId, pageNumber, highlightChunkId = '') => {
  try {
    const res = await api.get(`/documents/${documentId}/page/${pageNumber}/`, {
      params: highlightChunkId ? { highlight: highlightChunkId } : undefined,
    });
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};

export const getDocumentSection = async (documentId, headingSlug) => {
  try {
    const res = await api.get(`/documents/${documentId}/section/${encodeURIComponent(headingSlug)}/`);
    return { data: res.data, error: null };
  } catch (err) {
    return { data: null, error: err.response?.data?.error || err.message };
  }
};
