import { search } from '../api/search.js';
import { checkHealth } from '../api/health.js';
import { getAuthStatus } from '../auth/auth-manager.js';
import { getRecentSearches, addRecentSearch, clearRecentSearches } from '../storage/recent-searches.js';
import { getSettings, saveSettings } from '../storage/settings-store.js';
import { sendRuntimeMessage } from '../messaging/messages.js';
import { MESSAGE_TYPES } from '../shared/constants.js';
import { buildStatusBadge, sourceLabel } from '../shared/ui-state.js';
import { formatSearchError } from '../shared/errors.js';
import { truncate } from '../shared/utils.js';

const tabButtons = [...document.querySelectorAll('.tab-button')];
const tabPanels = [...document.querySelectorAll('.tab-panel')];

function switchTab(target) {
  tabButtons.forEach((button) => button.classList.toggle('active', button.dataset.tab === target));
  tabPanels.forEach((panel) => panel.classList.toggle('active', panel.id === `tab-${target}`));
}

tabButtons.forEach((button) => button.addEventListener('click', () => switchTab(button.dataset.tab)));

const queryInput = document.getElementById('query-input');
const searchResult = document.getElementById('search-result');
const searchStatus = document.getElementById('search-status');
const authStatus = document.getElementById('auth-status');
const authButton = document.getElementById('auth-button');
const recentList = document.getElementById('recent-list');
const connectionStatus = document.getElementById('connection-status');

const settingsFields = [
  'backend-url',
  'auth-discovery-url',
  'auth-client-id',
  'auth-audience',
  'auth-scopes',
  'profile-path',
  'default-team',
  'default-category',
  'active-org-label',
];

function renderSources(citations = {}) {
  return Object.entries(citations).map(([id, source]) => {
    return `<div class="source-line"><strong>[${id}]</strong> ${sourceLabel(source)}</div>`;
  }).join('');
}

function renderResult(result) {
  searchResult.innerHTML = `
    <div class="card">
      <div>${buildStatusBadge(result.confidence_level || result.retrieval_level || 'ready', 'info')}</div>
      <div class="answer">${result.answer || 'No answer returned.'}</div>
      ${renderSources(result.citations)}
    </div>
  `;
}

async function loadSettings() {
  const settings = await getSettings();
  document.getElementById('backend-url').value = settings.backendUrl;
  document.getElementById('auth-discovery-url').value = settings.authDiscoveryUrl;
  document.getElementById('auth-client-id').value = settings.authClientId;
  document.getElementById('auth-audience').value = settings.authAudience;
  document.getElementById('auth-scopes').value = settings.authScopes;
  document.getElementById('profile-path').value = settings.profilePath;
  document.getElementById('default-team').value = settings.defaultTeam;
  document.getElementById('default-category').value = settings.defaultCategory;
  document.getElementById('active-org-id').value = settings.activeOrgId;
  document.getElementById('active-org-label').value = settings.activeOrgLabel;
}

async function loadAuthState() {
  const response = await sendRuntimeMessage(MESSAGE_TYPES.AUTH_STATUS, {});
  const status = response?.data || response;
  const isAuthenticated = Boolean(status?.isAuthenticated);
  authButton.textContent = isAuthenticated ? 'Sign Out' : 'Sign In';
  authStatus.innerHTML = isAuthenticated
    ? buildStatusBadge(status.session?.user?.email || 'Signed in', 'success')
    : buildStatusBadge('Signed out', 'warning');
}

async function loadRecentSearches() {
  const recent = await getRecentSearches();
  if (!recent.length) {
    recentList.innerHTML = '<div class="empty-state">No recent searches yet.</div>';
    return;
  }
  recentList.innerHTML = recent.map((entry) => `
    <button class="card recent-button" data-query="${entry.query}">
      <strong>${entry.query}</strong>
      <div class="source-line">${truncate(entry.answer || entry.source || 'Previous search', 110)}</div>
    </button>
  `).join('');

  recentList.querySelectorAll('.recent-button').forEach((button) => {
    button.addEventListener('click', async () => {
      switchTab('search');
      queryInput.value = button.dataset.query;
      await runSearch(button.dataset.query, 'recent');
    });
  });
}

