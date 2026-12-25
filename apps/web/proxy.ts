// Runs before every page request (Next.js 16 "proxy", formerly middleware): keeps the session alive.
// - fresh access token: continue
// - stale access token but valid refresh token: get a new pair from the API, set the cookies on
//   the response (browser) AND on the forwarded request (so this very render sees them)
// - otherwise: redirect to /login, remembering where the user wanted to go
import { NextResponse, type NextRequest } from "next/server";

import { createApiClient } from "@/lib/api/client.ts";
import { refreshSession } from "@/lib/auth/session.ts";
import { ACCESS_COOKIE, REFRESH_COOKIE, isFresh, sessionCookies } from "@/lib/auth/tokens.ts";

export async function proxy(request: NextRequest): Promise<NextResponse> {
  const now = Date.now();
  if (isFresh(request.cookies.get(ACCESS_COOKIE)?.value, now)) return NextResponse.next();

  const refreshToken = request.cookies.get(REFRESH_COOKIE)?.value;
  const tokens = isFresh(refreshToken, now)
    ? await refreshSession(createApiClient(), refreshToken as string)
    : null;

  if (tokens) {
    const cookies = sessionCookies(tokens, now);
    for (const cookie of cookies) request.cookies.set(cookie.name, cookie.value);
    const response = NextResponse.next({ request: { headers: request.headers } });
    for (const cookie of cookies) response.cookies.set(cookie.name, cookie.value, cookie.options);
    return response;
  }

  const loginUrl = new URL("/login", request.url);
  loginUrl.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
  const response = NextResponse.redirect(loginUrl);
  response.cookies.delete(ACCESS_COOKIE);
  response.cookies.delete(REFRESH_COOKIE);
  return response;
}

export const config = {
  // Every page except the login page, the public case study, static assets and the tab icons.
  matcher: ["/((?!login|case-study|_next/static|_next/image|favicon.ico|icon.svg|apple-icon.png).*)"],
};
