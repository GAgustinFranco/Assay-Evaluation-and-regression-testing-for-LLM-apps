import assert from "node:assert/strict";
import { test } from "node:test";

import { createApiClient } from "./api/client.ts";
import { isCandidateReference, parseSampleForm, sampleSummary, sampleTraces, utcDay, type SampleOut } from "./online-eval.ts";

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

const RESULT: SampleOut = {
  eligible: 120,
  sampled_trace_ids: ["t1", "t2"],
  skipped_existing: 3,
  skipped_duplicates: 1,
  skipped_blank: 0,
  cases: [
    { question: "Q1?", expected_answer: "A1", category: "production", key: null },
    { question: "Q2?", expected_answer: "A2", category: "production", key: null },
  ],
  version: null,
};

test("defaults to a 20-case dry run with no filters", () => {
  assert.deepEqual(parseSampleForm(form({ collection_id: "c1" })), {
    ok: true,
    body: {
      collection_id: "c1",
      size: 20,
      seed: 0,
      since: null,
      until: null,
      grounded: null,
      route: null,
      category: "production",
      dry_run: true,
    },
  });
});

test("maps filters, an inclusive UTC date window and the create intent", () => {
  const parsed = parseSampleForm(
    form({
      collection_id: "c1",
      size: "5",
      seed: "42",
      since: "2026-12-01",
      until: "2026-12-01",
      grounded: "false",
      route: "direct",
      intent: "create",
    }),
  );
  assert.ok(parsed.ok);
  assert.equal(parsed.body.since, "2026-12-01T00:00:00.000Z");
  assert.equal(parsed.body.until, "2026-12-02T00:00:00.000Z"); // the whole day 1 is included
  assert.equal(parsed.body.grounded, false);
  assert.equal(parsed.body.route, "direct");
  assert.equal(parsed.body.dry_run, false);
  assert.equal(parsed.body.size, 5);
  assert.equal(parsed.body.seed, 42);
});

test("rejects bad input before calling the API", () => {
  const error = (fields: Record<string, string>) => {
    const parsed = parseSampleForm(form({ collection_id: "c1", ...fields }));
    return parsed.ok ? null : parsed.error;
  };
  assert.equal(parseSampleForm(form({})).ok, false);
  assert.match(error({ size: "0" }) ?? "", /between 1 and 500/);
  assert.match(error({ size: "2.5" }) ?? "", /whole number/);
  assert.match(error({ seed: "abc" }) ?? "", /Seed/);
  assert.match(error({ since: "2026-02-31" }) ?? "", /valid/);
  assert.match(error({ since: "2026-12-03", until: "2026-12-02" }) ?? "", /not be before/);
  const wrongSize = parseSampleForm(form({ collection_id: "c1", size: "0" }));
  assert.equal(wrongSize.ok ? null : wrongSize.field, "size"); // so the message goes next to it
  assert.equal(utcDay("2026-02-28"), Date.UTC(2026, 1, 28));
});

test("posts the request and returns API errors as messages", async () => {
  const requests: Request[] = [];
  let reply = Response.json(RESULT);
  const client = createApiClient({
    baseUrl: "http://api.test",
    fetch: async (input) => {
      requests.push(input as Request);
      return reply;
    },
  });
  const parsed = parseSampleForm(form({ collection_id: "c1" }));
  assert.ok(parsed.ok);
  const args = { projectId: "p1", datasetId: "d1", body: parsed.body };
  assert.deepEqual(await sampleTraces(client, args), { ok: true, result: RESULT });
  assert.equal(new URL(requests[0].url).pathname, "/projects/p1/datasets/d1/sample-traces");
  assert.equal((await requests[0].json()).dry_run, true);

  reply = Response.json({ detail: "Collection not found" }, { status: 404 });
  assert.deepEqual(await sampleTraces(client, args), { ok: false, error: "Collection not found" });
});

test("summaries cover preview, created version, nothing new and no traces", () => {
  assert.match(sampleSummary(RESULT), /^Preview: 2 new cases from 120 eligible traces\. Skipped 3 already in the dataset, 1 repeated\. Nothing/);
  const version = { version: 4 } as NonNullable<SampleOut["version"]>;
  assert.match(sampleSummary({ ...RESULT, version }), /^Created version 4: 2 new cases/);
  assert.match(sampleSummary({ ...RESULT, cases: [] }), /^Nothing new to add/);
  assert.equal(sampleSummary({ ...RESULT, eligible: 0, cases: [] }), "No stored traces match these filters.");
  assert.ok(isCandidateReference("production") && !isCandidateReference("kb"));
});