async function runSearch(query, source = 'popup') {
  searchStatus.innerHTML = buildStatusBadge('Searching', 'info');
  const settings = await getSettings();
  const filters = {};
  if (settings.defaultTeam) filters.team_owner = settings.defaultTeam;
  if (settings.defaultCategory) filters.doc_category = settings.defaultCategory;
  try {
    const result = await search(query, filters);
    renderResult(result);
    searchStatus.innerHTML = buildStatusBadge('Search complete', 'success');
    await addRecentSearch({ query, source, answer: truncate(result.answer, 120) });
    await loadRecentSearches();
  } catch (error) {
    searchResult.innerHTML = `<div class="card">${formatSearchError(error)}</div>`;
    searchStatus.innerHTML = buildStatusBadge('Search failed', 'danger');
  }
}

document.getElementById('search-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const query = queryInput.value.trim();
  if (!query) return;
  await sendRuntimeMessage(MESSAGE_TYPES.SET_SEARCH_CONTEXT, { query, source: 'popup' });
  await runSearch(query, 'popup');
});

document.getElementById('open-drawer-button').addEventListener('click', async () => {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  const query = queryInput.value.trim();
  await sendRuntimeMessage(MESSAGE_TYPES.SET_SEARCH_CONTEXT, { query, source: 'popup-drawer' });
  if (tab?.id) {
    await chrome.tabs.sendMessage(tab.id, {
      type: MESSAGE_TYPES.OPEN_DRAWER,
      payload: { query, source: 'popup-drawer' },
    });
  }
});

authButton.addEventListener('click', async () => {
  if (authButton.textContent === 'Sign Out') {
    await sendRuntimeMessage(MESSAGE_TYPES.AUTH_SIGN_OUT, {});
    await loadAuthState();
    return;
  }
  searchStatus.innerHTML = buildStatusBadge('Signing in', 'info');
  const response = await sendRuntimeMessage(MESSAGE_TYPES.AUTH_SIGN_IN, {});
  if (response?.ok === false) {
    searchResult.innerHTML = `<div class="card">${response.error}</div>`;
    searchStatus.innerHTML = buildStatusBadge('Sign-in failed', 'danger');
    return;
  }
  await loadAuthState();
  searchStatus.innerHTML = buildStatusBadge('Signed in', 'success');
});

document.getElementById('save-settings-button').addEventListener('click', async () => {
  const payload = {
    backendUrl: document.getElementById('backend-url').value,
    authDiscoveryUrl: document.getElementById('auth-discovery-url').value,
    authClientId: document.getElementById('auth-client-id').value,
    authAudience: document.getElementById('auth-audience').value,
    authScopes: document.getElementById('auth-scopes').value,
    profilePath: document.getElementById('profile-path').value,
    defaultTeam: document.getElementById('default-team').value,
    defaultCategory: document.getElementById('default-category').value,
    activeOrgId: document.getElementById('active-org-id').value,
    activeOrgLabel: document.getElementById('active-org-label').value,
  };
  await saveSettings(payload);
  connectionStatus.innerHTML = buildStatusBadge('Settings saved', 'success');
});

document.getElementById('test-connection-button').addEventListener('click', async () => {
  connectionStatus.innerHTML = buildStatusBadge('Testing connection', 'info');
  try {
    const result = await checkHealth();
    connectionStatus.innerHTML = `${buildStatusBadge('Connected', 'success')}<div style="margin-top:8px;">${JSON.stringify(result)}</div>`;
  } catch (error) {
    connectionStatus.innerHTML = `${buildStatusBadge('Connection failed', 'danger')}<div style="margin-top:8px;">${error.message}</div>`;
  }
});

document.getElementById('clear-recent-button').addEventListener('click', async () => {
  await clearRecentSearches();
  await loadRecentSearches();
});

async function bootstrap() {
  await loadSettings();
  await loadAuthState();
  await loadRecentSearches();

  const response = await sendRuntimeMessage(MESSAGE_TYPES.GET_SEARCH_CONTEXT, {});
  const searchContext = response?.data || response;
  if (searchContext?.query) {
    queryInput.value = searchContext.query;
  }
}

bootstrap();
