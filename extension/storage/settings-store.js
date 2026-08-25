import { DEFAULT_SETTINGS, STORAGE_KEYS } from '../shared/constants.js';
import { normalizeUrl } from '../shared/utils.js';

export async function getSettings() {
  const stored = await chrome.storage.sync.get(STORAGE_KEYS.SETTINGS);
  return { ...DEFAULT_SETTINGS, ...(stored[STORAGE_KEYS.SETTINGS] || {}) };
}

export async function saveSettings(nextSettings) {
  const current = await getSettings();
  const merged = {
    ...current,
    ...nextSettings,
    backendUrl: normalizeUrl(nextSettings.backendUrl ?? current.backendUrl),
    authDiscoveryUrl: normalizeUrl(nextSettings.authDiscoveryUrl ?? current.authDiscoveryUrl),
  };
  await chrome.storage.sync.set({ [STORAGE_KEYS.SETTINGS]: merged });
  return merged;
}

export async function clearSettings() {
  await chrome.storage.sync.remove(STORAGE_KEYS.SETTINGS);
}
