import { isCandidateReference } from "@/lib/online-eval.ts";
import type { DatasetCase } from "@/lib/datasets.ts";

import { LongText } from "../../long-text.tsx";
import { CandidateBadge } from "./candidate-badge.tsx";

export function CasesTable({ cases }: { cases: DatasetCase[] }) {
  return (
    <table className="table dataset-cases" role="table" aria-labelledby="cases-title">
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader" className="num case-position">
            #
          </th>
          <th scope="col" role="columnheader">
            Question
          </th>
          <th scope="col" role="columnheader">
            Expected answer
          </th>
          <th scope="col" role="columnheader" className="case-group">
            Category
          </th>
          <th scope="col" role="columnheader" className="case-split">
            Split
          </th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {cases.map((item) => (
          <tr key={item.key} role="row">
            <td role="cell" className="num muted case-position">
              {item.position + 1}
            </td>
            <td role="cell" className="case-ask">
              <LongText text={item.question} label={`question ${item.position + 1}`} />
            </td>
            <td role="cell" className="case-answer">
              <span className="cell-label">Expected answer</span>
              <LongText text={item.expected_answer} label={`expected answer ${item.position + 1}`} />
            </td>
            <td role="cell" className="case-group">
              <span className="truncate" title={item.category} dir="auto">
                {item.category}
              </span>
              {isCandidateReference(item.category) && <CandidateBadge />}
            </td>
            <td role="cell" className="case-split">
              {item.split === "holdout" ? "Holdout" : "Dev"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
