// Pure token/cookie helpers, shared by the proxy (refresh) and the login server action.
import type { Schemas } from "../api/client.ts";

export const ACCESS_COOKIE = "assay_access";
export const REFRESH_COOKIE = "assay_refresh";

/** Refresh a little before expiry so a request never reaches the API with a dying token. */
const EXPIRY_SKEW_SECONDS = 30;

export type TokenResponse = Schemas["TokenResponse"];

export interface CookieOptions {
  httpOnly: true;
  sameSite: "lax";
  secure: boolean;
  path: "/";
  maxAge: number;
}

export interface SessionCookie {
  name: string;
  value: string;
  options: CookieOptions;
}

/** `exp` claim (seconds since epoch) of a JWT, or null if it cannot be read. No signature check:
 * the API verifies tokens; the web only needs to know when to refresh. */
export function tokenExpiry(token: string): number | null {
  const payload = token.split(".")[1];
  if (!payload) return null;
  try {
    const claims: unknown = JSON.parse(Buffer.from(payload, "base64url").toString("utf8"));
    const exp = (claims as { exp?: unknown }).exp;
    return typeof exp === "number" ? exp : null;
  } catch {
    return null;
  }
}

/** True if the token is still valid for at least the skew window. */
export function isFresh(token: string | undefined, nowMs: number): boolean {
  if (!token) return false;
  const exp = tokenExpiry(token);
  return exp !== null && exp - EXPIRY_SKEW_SECONDS > nowMs / 1000;
}

/** httpOnly cookies for a token pair; each cookie lives exactly as long as its token. */
export function sessionCookies(
  tokens: TokenResponse,
  nowMs: number,
  secure: boolean = process.env.NODE_ENV === "production",
): SessionCookie[] {
  const options = (maxAge: number): CookieOptions => ({
    httpOnly: true, // JavaScript in the browser can never read the tokens (XSS can't steal them)
    sameSite: "lax", // not sent on cross-site POSTs: basic CSRF protection
    secure,
    path: "/",
    maxAge: Math.max(0, Math.floor(maxAge)),
  });
  const refreshExp = tokenExpiry(tokens.refresh_token);
  const refreshMaxAge = refreshExp === null ? 0 : refreshExp - nowMs / 1000;
  return [
    { name: ACCESS_COOKIE, value: tokens.access_token, options: options(tokens.expires_in) },
    { name: REFRESH_COOKIE, value: tokens.refresh_token, options: options(refreshMaxAge) },
  ];
}

/** Only same-site relative paths are accepted as post-login targets (no open redirects). */
export function safeNextPath(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) return "/";
  if (value.startsWith("/\\") || value.startsWith("/login")) return "/";
  return value;
}
