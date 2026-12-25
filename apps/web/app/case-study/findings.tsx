// One block per question the study asked: the question, its answer in words, then the comparisons behind it.
import {
  answerText,
  checksText,
  differenceDomain,
  formatRange,
  formatValue,
  readComparison,
  type FindingGroup,
  type Reading,
} from "@/lib/case-study.ts";

import { Streak } from "../(app)/runs/measurements.tsx";

const READINGS: Record<Reading, string> = {
  better: "Better",
  worse: "Worse",
  unclear: "Could be chance",
  same: "No difference",
};

export function Findings({ groups }: { groups: FindingGroup[] }) {
  // One scale for every group, so the length of any two streaks on the page can be compared.
  const [min, max] = differenceDomain(
    groups.flatMap(({ rows }) => rows.flatMap(({ score }) => (score ? [score] : []))),
  );
  return groups.map((group) => (
    <section key={group.id} className="finding" aria-labelledby={`finding-${group.id}`}>
      <h3 id={`finding-${group.id}`}>{group.title}</h3>
      <p className="finding-answer">
        {answerText(group.rows)} {checksText(group.rows)}
      </p>
      <GroupTable group={group} min={min} max={max} />
    </section>
  ));
}

function GroupTable({ group, min, max }: { group: FindingGroup; min: number; max: number }) {
  return (
    // Same table as the app's Compare page (.differences), including how it stacks on a phone.
    <table className="table differences" role="table" aria-labelledby={`finding-${group.id}`}>
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            Questions
          </th>
          <th scope="col" role="columnheader" className="num">
            {group.before}
          </th>
          <th scope="col" role="columnheader" className="num">
            {group.after}
          </th>
          <th scope="col" role="columnheader">
            <span className="visually-hidden">Scale</span>
          </th>
          <th scope="col" role="columnheader" className="num">
            Difference
          </th>
          <th scope="col" role="columnheader">
            Reading
          </th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {group.rows.map(({ key, label, score }) => (
          <tr key={key} role="row">
            <th scope="row" role="rowheader">
              {label}
            </th>
            {score ? (
              <>
                <td role="cell" className="num">
                  <span className="cell-label">{group.before} </span>
                  {formatValue("judge_score", score.baseline_mean)}
                </td>
                <td role="cell" className="num">
                  <span className="cell-label">{group.after} </span>
                  {formatValue("judge_score", score.candidate_mean)}
                </td>
                <td role="cell" className="difference-scale">
                  <Streak low={score.ci_low} high={score.ci_high} mean={score.difference} min={min} max={max} />
                  <span className="streak-ends" aria-hidden="true">
                    <span>{formatValue("judge_score", min, true)}</span>
                    <span>0</span>
                    <span>{formatValue("judge_score", max, true)}</span>
                  </span>
                </td>
                <td role="cell" className="num difference-interval">
                  <strong>{formatValue("judge_score", score.difference, true)}</strong>{" "}
                  <span className="muted small">{formatRange("judge_score", score.ci_low, score.ci_high, true)}</span>
                </td>
                <td role="cell" className={score.significant ? undefined : "muted"}>
                  {READINGS[readComparison(score)]}
                </td>
              </>
            ) : (
              <td role="cell" colSpan={5} className="muted finding-missing">
                Not available: one of the runs is missing.
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
