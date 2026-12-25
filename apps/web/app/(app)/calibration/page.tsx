import Link from "next/link";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import {
  formatKappa,
  formatPercent,
  kappaBand,
  parseCalibrationQuery,
  rowShare,
  selectVersion,
  type Agreement,
} from "@/lib/calibration.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { DEFAULT_SAMPLE_SIZE } from "@/lib/review.ts";
import type { Run } from "@/lib/runs.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";

function runLabel(run: Run): string {
  return `${run.id.slice(0, 8)} · ${run.model} · ${run.status}`;
}

function AgreementCells({ agreement }: { agreement: Agreement }) {
  return (
    <>
      <td>{agreement.n}</td>
      <td>{formatPercent(agreement.percent)}</td>
      <td title={kappaBand(agreement.kappa)}>
        {formatKappa(agreement.kappa)}{" "}
        <span className="muted small">{agreement.n > 0 && kappaBand(agreement.kappa)}</span>
      </td>
    </>
  );
}

interface MatrixProps {
  caption: string;
  rowsLabel: string;
  columnsLabel: string;
  classes: readonly string[];
  agreement: Agreement;
}

/** Counts per (row, column) class; the shading is the share of the row, so off-diagonal mass stands out. */
function ConfusionMatrix({ caption, rowsLabel, columnsLabel, classes, agreement }: MatrixProps) {
  return (
    <table className="table matrix">
      <caption>
        {caption} <span className="muted small">(n = {agreement.n})</span>
      </caption>
      <thead>
        <tr>
          <th scope="col" className="muted small">
            {rowsLabel} ↓ / {columnsLabel} →
          </th>
          {classes.map((name) => (
            <th key={name} scope="col">
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {classes.map((rowName, row) => (
          <tr key={rowName}>
            <th scope="row">{rowName}</th>
            {classes.map((columnName, column) => {
              const share = agreement.n > 0 ? rowShare(agreement.matrix, row, column) : 0;
              return (
                <td
                  key={columnName}
                  className={row === column ? "matrix-cell matrix-diagonal" : "matrix-cell"}
                  style={{ "--share": share } as React.CSSProperties}
                >
                  {agreement.matrix[row]?.[column] ?? 0}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default async function CalibrationPage({ searchParams }: PageProps<"/calibration">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Calibration" />
        <NoProject />
      </>
    );
  }
  const params = parseCalibrationQuery(query);
  const client = await getServerApiClient();
  const project = { project_id: current.id };
  const [{ data: rubrics = [] }, { data: runs = [] }] = await Promise.all([
    client.GET("/projects/{project_id}/rubrics", { params: { path: project } }),
    client.GET("/projects/{project_id}/runs", { params: { path: project } }),
  ]);
  const rubricId = params.rubric ?? rubrics[0]?.id ?? null;

  const header = (
    <>
      <PageHeader
        title="Calibration"
        description="How far the LLM judge can be trusted: its verdicts (scores mapped to correct / partial / incorrect) against blind human labels from the Review queue, per rubric version. Test-retest shows how consistent the humans themselves are, which caps the agreement a judge can reach."
      />
      <div className="columns">
        <form className="inline-form card" method="get">
          <label>
            Rubric{" "}
            <select name="rubric" defaultValue={rubricId ?? ""} required>
              {rubrics.length === 0 && <option value="">No rubrics yet</option>}
              {rubrics.map((rubric) => (
                <option key={rubric.id} value={rubric.id}>
                  {rubric.name} (v{rubric.latest_version})
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="button">
            Show
          </button>
        </form>
        <form className="inline-form card" method="get" action="/review">
          <input type="hidden" name="retest" value="1" />
          <label>
            Retest run{" "}
            <select name="run" required defaultValue="">
              <option value="">Choose a run</option>
              {runs.map((run) => (
                <option key={run.id} value={run.id}>
                  {runLabel(run)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Sample <input type="number" name="size" min={1} max={200} defaultValue={DEFAULT_SAMPLE_SIZE / 2} />
          </label>
          <button type="submit" className="button button-outline">
            Start retest
          </button>
        </form>
      </div>
    </>
  );
  if (!rubricId) return header;

  const { data, error, response } = await client.GET("/projects/{project_id}/rubrics/{rubric_id}/calibration", {
    params: { path: { ...project, rubric_id: rubricId } },
  });
  if (!data) {
    return (
      <>
        {header}
        <p role="alert" className="form-error">
          {apiErrorMessage(response.status, error)}
        </p>
      </>
    );
  }
  const selected = selectVersion(data.versions, params.version);
  const [low, high] = data.judge_bands;

  return (
    <>
      {header}
      <section className="card">
        <h2>History by rubric version</h2>
        <table className="table">
          <thead>
            <tr>
              <th rowSpan={2}>Version</th>
              <th colSpan={3}>Judge vs human</th>
              <th colSpan={3}>Human test-retest</th>
            </tr>
            <tr>
              <th>Pairs</th>
              <th>Agreement</th>
              <th>Cohen&apos;s κ</th>
              <th>Pairs</th>
              <th>Agreement</th>
              <th>Cohen&apos;s κ</th>
            </tr>
          </thead>
          <tbody>
            {data.versions.map((version) => (
              <tr key={version.rubric_version_id} className={version === selected ? "selected" : undefined}>
                <td>
                  <Link href={`/calibration?rubric=${rubricId}&version=${version.version}`}>v{version.version}</Link>{" "}
                  <span className="muted small">{new Date(version.created_at).toLocaleDateString()}</span>
                </td>
                <AgreementCells agreement={version.judge_vs_human} />
                <AgreementCells agreement={version.retest} />
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">
          Judge scores below {low.toFixed(2)} count as incorrect, above {high.toFixed(2)} as correct, in between as
          partial. κ corrects agreement for chance: 0 is chance level, 1 is perfect.
        </p>
      </section>

      {selected && (
        <section className="card">
          <h2>Confusion matrices · v{selected.version}</h2>
          {selected.judge_vs_human.n === 0 && (
            <p className="muted">
              No pairs yet: run with this rubric version, then label outputs in <Link href="/review">Review</Link>.
            </p>
          )}
          <div className="columns">
            <ConfusionMatrix
              caption="Judge vs human"
              rowsLabel="Human"
              columnsLabel="Judge"
              classes={data.classes}
              agreement={selected.judge_vs_human}
            />
            <ConfusionMatrix
              caption="Test-retest"
              rowsLabel="First"
              columnsLabel="Retest"
              classes={data.classes}
              agreement={selected.retest}
            />
          </div>
        </section>
      )}
    </>
  );
}
