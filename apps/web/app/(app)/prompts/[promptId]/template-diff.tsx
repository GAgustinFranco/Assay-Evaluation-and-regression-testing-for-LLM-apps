// The differences between two versions, line by line, with the words that changed marked inside the line.
import type { DiffPart, DiffRow } from "@/lib/diff.ts";
import { plural } from "@/lib/online-eval.ts";

const SIGN = { context: "", added: "+", removed: "−" };

export function TemplateDiff({ rows, from, to }: { rows: DiffRow[]; from: number; to: number }) {
  return (
    <table className="diff" aria-label={`Changes from v${from} to v${to}`}>
      <thead className="visually-hidden">
        <tr>
          <th scope="col">Line in v{from}</th>
          <th scope="col">Line in v{to}</th>
          <th scope="col">Change</th>
          <th scope="col">Text</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row, index) =>
          row.kind === "skipped" ? (
            <tr key={index} className="diff-skipped">
              <td colSpan={4}>{plural(row.count, "unchanged line")}</td>
            </tr>
          ) : (
            <tr key={index} className={`diff-${row.kind}`}>
              <td className="diff-number">{row.oldLine}</td>
              <td className="diff-number">{row.newLine}</td>
              <td className="diff-sign">
                <span aria-hidden="true">{SIGN[row.kind]}</span>
                {row.kind !== "context" && <span className="visually-hidden">{row.kind}</span>}
              </td>
              <td className="diff-text" dir="auto" translate="no">
                {row.parts.map((part, partIndex) => (
                  <Part key={partIndex} part={part} kind={row.kind} />
                ))}
              </td>
            </tr>
          ),
        )}
      </tbody>
    </table>
  );
}

function Part({ part, kind }: { part: DiffPart; kind: "context" | "added" | "removed" }) {
  if (!part.changed) return part.text;
  return kind === "added" ? <ins>{part.text}</ins> : <del>{part.text}</del>;
}
