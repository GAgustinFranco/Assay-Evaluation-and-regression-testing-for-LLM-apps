import assert from "node:assert/strict";
import { test } from "node:test";

import {
  filterResults,
  isTerminal,
  parseResultFilter,
  parseRunForm,
  progressSegments,
  resultCategories,
  runProgress,
  type RunFormValues,
  type RunResult,
} from "./runs.ts";

const FORM: RunFormValues = {
  dataset_id: "d1",
  dataset_version: "",
  prompt_id: "p1",
  prompt_version: "",
  model: "",
  temperature: "",
  repetitions: "",
  rubric_id: "",
};

test("terminal statuses stop polling", () => {
  assert.equal(isTerminal("queued"), false);
  assert.equal(isTerminal("running"), false);
  assert.equal(isTerminal("completed"), true);
  assert.equal(isTerminal("cancelled"), true);
});

test("progress counts every repetition and never overshoots 100%", () => {
  const run = { done_cases: 3, failed_cases: 1, total_cases: 4, repetitions: 2 };
  assert.deepEqual(runProgress(run), { stored: 3, failed: 1, expected: 8, percent: 37 });
  assert.equal(runProgress({ ...run, done_cases: 9 }).percent, 100);
  assert.equal(runProgress({ ...run, total_cases: 0 }).percent, 100);
});

test("progress segments split stored results into ok and failed and never overflow", () => {
  const base = { stored: 3, failed: 1, expected: 8, percent: 37 };
  assert.deepEqual(progressSegments(base), { ok: 25, failed: 12.5 });
  assert.deepEqual(progressSegments({ ...base, stored: 12, failed: 2 }), { ok: 75, failed: 25 });
  assert.deepEqual(progressSegments({ ...base, expected: 0 }), { ok: 100, failed: 0 });
  assert.deepEqual(progressSegments({ ...base, stored: 0, failed: 0 }), { ok: 0, failed: 0 });
});

test("run form uses API defaults for empty optional fields", () => {
  assert.deepEqual(parseRunForm(FORM), {
    ok: true,
    body: {
      dataset_id: "d1",
      prompt_id: "p1",
      temperature: 0,
      repetitions: 1,
      target: "llm",
      rag_k: 5,
      rag_max_retries: 2,
    },
  });
  const full = parseRunForm({
    ...FORM,
    dataset_version: "2",
    prompt_version: "3",
    model: "llama3",
    temperature: "0.7",
    repetitions: "5",
    rubric_id: "r1",
  });
  assert.deepEqual(full, {
    ok: true,
    body: {
      dataset_id: "d1",
      prompt_id: "p1",
      dataset_version: 2,
      prompt_version: 3,
      model: "llama3",
      temperature: 0.7,
      repetitions: 5,
      target: "llm",
      rag_k: 5,
      rag_max_retries: 2,
      rubric_id: "r1",
    },
  });
});

test("run form rejects out-of-range values", () => {
  assert.equal(parseRunForm({ ...FORM, dataset_id: "" }).ok, false);
  assert.equal(parseRunForm({ ...FORM, prompt_id: "" }).ok, false);
  assert.equal(parseRunForm({ ...FORM, repetitions: "21" }).ok, false);
  assert.equal(parseRunForm({ ...FORM, repetitions: "1.5" }).ok, false);
  assert.equal(parseRunForm({ ...FORM, temperature: "3" }).ok, false);
  assert.equal(parseRunForm({ ...FORM, dataset_version: "0" }).ok, false);
});

function result(overrides: Partial<RunResult>): RunResult {
  return { status: "completed", category: "general", checks_passed: true, ...overrides } as RunResult;
}

test("results filter by category and status, including failed checks", () => {
  const results = [
    result({ id: "a", category: "math" }),
    result({ id: "b", category: "math", checks_passed: false }),
    result({ id: "c", category: "general", status: "failed", checks_passed: null }),
  ];
  const ids = (filter: Parameters<typeof filterResults>[1]) => filterResults(results, filter).map((r) => r.id);
  assert.deepEqual(ids({ category: null, status: null }), ["a", "b", "c"]);
  assert.deepEqual(ids({ category: "math", status: null }), ["a", "b"]);
  assert.deepEqual(ids({ category: null, status: "failed" }), ["c"]);
  assert.deepEqual(ids({ category: "math", status: "checks_failed" }), ["b"]);
  assert.deepEqual(resultCategories(results), ["general", "math"]);
});

test("result filter ignores unknown statuses and empty values", () => {
  assert.deepEqual(parseResultFilter({ category: "math", status: "completed" }), {
    category: "math",
    status: "completed",
  });
  assert.deepEqual(parseResultFilter({ category: "", status: "bogus" }), { category: null, status: null });
  assert.deepEqual(parseResultFilter({ category: ["x", "y"] }), { category: "x", status: null });
});
