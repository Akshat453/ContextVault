import { DEFAULT_SESSION, REFRESH_SKEW_MS } from '../shared/constants.js';
import { decodeJwtPayload, now } from '../shared/utils.js';
import { getSettings } from '../storage/settings-store.js';
import { tokenStore } from './token-store.js';
import { buildAuthorizationUrl, createPkcePair, discoverAuthConfiguration, exchangeCodeForTokens, refreshTokens } from './oauth.js';
import { fetchProfile } from '../api/profile.js';

let discoveryCache = null;

async function getDiscovery() {
  const settings = await getSettings();
  if (!discoveryCache || discoveryCache.discoveryUrl !== settings.authDiscoveryUrl) {
    discoveryCache = {
      discoveryUrl: settings.authDiscoveryUrl,
      document: await discoverAuthConfiguration(settings.authDiscoveryUrl),
    };
  }
  return discoveryCache.document;
}

function deriveSessionFromClaims(tokenPayload, currentSession) {
  const orgs = tokenPayload?.organizations || tokenPayload?.orgs || currentSession.orgs || [];
  return {
    user: tokenPayload
      ? {
          id: tokenPayload.sub,
          email: tokenPayload.email || '',
          name: tokenPayload.name || tokenPayload.preferred_username || tokenPayload.email || 'Signed-in user',
          roles: tokenPayload.roles || [],
        }
      : currentSession.user,
    orgs,
    activeOrgId: currentSession.activeOrgId || tokenPayload?.organization_id || tokenPayload?.org_id || '',
  };
}

export async function signIn() {
  const settings = await getSettings();
  if (!settings.authClientId) {
    throw new Error('Configure an OIDC client ID in extension settings before signing in.');
  }

  const discovery = await getDiscovery();
  const { verifier, challenge } = await createPkcePair();
  const state = crypto.randomUUID();
  const redirectUri = chrome.identity.getRedirectURL('oidc');
  const authUrl = buildAuthorizationUrl({
    authorizationEndpoint: discovery.authorization_endpoint,
    clientId: settings.authClientId,
    redirectUri,
    scope: settings.authScopes,
    codeChallenge: challenge,
    state,
    audience: settings.authAudience,
  });

  const callbackUrl = await chrome.identity.launchWebAuthFlow({
    url: authUrl,
    interactive: true,
  });

  const parsed = new URL(callbackUrl);
  const returnedState = parsed.searchParams.get('state');
  if (returnedState !== state) {
    throw new Error('The authentication state did not match. Please try again.');
  }

  const code = parsed.searchParams.get('code');
  if (!code) {
    throw new Error('The identity provider did not return an authorization code.');
  }

  const tokenResponse = await exchangeCodeForTokens({
    tokenEndpoint: discovery.token_endpoint,
    clientId: settings.authClientId,
    code,
    codeVerifier: verifier,
    redirectUri,
  });

  const claims = decodeJwtPayload(tokenResponse.idToken || tokenResponse.accessToken);
  const currentSession = await tokenStore.getSession();
  const derived = deriveSessionFromClaims(claims, currentSession);
  const profile = await fetchProfile().catch(() => null);

  const session = await tokenStore.saveSession({
    ...DEFAULT_SESSION,
    accessToken: tokenResponse.accessToken,
    refreshToken: tokenResponse.refreshToken,
    expiresAt: tokenResponse.expiresAt,
    user: profile?.user || derived.user,
    orgs: profile?.organizations || derived.orgs,
    activeOrgId: profile?.active_org_id || derived.activeOrgId || settings.activeOrgId || '',
    lastAuthenticatedAt: now(),
  });
  return session;
}

export async function ensureFreshAccessToken({ forceRefresh = false } = {}) {
  const session = await tokenStore.getSession();
  const shouldRefresh =
    forceRefresh ||
    (session.refreshToken && session.expiresAt && session.expiresAt <= now() + REFRESH_SKEW_MS);

  if (!shouldRefresh || !session.refreshToken) {
    return session;
  }

  const settings = await getSettings();
  const discovery = await getDiscovery();
  const tokenResponse = await refreshTokens({
    tokenEndpoint: discovery.token_endpoint,
    clientId: settings.authClientId,
    refreshToken: session.refreshToken,
  });

  const claims = decodeJwtPayload(tokenResponse.idToken || tokenResponse.accessToken);
  const derived = deriveSessionFromClaims(claims, session);
  return tokenStore.saveSession({
    ...session,
    accessToken: tokenResponse.accessToken || session.accessToken,
    refreshToken: tokenResponse.refreshToken || session.refreshToken,
    expiresAt: tokenResponse.expiresAt || session.expiresAt,
    user: derived.user || session.user,
    orgs: derived.orgs || session.orgs,
    activeOrgId: session.activeOrgId || derived.activeOrgId,
  });
}

export async function signOut() {
  await tokenStore.clearSession();
  return DEFAULT_SESSION;
}

export async function getAuthStatus() {
  const session = await tokenStore.getSession();
  return {
    isAuthenticated: Boolean(session.accessToken || session.refreshToken),
    session,
  };
}
