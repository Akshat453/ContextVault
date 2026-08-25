import { createMessageRouter } from '../messaging/router.js';
import { CONTEXT_MENU_ID, MESSAGE_TYPES } from '../shared/constants.js';
import { signIn, signOut, getAuthStatus } from '../auth/auth-manager.js';
import { saveSession } from '../storage/session-store.js';
import { saveSettings } from '../storage/settings-store.js';

let lastSearchContext = {
  query: '',
  source: 'manual',
  pageUrl: '',
  pageTitle: '',
  selectedText: '',
};

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: CONTEXT_MENU_ID,
    title: 'Search Knowledge Base',
    contexts: ['selection'],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== CONTEXT_MENU_ID || !tab?.id) return;
  lastSearchContext = {
    query: info.selectionText || '',
    source: 'context-menu',
    pageUrl: tab.url || '',
    pageTitle: tab.title || '',
    selectedText: info.selectionText || '',
  };
  await chrome.tabs.sendMessage(tab.id, {
    type: MESSAGE_TYPES.OPEN_DRAWER,
    payload: lastSearchContext,
  });
});

chrome.commands.onCommand.addListener(async (command) => {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab?.id) return;
  if (command === 'toggle-side-drawer') {
    await chrome.tabs.sendMessage(tab.id, {
      type: MESSAGE_TYPES.OPEN_DRAWER,
      payload: { ...lastSearchContext, source: 'shortcut' },
    });
  }
  if (command === 'search-current-selection') {
    await chrome.tabs.sendMessage(tab.id, {
      type: MESSAGE_TYPES.OPEN_DRAWER,
      payload: { ...lastSearchContext, source: 'shortcut-selection' },
    });
  }
});

chrome.runtime.onMessage.addListener(
  createMessageRouter({
    async [MESSAGE_TYPES.OPEN_DRAWER](payload, sender) {
      const tabId = sender?.tab?.id || (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0]?.id;
      if (tabId) {
        await chrome.tabs.sendMessage(tabId, {
          type: MESSAGE_TYPES.OPEN_DRAWER,
          payload,
        });
      }
      return { opened: Boolean(tabId) };
    },
    async [MESSAGE_TYPES.SET_SEARCH_CONTEXT](payload) {
      lastSearchContext = { ...lastSearchContext, ...payload };
      return lastSearchContext;
    },
    async [MESSAGE_TYPES.GET_SEARCH_CONTEXT]() {
      return lastSearchContext;
    },
    async [MESSAGE_TYPES.AUTH_SIGN_IN]() {
      const session = await signIn();
      return { session };
    },
    async [MESSAGE_TYPES.AUTH_SIGN_OUT]() {
      const session = await signOut();
      return { session };
    },
    async [MESSAGE_TYPES.AUTH_STATUS]() {
      return getAuthStatus();
    },
    async AUTH_CALLBACK_PAGE_LOADED(payload) {
      return { received: true, href: payload.href || '' };
    },
    async [MESSAGE_TYPES.SESSION_UPDATED](payload) {
      return saveSession(payload);
    },
    async [MESSAGE_TYPES.SETTINGS_UPDATED](payload) {
      return saveSettings(payload);
    },
  })
);
