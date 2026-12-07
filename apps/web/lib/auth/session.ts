// Calls to the API's auth endpoints. The client is passed in so tests can use a fake fetch.
import type { ApiClient } from "../api/client.ts";
import type { TokenResponse } from "./tokens.ts";

export type LoginResult = { ok: true; tokens: TokenResponse } | { ok: false; error: string };

export async function loginWithPassword(
  client: ApiClient,
  email: string,
  password: string,
): Promise<LoginResult> {
  try {
    const { data, response } = await client.POST("/auth/login", { body: { email, password } });
    if (data) return { ok: true, tokens: data };
    if (response.status === 401) return { ok: false, error: "Incorrect email or password." };
    if (response.status === 422) return { ok: false, error: "Enter a valid email and password." };
    return { ok: false, error: `Login failed (HTTP ${response.status}).` };
  } catch {
    return { ok: false, error: "The API is unreachable. Is it running?" };
  }
}

/** New token pair for a refresh token, or null when it was rejected or the API is down. */
export async function refreshSession(
  client: ApiClient,
  refreshToken: string,
): Promise<TokenResponse | null> {
  try {
    const { data } = await client.POST("/auth/refresh", { body: { refresh_token: refreshToken } });
    return data ?? null;
  } catch {
    return null;
  }
}
