import assert from "node:assert/strict";
import { test } from "node:test";

import {
  agreed,
  buildRetestQueue,
  formatKappa,
  formatPercent,
  kappaBand,
  parseCalibrationQuery,
  rowShare,
  rowTotal,
  selectVersion,
  type Agreement,
  type VersionCalibration,
} from "./calibration.ts";
import type { HumanLabel } from "./review.ts";
import type { RunResult } from "./runs.ts";

const EMPTY: Agreement = { n: 0, percent: null, kappa: null, matrix: [] };

function version(number: number, judged: number): VersionCalibration {
  return {
    rubric_version_id: `v${number}`,
    version: number,
    created_at: "2026-12-07T00:00:00Z",
    judge_vs_human: { ...EMPTY, n: judged },
    retest: EMPTY,
  };
}

test("formats percent and kappa, with a dash when undefined", () => {
  assert.equal(formatPercent(2 / 3), "66.7%");
  assert.equal(formatPercent(null), "—");
  assert.equal(formatKappa(22 / 37), "0.59");
  assert.equal(formatKappa(-0.12), "−0.12");
  assert.equal(formatKappa(undefined), "—");
});

test("reads kappa with the Landis & Koch bands", () => {
  assert.deepEqual([-0.1, 0, 0.1, 0.3, 0.5, 0.7, 0.9, null].map(kappaBand), [
    "worse than chance",
    "no better than chance",
    "slight",
    "fair",
    "moderate",
    "substantial",
    "almost perfect",
    "undefined",
  ]);
});

test("selects the requested version, else the newest one with data", () => {
  const versions = [version(3, 0), version(2, 5), version(1, 9)];
  assert.equal(selectVersion(versions, 1)?.version, 1);
  assert.equal(selectVersion(versions, 7)?.version, 2);
  assert.equal(selectVersion([version(2, 0), version(1, 0)], null)?.version, 2);
  assert.equal(selectVersion([], null), null);
});

test("row share divides by the row total and handles empty rows", () => {
  const matrix = [
    [3, 1, 0],
    [0, 0, 0],
  ];
  assert.equal(rowShare(matrix, 0, 0), 0.75);
  assert.equal(rowShare(matrix, 1, 2), 0);
});

function result(id: string): RunResult {
  return { id } as RunResult;
}

function label(resultId: string, isRetest = false): HumanLabel {
  return { result_id: resultId, is_retest: isRetest } as HumanLabel;
}

test("retest queue samples only first-pass labelled results, seeded and stable", () => {
  const results = ["a", "b", "c", "d", "e"].map(result);
  const labels = [label("a"), label("b"), label("c"), label("d"), label("e", true)];
  const queue = buildRetestQueue(results, labels, 3, "run-1");
  assert.equal(queue.length, 3);
  assert.ok(queue.every((item) => ["a", "b", "c", "d"].includes(item.id)));
  assert.deepEqual(buildRetestQueue([...results].reverse(), labels, 3, "run-1"), queue);
  assert.equal(buildRetestQueue(results, labels, 10, "run-1").length, 4);
  assert.deepEqual(buildRetestQueue(results, [], 3, "run-1"), []);
});

test("parses ?rubric=&version=", () => {
  assert.deepEqual(parseCalibrationQuery({ rubric: "r1", version: "2" }), { rubric: "r1", version: 2 });
  assert.deepEqual(parseCalibrationQuery({ version: "x" }), { rubric: null, version: null });
});

test("agreement is the diagonal, a row total is everything one label got", () => {
  const matrix = [
    [5, 1, 0],
    [2, 3, 1],
    [0, 0, 4],
  ];
  assert.equal(agreed(matrix), 12);
  assert.equal(rowTotal(matrix[1]), 6);
  assert.equal(agreed([]), 0);
});
