import assert from "node:assert/strict";
import { test } from "node:test";

import { getApiBaseUrl } from "./api-url.ts";

test("falls back to localhost when unset or blank", () => {
  assert.equal(getApiBaseUrl({}), "http://localhost:8000");
  assert.equal(getApiBaseUrl({ NEXT_PUBLIC_API_URL: "  " }), "http://localhost:8000");
});

test("strips trailing slashes", () => {
  assert.equal(getApiBaseUrl({ NEXT_PUBLIC_API_URL: "https://api.example.com//" }), "https://api.example.com");
});

test("server-side API_URL wins over the public URL", () => {
  assert.equal(
    getApiBaseUrl({ API_URL: "http://api:8000", NEXT_PUBLIC_API_URL: "http://localhost:8000" }),
    "http://api:8000",
  );
});
