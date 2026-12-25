// Counts of label pairs. The shade is one neutral ramp for "share of the row", and the outlined diagonal is where
// both agree: position and outline carry the meaning, so nothing depends on telling red from green.
import type { CSSProperties } from "react";

import { rowShare, rowTotal, type Agreement } from "@/lib/calibration.ts";
import { formatCount, humanize } from "@/lib/format.ts";

interface MatrixProps {
  title: string;
  /** Who gave the labels in the rows and in the columns, e.g. "Person said". */
  rows: string;
  columns: string;
  classes: readonly string[];
  agreement: Agreement;
}

export function ConfusionMatrix({ title, rows, columns, classes, agreement }: MatrixProps) {
  return (
    <table className="table matrix">
      <caption>{title}</caption>
      <thead>
        <tr>
          <th rowSpan={2} scope="col" className="matrix-corner">
            {rows}
          </th>
          <th colSpan={classes.length} scope="colgroup" className="matrix-axis">
            {columns}
          </th>
          <th rowSpan={2} scope="col" className="num">
            Total
          </th>
        </tr>
        <tr>
          {classes.map((name) => (
            <th key={name} scope="col" className="num">
              {humanize(name)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {classes.map((rowName, row) => {
          const total = rowTotal(agreement.matrix[row] ?? []);
          return (
            <tr key={rowName}>
              <th scope="row">{humanize(rowName)}</th>
              {classes.map((columnName, column) => {
                const count = agreement.matrix[row]?.[column] ?? 0;
                const share = total > 0 ? rowShare(agreement.matrix, row, column) : 0;
                return (
                  <td
                    key={columnName}
                    className={row === column ? "num matrix-cell matrix-agreed" : "num matrix-cell"}
                    style={{ "--share": share } as CSSProperties}
                  >
                    <span className={count === 0 ? "matrix-count muted" : "matrix-count"}>{formatCount(count)}</span>
                    {count > 0 && <span className="matrix-share">{Math.round(share * 100)}%</span>}
                  </td>
                );
              })}
              <td className="num muted">{formatCount(total)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
