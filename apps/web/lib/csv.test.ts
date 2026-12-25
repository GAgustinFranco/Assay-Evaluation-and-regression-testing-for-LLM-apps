import assert from "node:assert/strict";
import { test } from "node:test";

import { checkCsv, decodeCsv, MAX_CSV_BYTES, parseCsv, SAMPLE_CSV } from "./csv.ts";

const HEADER = "question,expected_answer,category,key\n";

test("quoted cells keep commas, quotes and line breaks", () => {
  assert.deepEqual(parseCsv('\uFEFFa,"b, ""c""\nd"\r\ne,\n'), [
    ["a", 'b, "c"\nd'],
    ["e", ""],
  ]);
});

test("the sample file passes its own check", () => {
  assert.deepEqual(checkCsv(SAMPLE_CSV), { cases: 2, categories: 2, problems: [] });
});

test("missing and unknown columns stop the check at the header", () => {
  const { cases, problems } = checkCsv("question,answer,category\nq,a,c\n");
  assert.equal(cases, 0);
  assert.deepEqual(
    problems.map(({ row, field }) => [row, field]),
    [
      [1, "expected_answer"],
      [1, "answer"],
    ],
  );
});

test("reports empty cells, extra columns and repeated cases with their row", () => {
  const { cases, problems } = checkCsv(`${HEADER}Hi?,,c,\n\nA,b,c,d,e\nhi?  ,x,c,\nQ,x,c,k\nR,x,c,k\n`);
  assert.equal(cases, 5); // the blank line does not count, but keeps its row number
  assert.deepEqual(
    problems.map(({ row, field }) => [row, field]),
    [
      [2, "expected_answer"],
      [4, null],
      [5, "question"],
      [7, "key"],
    ],
  );
});

test("a header alone and an empty text are problems", () => {
  assert.equal(checkCsv(HEADER).problems.length, 1);
  assert.equal(checkCsv("").problems.length, 1);
});

test("rejects empty, oversized and non-UTF-8 files", () => {
  assert.deepEqual(decodeCsv(new TextEncoder().encode("ñ")), { ok: true, text: "ñ" });
  assert.equal(decodeCsv(new Uint8Array()).ok, false);
  assert.equal(decodeCsv(new Uint8Array([0x61, 0xf1, 0x6f])).ok, false); // "año" in Latin-1
  assert.equal(decodeCsv(new Uint8Array(MAX_CSV_BYTES + 1)).ok, false);
});
