export function normalizeUrl(url) {
  return (url || '').trim().replace(/\/+$/, '');
}

export function joinUrl(baseUrl, path) {
  const base = normalizeUrl(baseUrl);
  if (!base) return '';
  if (!path) return base;
  return `${base}${path.startsWith('/') ? path : `/${path}`}`;
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function now() {
  return Date.now();
}

export function isOnline() {
  return typeof navigator === 'undefined' ? true : navigator.onLine;
}

export function safeJsonParse(value, fallback = null) {
  try {
    return JSON.parse(value);
  } catch (_) {
    return fallback;
  }
}

export function truncate(text, length = 160) {
  const value = String(text || '').trim();
  if (value.length <= length) return value;
  return `${value.slice(0, length).trimEnd()}...`;
}

export function decodeJwtPayload(token) {
  if (!token || token.split('.').length < 2) return null;
  try {
    const segment = token.split('.')[1];
    const normalized = segment.replace(/-/g, '+').replace(/_/g, '/');
    const decoded = atob(normalized);
    return JSON.parse(decoded);
  } catch (_) {
    return null;
  }
}

export function formatTimestamp(timestamp) {
  if (!timestamp) return '';
  try {
    return new Date(timestamp).toLocaleString();
  } catch (_) {
    return '';
  }
}

export function slugify(text) {
  return String(text || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}
