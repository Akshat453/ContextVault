import { search } from '../api/search.js';
import { addRecentSearch } from '../storage/recent-searches.js';
import { getSettings } from '../storage/settings-store.js';
import { getAuthStatus } from '../auth/auth-manager.js';
import { sendRuntimeMessage } from '../messaging/messages.js';
import { MESSAGE_TYPES, DRAWER_ROOT_ID } from '../shared/constants.js';
import { buildDrawerMarkup } from './drawer-template.js';
import { buildStatusBadge } from '../shared/ui-state.js';
import { formatSearchError } from '../shared/errors.js';
import { formatTimestamp, truncate } from '../shared/utils.js';

function buildSources(citations = {}) {
  return Object.entries(citations).map(([id, cite]) => {
    const secondary = cite.source_type === 'github'
      ? `${cite.repo_name || 'Unknown repo'} / ${cite.file_path || cite.document_title || 'Unknown file'}`
      : cite.document_title || 'Unknown source';
    return `<div class="ksd-source"><strong>[${id}]</strong> ${secondary}</div>`;
  }).join('');
}

function renderResult(contentEl, result) {
  contentEl.innerHTML = `
    <div class="ksd-card">
      <div>${buildStatusBadge(result.confidence_level || result.retrieval_level || 'Ready', 'info')}</div>
      <div class="ksd-answer">${result.answer || 'No answer returned.'}</div>
      ${buildSources(result.citations)}
    </div>
  `;
}

export function createDrawer() {
  let container = document.getElementById(DRAWER_ROOT_ID);
  let shadowRoot;

  if (!container) {
    container = document.createElement('div');
    container.id = DRAWER_ROOT_ID;
    container.className = 'ksd-host';
    shadowRoot = container.attachShadow({ mode: 'open' });
    const style = document.createElement('style');
    style.textContent = '';
    shadowRoot.append(style);
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = chrome.runtime.getURL('drawer/drawer.css');
    shadowRoot.append(link);
    const wrapper = document.createElement('div');
    wrapper.innerHTML = buildDrawerMarkup();
    shadowRoot.append(wrapper);
    document.body.appendChild(container);
  } else {
    shadowRoot = container.shadowRoot;
  }

  const shell = shadowRoot.querySelector('.ksd-shell');
  const queryInput = shadowRoot.querySelector('[data-role="query-input"]');
  const contentEl = shadowRoot.querySelector('[data-role="content"]');
  const authBanner = shadowRoot.querySelector('[data-role="auth-banner"]');
  const statusEl = shadowRoot.querySelector('[data-role="status"]');
  const userEl = shadowRoot.querySelector('[data-role="user"]');

  async function updateAuthSummary() {
    const auth = await getAuthStatus();
    const settings = await getSettings();
    if (!settings.backendUrl) {
      authBanner.textContent = 'Set a backend URL in the popup before searching.';
    } else if (!auth.isAuthenticated && settings.authClientId) {
      authBanner.textContent = 'Sign in to search tenant-protected knowledge bases.';
    } else {
      authBanner.textContent = '';
    }
    userEl.textContent = auth.session?.user?.email || auth.session?.user?.name || '';
  }

  async function runSearch(query, source = 'drawer') {
    const settings = await getSettings();
    statusEl.innerHTML = buildStatusBadge('Searching', 'info');
    try {
      const filters = {};
      if (settings.defaultTeam) filters.team_owner = settings.defaultTeam;
      if (settings.defaultCategory) filters.doc_category = settings.defaultCategory;
      const result = await search(query, filters);
      renderResult(contentEl, result);
      statusEl.innerHTML = buildStatusBadge(`Updated ${formatTimestamp(Date.now())}`, 'success');
      await addRecentSearch({ query, source, answer: truncate(result.answer, 120) });
    } catch (error) {
      contentEl.innerHTML = `<div class="ksd-card">${formatSearchError(error)}</div>`;
      statusEl.innerHTML = buildStatusBadge('Search failed', 'danger');
    }
  }

  shadowRoot.querySelector('[data-role="search-form"]').addEventListener('submit', async (event) => {
    event.preventDefault();
    const query = queryInput.value.trim();
    if (!query) return;
    await sendRuntimeMessage(MESSAGE_TYPES.SET_SEARCH_CONTEXT, { query, source: 'drawer-manual' });
    await runSearch(query, 'drawer-manual');
  });

  shadowRoot.querySelector('[data-action="sign-in"]').addEventListener('click', async () => {
    statusEl.innerHTML = buildStatusBadge('Signing in', 'info');
    const response = await sendRuntimeMessage(MESSAGE_TYPES.AUTH_SIGN_IN, {});
    if (response?.ok === false) {
      contentEl.innerHTML = `<div class="ksd-card">${response.error}</div>`;
      statusEl.innerHTML = buildStatusBadge('Sign-in failed', 'danger');
      return;
    }
    await updateAuthSummary();
    statusEl.innerHTML = buildStatusBadge('Signed in', 'success');
  });

  shadowRoot.querySelector('[data-action="close"]').addEventListener('click', () => {
    shell.style.display = 'none';
  });

  return {
    async open(payload = {}) {
      shell.style.display = 'flex';
      await updateAuthSummary();
      if (payload.query) {
        queryInput.value = payload.query;
        await runSearch(payload.query, payload.source || 'selection');
      }
    },
    close() {
      shell.style.display = 'none';
    },
  };
}
