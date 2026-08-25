export const STORAGE_KEYS = {
  SETTINGS: 'ks_settings',
  SESSION: 'ks_session',
  RECENT_SEARCHES: 'ks_recent_searches',
  UI_STATE: 'ks_ui_state',
  LAST_SELECTION: 'ks_last_selection',
};

export const DEFAULT_SETTINGS = {
  backendUrl: '',
  authDiscoveryUrl: '',
  authClientId: '',
  authAudience: '',
  authScopes: 'openid profile email offline_access',
  profilePath: '/api/users/me/',
  searchPath: '/api/search/',
  healthPath: '/api/health/',
  documentsPath: '/api/documents/',
  uploadPath: '/api/documents/upload/',
  defaultTeam: '',
  defaultCategory: '',
  activeOrgId: '',
  activeOrgLabel: '',
  preferredSurface: 'drawer',
};

export const DEFAULT_SESSION = {
  accessToken: '',
  refreshToken: '',
  expiresAt: 0,
  user: null,
  orgs: [],
  activeOrgId: '',
  lastAuthenticatedAt: 0,
};

export const DRAWER_ROOT_ID = 'knowledge-search-extension-drawer-root';
export const TOOLTIP_ID = 'knowledge-search-extension-tooltip';
export const CONTEXT_MENU_ID = 'knowledge-search-context-menu';
export const MAX_RECENT_SEARCHES = 10;
export const HEALTH_TIMEOUT_MS = 7000;
export const API_TIMEOUT_MS = 30000;
export const REFRESH_SKEW_MS = 60_000;

export const MESSAGE_TYPES = {
  SELECTION_CHANGED: 'SELECTION_CHANGED',
  OPEN_DRAWER: 'OPEN_DRAWER',
  CLOSE_DRAWER: 'CLOSE_DRAWER',
  RUN_SEARCH: 'RUN_SEARCH',
  GET_SEARCH_CONTEXT: 'GET_SEARCH_CONTEXT',
  SET_SEARCH_CONTEXT: 'SET_SEARCH_CONTEXT',
  SESSION_UPDATED: 'SESSION_UPDATED',
  SETTINGS_UPDATED: 'SETTINGS_UPDATED',
  AUTH_SIGN_IN: 'AUTH_SIGN_IN',
  AUTH_SIGN_OUT: 'AUTH_SIGN_OUT',
  AUTH_STATUS: 'AUTH_STATUS',
};
