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

const api = axios.create({
  baseURL: '/api',
  headers: { 'Content-Type': 'application/json' },
  timeout: 30000, // 30s — LLM generation can take a while
});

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
      timeout: 120000, // 2 min — large PDFs need time
    });
    return { data: res.data, error: null };
  } catch (err) {
    // Upload endpoint returns { message } on 500, not { error }
    const msg = err.response?.data?.message || err.response?.data?.error || err.message;
    return { data: err.response?.data || null, error: msg };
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
