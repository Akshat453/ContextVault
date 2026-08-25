import { now } from '../shared/utils.js';

function encodeBase64Url(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

export async function createPkcePair() {
  const verifierBytes = crypto.getRandomValues(new Uint8Array(32));
  const verifier = encodeBase64Url(verifierBytes);
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  return {
    verifier,
    challenge: encodeBase64Url(digest),
  };
}

export async function discoverAuthConfiguration(discoveryUrl) {
  if (!discoveryUrl) throw new Error('Configure an OIDC discovery URL in extension settings.');
  const response = await fetch(discoveryUrl);
  if (!response.ok) throw new Error('Failed to load OIDC discovery document.');
  return response.json();
}

export function buildAuthorizationUrl({ authorizationEndpoint, clientId, redirectUri, scope, codeChallenge, state, audience }) {
  const url = new URL(authorizationEndpoint);
  url.searchParams.set('client_id', clientId);
  url.searchParams.set('redirect_uri', redirectUri);
  url.searchParams.set('response_type', 'code');
  url.searchParams.set('scope', scope);
  url.searchParams.set('code_challenge_method', 'S256');
  url.searchParams.set('code_challenge', codeChallenge);
  url.searchParams.set('state', state);
  if (audience) url.searchParams.set('audience', audience);
  return url.toString();
}

export async function exchangeCodeForTokens({ tokenEndpoint, clientId, code, codeVerifier, redirectUri }) {
  const body = new URLSearchParams({
    grant_type: 'authorization_code',
    client_id: clientId,
    code,
    code_verifier: codeVerifier,
    redirect_uri: redirectUri,
  });

  const response = await fetch(tokenEndpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error_description || payload.error || 'Failed to exchange the auth code for tokens.');
  }
  return normalizeTokenResponse(payload);
}

export async function refreshTokens({ tokenEndpoint, clientId, refreshToken }) {
  const body = new URLSearchParams({
    grant_type: 'refresh_token',
    client_id: clientId,
    refresh_token: refreshToken,
  });
  const response = await fetch(tokenEndpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error_description || payload.error || 'Failed to refresh the session.');
  }
  return normalizeTokenResponse(payload);
}

export function normalizeTokenResponse(payload) {
  const expiresInMs = Number(payload.expires_in || 0) * 1000;
  return {
    accessToken: payload.access_token || '',
    refreshToken: payload.refresh_token || '',
    idToken: payload.id_token || '',
    expiresAt: expiresInMs ? now() + expiresInMs : 0,
    raw: payload,
  };
}
