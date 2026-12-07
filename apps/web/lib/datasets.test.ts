import assert from "node:assert/strict";
import { test } from "node:test";

import { createApiClient } from "./api/client.ts";
import { importCsv, parseImportMode } from "./datasets.ts";

function fakeApi(status: number, body: unknown) {
  const requests: Request[] = [];
  const fetch = async (input: RequestInfo | URL): Promise<Response> => {
    requests.push(input as Request);
    return Response.json(body, { status });
  };
  return { client: createApiClient({ baseUrl: "http://api.test", fetch }), requests };
}

const ARGS = { projectId: "p1", datasetId: "d1", csv: "question,expected_answer,category\nQ,A,c\n", mode: "merge" as const, note: "" };

test("posts the raw CSV with mode and default note", async () => {
  const version = { id: "v", dataset_id: "d1", version: 2, note: "CSV import", case_count: 1 };
  const { client, requests } = fakeApi(201, version);
  const result = await importCsv(client, ARGS);
  assert.deepEqual(result, { ok: true, version });
  const url = new URL(requests[0].url);
  assert.equal(url.pathname, "/projects/p1/datasets/d1/import");
  assert.equal(url.searchParams.get("mode"), "merge");
  assert.equal(url.searchParams.get("note"), "CSV import");
  assert.equal(requests[0].headers.get("content-type"), "text/csv");
  assert.equal(await requests[0].text(), ARGS.csv); // not JSON-encoded
});

test("returns row errors from a 422", async () => {
  const { client } = fakeApi(422, {
    detail: { message: "CSV validation failed; nothing was imported", errors: [{ row: 2, field: "category", message: "required" }] },
  });
  assert.deepEqual(await importCsv(client, ARGS), {
    ok: false,
    error: "CSV validation failed; nothing was imported",
    rowErrors: [{ row: 2, field: "category", message: "required" }],
  });
});

test("rejects empty CSV without calling the API", async () => {
  const { client, requests } = fakeApi(201, {});
  const result = await importCsv(client, { ...ARGS, csv: "  \n" });
  assert.equal(result.ok, false);
  assert.equal(requests.length, 0);
});

test("parseImportMode defaults to replace", () => {
  assert.equal(parseImportMode("merge"), "merge");
  assert.equal(parseImportMode("anything"), "replace");
  assert.equal(parseImportMode(null), "replace");
});
