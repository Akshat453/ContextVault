import { DEFAULT_SESSION, STORAGE_KEYS } from '../shared/constants.js';

let sessionCache = null;

export async function getSession() {
  if (sessionCache) return { ...DEFAULT_SESSION, ...sessionCache };
  const stored = await chrome.storage.local.get(STORAGE_KEYS.SESSION);
  sessionCache = { ...DEFAULT_SESSION, ...(stored[STORAGE_KEYS.SESSION] || {}) };
  return sessionCache;
}

export async function saveSession(nextSession) {
  const current = await getSession();
  sessionCache = { ...current, ...nextSession };
  await chrome.storage.local.set({ [STORAGE_KEYS.SESSION]: sessionCache });
  return sessionCache;
}

export async function clearSession() {
  sessionCache = { ...DEFAULT_SESSION };
  await chrome.storage.local.remove(STORAGE_KEYS.SESSION);
  return sessionCache;
}

export async function withSessionUpdate(updater) {
  const current = await getSession();
  const next = await updater(current);
  return saveSession(next);
}
