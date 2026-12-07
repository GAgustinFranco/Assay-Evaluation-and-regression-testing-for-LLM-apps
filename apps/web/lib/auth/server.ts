// Server-only helpers (they read request cookies through next/headers).
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import { createApiClient, type ApiClient, type Schemas } from "../api/client.ts";
import { ACCESS_COOKIE } from "./tokens.ts";

/** API client authenticated as the current user (the token comes from the httpOnly cookie). */
export async function getServerApiClient(): Promise<ApiClient> {
  const store = await cookies();
  return createApiClient({ accessToken: store.get(ACCESS_COOKIE)?.value });
}

/**
 * The signed-in user, or a redirect to /login. `cache` dedupes it within one render, so the
 * layout and a page can both call it while the API sees a single /auth/me request.
 */
export const getCurrentUser = cache(async (): Promise<Schemas["MeResponse"]> => {
  const client = await getServerApiClient();
  const { data } = await client.GET("/auth/me");
  if (!data) redirect("/login");
  return data;
});
