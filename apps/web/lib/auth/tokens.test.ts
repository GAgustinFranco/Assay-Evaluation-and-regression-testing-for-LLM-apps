import assert from "node:assert/strict";
import { test } from "node:test";

import { ACCESS_COOKIE, REFRESH_COOKIE, isFresh, safeNextPath, sessionCookies, tokenExpiry } from "./tokens.ts";

/** Unsigned JWT-shaped token: only the payload matters to the web. */
function fakeJwt(claims: object): string {
  const part = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");
  return `${part({ alg: "HS256" })}.${part(claims)}.signature`;
}

const NOW_MS = 1_800_000_000_000;
const NOW_S = NOW_MS / 1000;

test("tokenExpiry reads exp and rejects malformed tokens", () => {
  assert.equal(tokenExpiry(fakeJwt({ exp: 123 })), 123);
  assert.equal(tokenExpiry(fakeJwt({ sub: "x" })), null);
  assert.equal(tokenExpiry("not-a-jwt"), null);
  assert.equal(tokenExpiry("a.%%%.c"), null);
});

test("isFresh treats tokens close to expiry as stale", () => {
  assert.equal(isFresh(undefined, NOW_MS), false);
  assert.equal(isFresh(fakeJwt({ exp: NOW_S + 600 }), NOW_MS), true);
  assert.equal(isFresh(fakeJwt({ exp: NOW_S + 10 }), NOW_MS), false); // inside the 30 s skew
  assert.equal(isFresh(fakeJwt({ exp: NOW_S - 1 }), NOW_MS), false);
});

test("sessionCookies are httpOnly and live as long as their tokens", () => {
  const tokens = {
    access_token: fakeJwt({ exp: NOW_S + 900 }),
    refresh_token: fakeJwt({ exp: NOW_S + 7 * 86_400 }),
    token_type: "bearer",
    expires_in: 900,
  };
  const [access, refresh] = sessionCookies(tokens, NOW_MS, true);
  assert.equal(access.name, ACCESS_COOKIE);
  assert.equal(access.options.maxAge, 900);
  assert.equal(refresh.name, REFRESH_COOKIE);
  assert.equal(refresh.options.maxAge, 7 * 86_400);
  for (const cookie of [access, refresh]) {
    assert.deepEqual(
      { httpOnly: cookie.options.httpOnly, sameSite: cookie.options.sameSite, secure: cookie.options.secure },
      { httpOnly: true, sameSite: "lax", secure: true },
    );
  }
});

test("safeNextPath only allows same-site relative paths", () => {
  assert.equal(safeNextPath("/runs/42"), "/runs/42");
  assert.equal(safeNextPath(null), "/");
  assert.equal(safeNextPath("https://evil.example"), "/");
  assert.equal(safeNextPath("//evil.example"), "/");
  assert.equal(safeNextPath("/\\evil.example"), "/");
  assert.equal(safeNextPath("/login"), "/");
});
