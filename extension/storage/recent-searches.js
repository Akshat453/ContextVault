import { MAX_RECENT_SEARCHES, STORAGE_KEYS } from '../shared/constants.js';

export async function getRecentSearches() {
  const stored = await chrome.storage.local.get(STORAGE_KEYS.RECENT_SEARCHES);
  return stored[STORAGE_KEYS.RECENT_SEARCHES] || [];
}

export async function addRecentSearch(entry) {
  const current = await getRecentSearches();
  const deduped = current.filter((item) => item.query !== entry.query);
  const next = [{ ...entry, savedAt: Date.now() }, ...deduped].slice(0, MAX_RECENT_SEARCHES);
  await chrome.storage.local.set({ [STORAGE_KEYS.RECENT_SEARCHES]: next });
  return next;
}

export async function clearRecentSearches() {
  await chrome.storage.local.remove(STORAGE_KEYS.RECENT_SEARCHES);
}
