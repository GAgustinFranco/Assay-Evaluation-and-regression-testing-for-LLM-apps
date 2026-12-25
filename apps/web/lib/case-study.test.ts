import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  answerText,
  checksText,
  differenceDomain,
  findingGroups,
  formatRange,
  formatValue,
  intervalGeometry,
  judgeCheck,
  parseReport,
  readComparison,
  runNotes,
  storyHolds,
  systemRows,
  type CaseStudyReport,
  type MetricComparison,
} from "./case-study.ts";

test("parseReport accepts schema 1 and rejects missing, broken or foreign files", () => {
  const report = { schema_version: 1, runs: [], comparisons: [], findings: ["x"] };
  assert.deepEqual(parseReport(JSON.stringify(report)), report);
  assert.equal(parseReport(null), null);
  assert.equal(parseReport("{not json"), null);
  assert.equal(parseReport(JSON.stringify({ ...report, schema_version: 2 })), null);
  assert.equal(parseReport(JSON.stringify({ schema_version: 1 })), null);
});

test("values are shown in each metric's unit", () => {
  assert.equal(formatValue("judge_score", 0.6234), "0.62");
  assert.equal(formatValue("judge_score", 0.12, true), "+0.12");
  assert.equal(formatValue("judge_score", -0.12, true), "−0.12");
  assert.equal(formatValue("judge_score", -0.002, true), "0.00"); // no "minus zero"
  assert.equal(formatValue("checks_pass_rate", 0.47, true), "+47 points");
  assert.equal(formatValue("checks_pass_rate", 0.875), "88%");
  assert.equal(formatValue("latency_ms", 1530), "1.53 s");
  assert.equal(formatValue("judge_score", null), "—");
  assert.equal(formatRange("judge_score", -0.05, 0.1, true), "−0.05 to +0.10");
});

test("interval geometry maps values onto the track and marks zero", () => {
  assert.deepEqual(intervalGeometry(0.2, 0.6, 0.4, 0, 1), { left: 20, width: 40, point: 40, zero: null });
  const diff = intervalGeometry(-0.1, 0.3, 0.1, -0.5, 0.5);
  assert.equal(diff.zero, 50);
  assert.ok(Math.abs(diff.left - 40) < 1e-9 && Math.abs(diff.width - 40) < 1e-9);
  // Out-of-domain values are clamped to the track.
  assert.deepEqual(intervalGeometry(-2, 2, 0, 0, 1), { left: 0, width: 100, point: 0, zero: null });
});

test("difference domain is symmetric, tidy and never empty", () => {
  const comparison = (low: number, high: number): MetricComparison => ({
    n_cases: 10,
    baseline_mean: 0,
    candidate_mean: 0,
    difference: (low + high) / 2,
    ci_low: low,
    ci_high: high,
    significant: false,
  });
  assert.deepEqual(differenceDomain([comparison(-0.05, 0.32)]), [-0.4, 0.4]);
  assert.deepEqual(differenceDomain([]), [-0.1, 0.1]);
});

/** The report that is published, so these tests also say whether the page's claim still holds. */
function published(): CaseStudyReport {
  const report = parseReport(readFileSync(new URL("../content/case-study.json", import.meta.url), "utf8"));
  assert.ok(report);
  return report;
}

test("the title's claim is made only when both models show it", () => {
  assert.equal(storyHolds(published()), true);
  assert.equal(storyHolds({ ...published(), offline_demo: true }), false);

  const weaker = published();
  weaker.comparisons.find(({ key }) => key === "rag-b-general")!.metrics.judge_score!.significant = false;
  assert.equal(storyHolds(weaker), false);

  const incomplete = published();
  incomplete.comparisons = incomplete.comparisons.filter(({ key }) => key !== "router-a-rag-kb");
  assert.equal(storyHolds(incomplete), false);
});

test("the main chart needs all three systems", () => {
  assert.deepEqual(
    systemRows(published())?.map((row) => [row.label, row.kb.mean.toFixed(2), row.general.mean.toFixed(2)]),
    [
      ["Model alone", "0.32", "1.00"],
      ["With retrieval", "0.95", "0.33"],
      ["With retrieval and router", "0.95", "1.00"],
    ],
  );
  const report = published();
  report.runs = report.runs.filter(({ key }) => key !== "rag-a-router");
  assert.equal(systemRows(report), null);
});

test("a difference is read from its interval", () => {
  const base = { n_cases: 10, baseline_mean: 0, candidate_mean: 0 };
  assert.equal(readComparison({ ...base, difference: 0.2, ci_low: 0.1, ci_high: 0.3, significant: true }), "better");
  assert.equal(readComparison({ ...base, difference: -0.2, ci_low: -0.3, ci_high: -0.1, significant: true }), "worse");
  assert.equal(readComparison({ ...base, difference: 0.2, ci_low: -0.1, ci_high: 0.5, significant: false }), "unclear");
  assert.equal(readComparison({ ...base, difference: 0, ci_low: 0, ci_high: 0, significant: false }), "same");
  // Printed as "0.00 to 0.00", so it reads the same way.
  assert.equal(
    readComparison({ ...base, difference: -0.002, ci_low: -0.0048, ci_high: 0, significant: false }),
    "same",
  );
});

test("every comparison lands under one question, with an answer in words", () => {
  const { comparisons } = published();
  const groups = findingGroups(comparisons);
  assert.deepEqual(
    groups.map(({ id }) => id),
    ["retrieval", "router", "net", "prompt", "model"],
  );
  assert.equal(groups.flatMap(({ rows }) => rows).length, comparisons.length);
  assert.equal(groups[0]!.rows[1]!.label, "General, model A");
  assert.equal(
    answerText(groups[0]!.rows),
    "Better on company questions (+0.63 and +0.71). Worse on general questions (−0.67).",
  );
  assert.match(answerText(groups[3]!.rows), /^No clear difference \(/);
  assert.equal(checksText(groups[3]!.rows), "The share of answers that pass the format checks rose (+47 and +58 points).");
  assert.equal(checksText(groups[1]!.rows), null);
});

test("an unknown comparison or a missing run does not break the page", () => {
  const [group] = findingGroups([
    { key: "judge-swap", question: "Judge X vs Y", baseline: "a", candidate: "b", subset: "all", metrics: {} },
  ]);
  assert.equal(group!.id, "other");
  assert.equal(group!.rows[0]!.label, "Judge X vs Y");
  assert.match(answerText(group!.rows), /Not measured yet/);
});

test("notes leave out what the comparisons and the calibration already say", () => {
  const notes = runNotes(published());
  assert.equal(notes.length, 5);
  assert.ok(notes.some((note) => note.includes("the router (threshold 0.62)")));
});

test("the judge check is the newest labelled rubric version", () => {
  assert.equal(judgeCheck(published())?.version, 2);
  const report = published();
  for (const version of report.calibration.versions) version.judge_vs_human.n = 0;
  assert.equal(judgeCheck(report), null);
});
