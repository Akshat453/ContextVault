# Chrome Extension Implementation Document

## Overview
This document describes the Chrome Extension that was added to the Internal Engineering Knowledge Search Platform. The extension is a Manifest V3 client that lets employees search their company knowledge base from any webpage using a popup or an in-page side drawer.

The implementation was designed to integrate with the existing Django + DRF RAG backend without duplicating the web app. It focuses on:
- contextual search from selected text
- a reusable popup search surface
- a primary in-page side drawer
- centralized backend communication
- OIDC/OAuth2 + PKCE client-side authentication scaffolding
- shared settings, session, and recent-search storage

## Architecture

### High-level structure
The extension is organized into these subsystems:
- `popup/`
  - manual search, settings, recent searches, auth status
- `drawer/`
  - primary contextual search interface injected into webpages
- `content/`
  - text-selection detection and drawer bootstrap
- `background/`
  - service worker orchestration, context menu, shortcuts, message routing
- `api/`
  - backend communication and retry logic
- `auth/`
  - OIDC discovery, PKCE helpers, token lifecycle, sign-in/sign-out
- `storage/`
  - settings, session, and recent-search persistence
- `messaging/`
  - cross-surface message contracts and router
- `shared/`
  - constants, utility helpers, UI label helpers, error normalization

### Runtime behavior
1. The content script is injected on normal webpages.
2. When the user selects text, a small `Search KB` tooltip appears.
3. Clicking the tooltip stores the selection context and opens the side drawer.
4. The side drawer runs a search against the configured Django backend.
5. The popup can also run manual searches, manage settings, show recent searches, and trigger sign-in.
6. The background service worker coordinates context-menu search, keyboard shortcuts, and auth actions.

## Authentication Flow

### Intended auth model
The extension does not use API keys. It is wired for:
- OAuth2 / OpenID Connect
- Authorization Code Flow with PKCE
- JWT access tokens
- refresh tokens

### Sign-in flow
1. User opens the popup or drawer and clicks `Sign In`.
2. The popup or drawer sends `AUTH_SIGN_IN` to the background worker.
3. The background worker calls `auth-manager.js`.
4. `auth-manager.js`:
   - loads extension settings
   - fetches the OIDC discovery document
   - generates PKCE verifier/challenge
   - builds the authorization URL
   - launches `chrome.identity.launchWebAuthFlow(...)`
5. On callback, the auth code is exchanged at the token endpoint.
6. The returned access token, refresh token, expiry, and decoded claims are saved to local session storage.
7. If the configured profile endpoint exists, the extension attempts to fetch richer user/org context.

### Refresh flow
- Before authenticated API calls, the API client asks `ensureFreshAccessToken()`.
- If the token is close to expiry, the refresh-token flow runs.
- On `401`, the API client forces one refresh and retries the request once.
- If refresh fails, the session is cleared and the user must sign in again.

### Logout flow
- `Sign Out` clears the stored session and returns the popup/drawer to a signed-out state.

### Storage decisions
- `chrome.storage.sync`
  - non-secret settings only
- `chrome.storage.local`
  - session data
  - refresh token
  - recent searches
- in-memory cache
  - not heavily used yet, but the session layer is structured so it can be expanded later

## Extension Surfaces

### Popup
Location:
- `extension/popup/popup.html`
- `extension/popup/popup.js`
- `extension/popup/popup.css`

Responsibilities:
- manual search
- auth state
- settings editor
- connection testing
- recent searches
- open the drawer on the current tab

### Side drawer
Location:
- `extension/drawer/drawer.js`
- `extension/drawer/drawer-template.js`
- `extension/drawer/drawer.css`

Responsibilities:
- primary search interface on the current page
- render answer, sources, and status
- prompt sign-in when required
- preserve context around selected text

### Content script
Location:
- `extension/content/content.js`
- `extension/content/selection.js`

Responsibilities:
- detect text selection
- position and auto-hide the tooltip
- maintain selection context
- bootstrap the drawer

### Background service worker
Location:
- `extension/background/background.js`

Responsibilities:
- register the context menu
- handle keyboard shortcuts
- persist the latest cross-surface search context
- broker auth actions
- forward drawer-open messages to the active tab

## Storage and Messaging

### Storage keys
Defined in:
- `extension/shared/constants.js`

Used stores:
- `ks_settings`
- `ks_session`
- `ks_recent_searches`

### Settings model
Stored in sync storage:
- backend URL
- OIDC discovery URL
- OIDC client ID
- OIDC audience
- OIDC scopes
- profile endpoint path
- search/health/document endpoint paths
- default team/category filters
- preferred org label
- preferred surface

### Message contracts
Defined in:
- `extension/shared/constants.js`
- `extension/messaging/messages.js`

Main messages:
- `SET_SEARCH_CONTEXT`
- `GET_SEARCH_CONTEXT`
- `OPEN_DRAWER`
- `AUTH_SIGN_IN`
- `AUTH_SIGN_OUT`
- `AUTH_STATUS`

### Message flow examples
Selected text search:
1. content script captures selection
2. content script stores context via `SET_SEARCH_CONTEXT`
3. content script asks background to `OPEN_DRAWER`
4. background forwards `OPEN_DRAWER` to the active tab
5. drawer opens and performs the search

