/**
 * Cognito hosted-UI sign-in with the OAuth authorization-code flow and PKCE, for a public
 * client with no secret. Only the access token is sent to the API; the backend checks
 * token_use, client_id, issuer, signature, expiry and the admins group.
 */

export interface AdminConfig {
  authRequired: boolean;
  publicOverview?: boolean;
  cognitoDomain: string;
  clientId: string;
}

interface StoredTokens {
  accessToken: string;
  refreshToken: string | null;
  expiresAt: number;
}

const TOKENS_KEY = 'onbusiness.admin.tokens';
const PKCE_KEY = 'onbusiness.admin.pkce';
const REFRESH_MARGIN_MS = 60_000;
const SCOPES = 'openid email';

export class AuthError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'AuthError';
  }
}

export function redirectUri(): string {
  return `${window.location.origin}/admin/callback`;
}

export function signedOutUri(): string {
  return `${window.location.origin}/admin/`;
}

function base64Url(bytes: Uint8Array): string {
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function randomString(byteLength: number): string {
  return base64Url(crypto.getRandomValues(new Uint8Array(byteLength)));
}

export async function codeChallenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  return base64Url(new Uint8Array(digest));
}

export async function authorizeUrl(config: AdminConfig): Promise<string> {
  const verifier = randomString(48);
  const state = randomString(24);
  sessionStorage.setItem(PKCE_KEY, JSON.stringify({ verifier, state }));
  const params = new URLSearchParams({
    response_type: 'code',
    client_id: config.clientId,
    redirect_uri: redirectUri(),
    scope: SCOPES,
    state,
    code_challenge: await codeChallenge(verifier),
    code_challenge_method: 'S256',
  });
  return `https://${config.cognitoDomain}/oauth2/authorize?${params.toString()}`;
}

async function tokenRequest(
  config: AdminConfig,
  body: Record<string, string>,
): Promise<StoredTokens> {
  const response = await fetch(`https://${config.cognitoDomain}/oauth2/token`, {
    method: 'POST',
    signal: AbortSignal.timeout(15000),
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ client_id: config.clientId, ...body }).toString(),
  });
  if (!response.ok) throw new AuthError('Sign-in was not accepted. Please sign in again.');
  const data = (await response.json()) as {
    access_token?: string;
    refresh_token?: string;
    expires_in?: number;
  };
  if (!data.access_token) throw new AuthError('Sign-in returned no access token.');
  return {
    accessToken: data.access_token,
    refreshToken: data.refresh_token ?? body.refresh_token ?? null,
    expiresAt: Date.now() + (data.expires_in ?? 3600) * 1000,
  };
}

/** Exchange the callback code. Rejects a missing or mismatched state before any network call. */
export async function completeSignIn(config: AdminConfig, search: string): Promise<void> {
  const params = new URLSearchParams(search);
  const raw = sessionStorage.getItem(PKCE_KEY);
  sessionStorage.removeItem(PKCE_KEY);
  if (params.get('error')) throw new AuthError('Sign-in was cancelled or refused.');
  const code = params.get('code');
  const pkce = raw ? (JSON.parse(raw) as { verifier: string; state: string }) : null;
  if (!code || !pkce || params.get('state') !== pkce.state) {
    throw new AuthError('This sign-in link is not valid. Please sign in again.');
  }
  const tokens = await tokenRequest(config, {
    grant_type: 'authorization_code',
    code,
    redirect_uri: redirectUri(),
    code_verifier: pkce.verifier,
  });
  sessionStorage.setItem(TOKENS_KEY, JSON.stringify(tokens));
}

function storedTokens(): StoredTokens | null {
  const raw = sessionStorage.getItem(TOKENS_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as StoredTokens;
  } catch {
    sessionStorage.removeItem(TOKENS_KEY);
    return null;
  }
}

export function hasSession(): boolean {
  return storedTokens() !== null;
}

let refreshing: Promise<string | null> | null = null;

/** A valid access token, refreshed shortly before expiry, or null when the owner must sign in. */
export async function accessToken(config: AdminConfig): Promise<string | null> {
  const tokens = storedTokens();
  if (!tokens) return null;
  if (tokens.expiresAt - Date.now() > REFRESH_MARGIN_MS) return tokens.accessToken;
  if (!tokens.refreshToken) {
    clearSession();
    return null;
  }
  refreshing ??= tokenRequest(config, {
    grant_type: 'refresh_token',
    refresh_token: tokens.refreshToken,
  })
    .then((next) => {
      // Signing out while a refresh is pending must not revive that session.
      if (storedTokens()?.refreshToken !== tokens.refreshToken) return null;
      sessionStorage.setItem(TOKENS_KEY, JSON.stringify(next));
      return next.accessToken;
    })
    .catch(() => {
      if (storedTokens()?.refreshToken === tokens.refreshToken) clearSession();
      return null;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export function clearSession(): void {
  sessionStorage.removeItem(TOKENS_KEY);
  sessionStorage.removeItem(PKCE_KEY);
}

/** Revoke the refresh token, forget the session and return the hosted-UI logout URL. */
export async function signOut(config: AdminConfig): Promise<string> {
  const tokens = storedTokens();
  clearSession();
  if (tokens?.refreshToken) {
    try {
      await fetch(`https://${config.cognitoDomain}/oauth2/revoke`, {
        method: 'POST',
        signal: AbortSignal.timeout(5000),
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({
          token: tokens.refreshToken,
          client_id: config.clientId,
        }).toString(),
      });
    } catch {
      // The local session is already gone; an unrevoked refresh token still expires.
    }
  }
  const params = new URLSearchParams({ client_id: config.clientId, logout_uri: signedOutUri() });
  return `https://${config.cognitoDomain}/logout?${params.toString()}`;
}
