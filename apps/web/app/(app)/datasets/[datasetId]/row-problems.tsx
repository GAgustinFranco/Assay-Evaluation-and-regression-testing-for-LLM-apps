// The CSV rows to fix, found by the browser's check or sent back by the API.
import type { RowError } from "@/lib/api/errors.ts";
import { formatCount } from "@/lib/format.ts";

const SHOWN = 50;

export function RowProblems({ problems }: { problems: RowError[] }) {
  return (
    <>
      <table className="table problems-table">
        <thead>
          <tr>
            <th scope="col" className="num">
              Row
            </th>
            <th scope="col">Column</th>
            <th scope="col">What to fix</th>
          </tr>
        </thead>
        <tbody>
          {problems.slice(0, SHOWN).map((problem, index) => (
            <tr key={index}>
              <td className="num">{problem.row ?? "All"}</td>
              <td className="problem-field">{problem.field ?? <span className="muted">Whole row</span>}</td>
              <td>{problem.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {problems.length > SHOWN && (
        <p className="muted small">
          {formatCount(problems.length - SHOWN)} more not listed. Fix these first: the rest often have the same cause.
        </p>
      )}
    </>
  );
}
