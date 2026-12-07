import createClient, { type Client } from "openapi-fetch";

import { getApiBaseUrl } from "../api-url.ts";
import type { components, paths } from "./schema.ts";

export type ApiClient = Client<paths>;
export type Schemas = components["schemas"];

interface ApiClientOptions {
  accessToken?: string;
  baseUrl?: string;
  /** Injected in tests; defaults to the global fetch. */
  fetch?: typeof fetch;
}

/**
 * Typed API client: paths, params and response bodies all come from the generated OpenAPI types,
 * so `client.GET("/auth/me")` is checked by the compiler against the real API contract.
 */
export function createApiClient({ accessToken, baseUrl, fetch }: ApiClientOptions = {}): ApiClient {
  return createClient<paths>({
    baseUrl: baseUrl ?? getApiBaseUrl(),
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : undefined,
    fetch,
    cache: "no-store", // per-user data: never let Next.js cache API responses
  });
}
