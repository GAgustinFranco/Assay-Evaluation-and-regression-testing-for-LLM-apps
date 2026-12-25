"use server";
// Server actions: functions the browser calls through a <form>, executed only on the server.

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { createApiClient } from "@/lib/api/client.ts";
import { loginWithPassword } from "@/lib/auth/session.ts";
import { ACCESS_COOKIE, REFRESH_COOKIE, safeNextPath, sessionCookies } from "@/lib/auth/tokens.ts";

export interface LoginState {
  error: string | null;
  /** What was typed, to fill the form again after an error. The password is never sent back. */
  email: string;
}

export async function login(_previous: LoginState, formData: FormData): Promise<LoginState> {
  const email = String(formData.get("email") ?? "");
  const password = String(formData.get("password") ?? "");
  const result = await loginWithPassword(createApiClient(), email, password);
  if (!result.ok) return { error: result.error, email };

  const store = await cookies();
  for (const cookie of sessionCookies(result.tokens, Date.now())) {
    store.set(cookie.name, cookie.value, cookie.options);
  }
  redirect(safeNextPath(formData.get("next")));
}

/** JWTs are stateless (the API has no revoke endpoint), so logging out = dropping the cookies. */
export async function logout(): Promise<void> {
  const store = await cookies();
  store.delete(ACCESS_COOKIE);
  store.delete(REFRESH_COOKIE);
  redirect("/login");
}