Popup sign-in:
1. popup sends `AUTH_SIGN_IN`
2. background triggers auth manager
3. background returns updated session state
4. popup refreshes auth status UI

## Backend Integration

### Current backend endpoints used
- `/api/search/`
- `/api/health/`
- `/api/documents/`
- `/api/documents/upload/`

These paths are configurable through settings so the extension can adapt to backend changes or tenant-specific routing.

### API client behavior
Main file:
- `extension/api/client.js`

Features:
- joins backend base URL with configured paths
- injects `Authorization: Bearer ...` when authenticated
- injects `X-Organization-Id` when available
- refreshes session before protected requests
- retries once after a `401`
- normalizes request errors

### Connection testing
The popup’s `Test Connection` button calls the configured health endpoint and renders success or failure inline.

### Offline behavior
The extension does not do offline search.
It:
- detects offline state before requests
- shows clear connection errors
- preserves recent searches so the user still has some context

## Files Changed

### New root-level files
- `EXTENSION_IMPLEMENTATION_DOCUMENT.md`

### Updated root-level files
- `.gitignore`
  - added `extension-dist/`
- `package.json`
  - added `build:extension`
  - updated root install flow to include the extension package

### New extension package
- `extension/manifest.json`
- `extension/package.json`
- `extension/scripts/build.mjs`
- `extension/scripts/check.mjs`
- `extension/shared/constants.js`
- `extension/shared/utils.js`
- `extension/shared/errors.js`
- `extension/shared/ui-state.js`
- `extension/storage/settings-store.js`
- `extension/storage/session-store.js`
- `extension/storage/recent-searches.js`
- `extension/messaging/messages.js`
- `extension/messaging/router.js`
- `extension/api/client.js`
- `extension/api/search.js`
- `extension/api/health.js`
- `extension/api/profile.js`
- `extension/auth/token-store.js`
- `extension/auth/oauth.js`
- `extension/auth/auth-manager.js`
- `extension/auth/callback.html`
- `extension/auth/callback.js`
- `extension/background/background.js`
- `extension/content/content.js`
- `extension/content/selection.js`
- `extension/drawer/drawer.js`
- `extension/drawer/drawer-template.js`
- `extension/drawer/drawer.css`
- `extension/popup/popup.html`
- `extension/popup/popup.js`
- `extension/popup/popup.css`
- `extension/assets/icons/icon.svg`
- `extension/assets/icons/icon-16.png`
- `extension/assets/icons/icon-48.png`
- `extension/assets/icons/icon-128.png`

## Manifest Permissions

### Included permissions
- `activeTab`
  - needed to interact with the current page for drawer and selection flows
- `contextMenus`
  - needed for the “Search Knowledge Base” right-click entry
- `storage`
  - needed for settings, session, and recent searches
- `scripting`
  - included for future injection/coordination flexibility in MV3
- `commands`
  - needed for keyboard shortcuts
- `identity`
  - needed for `chrome.identity.launchWebAuthFlow`
- `alarms`
  - included for future token/session timing hooks

### Host permissions
- `https://*/*`
- `http://*/*`

These were chosen because the extension supports configurable backend URLs. A narrower allowlist is preferable when the backend origin is known ahead of time, but a configurable enterprise client needs dynamic reachability.

### Web-accessible resources
- `drawer/drawer.css`
- `assets/icons/*`

These are exposed so the content-script-mounted drawer can load its stylesheet and icons on arbitrary pages.

## Testing Performed

### Automated checks run
- `npm run build --prefix extension`
- `node ./extension/scripts/check.mjs`

### What those checks verify
- extension files copy into `extension-dist/`
- a zip artifact is produced when the local `zip` command is available
- all extension JavaScript modules parse successfully under Node’s ESM parser

### Manual test scenarios intended
- open popup and confirm search/settings/recent tabs render
- highlight text and confirm tooltip appears
- click tooltip and confirm drawer opens
- use context menu and confirm drawer opens with selected text
- use keyboard shortcuts
- save backend and OIDC settings
- run health-check request
- run manual search
- sign in / sign out once backend auth is available

## Known Limitations
- The current backend in this repo does not yet expose a finished extension-specific auth/bootstrap contract, so the OIDC client is implemented generically and requires real provider/backend values in settings to complete sign-in.
- The icon PNGs are simple generated assets and can be replaced later with branded artwork.
- `AUTH_CALLBACK_PAGE_LOADED` is included for future fallback auth flows, but the default implementation uses `chrome.identity.launchWebAuthFlow`.
- The popup and drawer currently share behavior through modules, but there is still UI duplication that could later be factored into a lightweight shared rendering layer.
- Runtime host permissions are broad because the backend URL is user-configurable.

## Next Steps
- connect the extension to real backend auth/bootstrap endpoints
- add explicit org switcher UI once the backend returns multiple org memberships
- add source-aware citation actions for GitHub vs PDF links in the popup/drawer
- add richer drawer result cards and loading skeletons
- tighten host permission strategy if enterprise rollout uses managed backend allowlists
- replace the placeholder/generated icons with branded assets
