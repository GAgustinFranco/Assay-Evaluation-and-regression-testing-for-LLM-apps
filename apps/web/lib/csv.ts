// Checks a dataset CSV in the browser, before it is sent: what is in it and which rows need fixing.
// The API stays the authority (app/services/datasets.py has the same rules); this only answers sooner.
import type { RowError } from "./api/errors.ts";

export const REQUIRED_COLUMNS = ["question", "expected_answer", "category"];
const COLUMNS = [...REQUIRED_COLUMNS, "key"];
/** The API's limits, in bytes and characters. */
export const MAX_CSV_BYTES = 5 * 1024 * 1024;
const MAX_SHORT = 100;

export const SAMPLE_CSV = `question,expected_answer,category,key
How long do refunds take?,Refunds arrive within 5 business days.,refunds,refund-time
"Can I change my plan, and when?","Yes. Changes apply from the next billing date.",billing,plan-change
`;

/** CSV records as lists of cells. Quoted cells may hold commas, line breaks and doubled quotes. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  const source = text.replace(/^\uFEFF/, ""); // the invisible mark Excel puts first
  const endRow = () => {
    rows.push([...row, cell]);
    row = [];
    cell = "";
  };
  for (let index = 0; index < source.length; index++) {
    const char = source[index]!;
    if (quoted) {
      if (char !== '"') cell += char;
      else if (source[index + 1] === '"') cell += source[index++];
      else quoted = false;
    } else if (char === '"' && cell === "") quoted = true;
    else if (char === ",") {
      row.push(cell);
      cell = "";
    } else if (char === "\n" || char === "\r") {
      if (char === "\r" && source[index + 1] === "\n") index++;
      endRow();
    } else cell += char;
  }
  if (cell !== "" || row.length > 0) endRow();
  return rows;
}

export interface CsvCheck {
  cases: number;
  categories: number;
  problems: RowError[];
}

const problem = (row: number | null, field: string | null, message: string): RowError => ({ row, field, message });

/** Row numbers are 1-based CSV records, header included, as in the API and in a spreadsheet. */
export function checkCsv(text: string): CsvCheck {
  const [head, ...rows] = parseCsv(text);
  if (!head) return { cases: 0, categories: 0, problems: [problem(null, null, "The CSV is empty.")] };

  const header = head.map((name) => name.trim().toLowerCase());
  const problems = REQUIRED_COLUMNS.filter((name) => !header.includes(name)).map((name) =>
    problem(1, name, "This column is missing."),
  );
  for (const name of header) {
    if (!COLUMNS.includes(name)) problems.push(problem(1, name || null, "This column is not one of the allowed names."));
  }
  if (new Set(header).size !== header.length) problems.push(problem(1, null, "Two columns have the same name."));
  if (problems.length > 0) return { cases: 0, categories: 0, problems };

  let cases = 0;
  const categories = new Set<string>();
  const firstRow = new Map<string, number>();
  rows.forEach((cells, index) => {
    const row = index + 2;
    if (cells.every((cell) => cell.trim() === "")) return; // blank lines are skipped
    cases++;
    if (cells.length !== header.length) {
      const hint = cells.length > header.length ? " Put quotes around text that has commas." : "";
      problems.push(problem(row, null, `This row has ${cells.length} columns instead of ${header.length}.${hint}`));
      return;
    }
    const value = (name: string) => cells[header.indexOf(name)]?.trim() ?? "";
    for (const name of REQUIRED_COLUMNS) {
      if (value(name) === "") problems.push(problem(row, name, "This cell is empty."));
    }
    for (const name of ["category", "key"]) {
      if (value(name).length > MAX_SHORT) problems.push(problem(row, name, `Use ${MAX_SHORT} characters or less.`));
    }
    if (value("category")) categories.add(value("category"));

    // Without a key the API derives one from the question, ignoring case and spacing.
    const question = value("question").toLowerCase().split(/\s+/).join(" ");
    const id = value("key") ? `key ${value("key")}` : question && `question ${question}`;
    if (!id) return;
    const first = firstRow.get(id);
    if (first === undefined) firstRow.set(id, row);
    else {
      const field = value("key") ? "key" : "question";
      problems.push(problem(row, field, `Row ${first} has the same ${field}.`));
    }
  });
  if (cases === 0) problems.push(problem(null, null, "The CSV has a header but no rows."));
  return { cases, categories: categories.size, problems };
}

/** The text of a chosen file, or why it can't be used. `fatal` rejects other encodings instead of garbling them. */
export function decodeCsv(bytes: Uint8Array): { ok: true; text: string } | { ok: false; error: string } {
  if (bytes.length === 0) return { ok: false, error: "The selected file is empty." };
  if (bytes.length > MAX_CSV_BYTES) return { ok: false, error: "The selected file must be 5 MB or smaller." };
  try {
    return { ok: true, text: new TextDecoder("utf-8", { fatal: true }).decode(bytes) };
  } catch {
    return { ok: false, error: "The selected file is not UTF-8. In Excel, save it as “CSV UTF-8”." };
  }
}
