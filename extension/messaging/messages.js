import { MESSAGE_TYPES } from '../shared/constants.js';

export { MESSAGE_TYPES };

export function sendRuntimeMessage(type, payload = {}) {
  return chrome.runtime.sendMessage({ type, payload });
}

export function sendTabMessage(tabId, type, payload = {}) {
  return chrome.tabs.sendMessage(tabId, { type, payload });
}
