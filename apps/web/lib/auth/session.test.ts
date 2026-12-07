import assert from "node:assert/strict";
import { test } from "node:test";

import { createApiClient } from "../api/client.ts";
import { loginWithPassword, refreshSession } from "./session.ts";

const TOKENS = { access_token: "a", refresh_token: "r", token_type: "bearer", expires_in: 900 };

/** A fake fetch that records requests and answers with a fixed status/body. */
function fakeApi(status: number, body: unknown) {
  const requests: Request[] = [];
  const fetch = async (input: RequestInfo | URL): Promise<Response> => {
    requests.push(input as Request);
    return Response.json(body, { status });
  };
  return { client: createApiClient({ baseUrl: "http://api.test", fetch }), requests };
}

test("login posts credentials and returns the token pair", async () => {
  const { client, requests } = fakeApi(200, TOKENS);
  const result = await loginWithPassword(client, "a@b.co", "secret123");
  assert.deepEqual(result, { ok: true, tokens: TOKENS });
  assert.equal(requests[0].url, "http://api.test/auth/login");
  assert.deepEqual(await requests[0].json(), { email: "a@b.co", password: "secret123" });
});

test("login maps 401 to a friendly error", async () => {
  const { client } = fakeApi(401, { detail: "Incorrect email or password" });
  assert.deepEqual(await loginWithPassword(client, "a@b.co", "bad"), {
    ok: false,
    error: "Incorrect email or password.",
  });
});

test("login reports an unreachable API", async () => {
  const fetch = async (): Promise<Response> => {
    throw new TypeError("fetch failed");
  };
  const client = createApiClient({ baseUrl: "http://api.test", fetch });
  const result = await loginWithPassword(client, "a@b.co", "x");
  assert.equal(result.ok, false);
});

test("refresh returns new tokens, or null when rejected", async () => {
  const ok = fakeApi(200, TOKENS);
  assert.deepEqual(await refreshSession(ok.client, "old-refresh"), TOKENS);
  assert.deepEqual(await ok.requests[0].json(), { refresh_token: "old-refresh" });

  const rejected = fakeApi(401, { detail: "Invalid or expired refresh token" });
  assert.equal(await refreshSession(rejected.client, "expired"), null);
});
