import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";

import { expectData } from "@/lib/api/data.ts";
import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import {
  agreed,
  formatKappa,
  formatPercent,
  kappaBand,
  parseCalibrationQuery,
  selectVersion,
  type Agreement,
  type VersionCalibration,
} from "@/lib/calibration.ts";
import { blindRunLabel, formatCount, formatCreated } from "@/lib/format.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { DEFAULT_SAMPLE_SIZE, MAX_SAMPLE_SIZE } from "@/lib/review.ts";

import { EmptyState } from "../../_components/empty-state.tsx";
import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";
import { RunSelect } from "../run-select.tsx";
import { FormPending } from "../runs/pending.tsx";
import { ConfusionMatrix } from "./confusion-matrix.tsx";
import { CALIBRATION_DESCRIPTION } from "./copy.ts";

export const metadata: Metadata = { title: "Calibration · Assay" };

/** Below this many pairs one label moves the numbers by several points, so the page says so. */
const FEW_PAIRS = 30;

export default async function CalibrationPage({ searchParams }: PageProps<"/calibration">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Calibration" description={CALIBRATION_DESCRIPTION} />
        <NoProject />
      </>
    );
  }
  const params = parseCalibrationQuery(query);
  const client = await getServerApiClient();
  const project = { project_id: current.id };
  const [rubricsRes, runsRes] = await Promise.all([
    client.GET("/projects/{project_id}/rubrics", { params: { path: project } }),
    client.GET("/projects/{project_id}/runs", { params: { path: project } }),
  ]);
  const rubrics = expectData(rubricsRes);
  const runs = expectData(runsRes);
  const rubricId = params.rubric ?? rubrics[0]?.id ?? null;

  if (!rubricId) {
    return (
      <>
        <PageHeader title="Calibration" description={CALIBRATION_DESCRIPTION} />
        <EmptyState
          title="No judge to calibrate yet"
          action={
            <Link href="/runs" className="button">
              Go to runs
            </Link>
          }
        >
          A judge scores outputs with a rubric, and this project has no rubric. Add one through the API, start a run
          that uses it, then label some of its outputs in Review.
        </EmptyState>
      </>
    );
  }

  const { data, error, response } = await client.GET("/projects/{project_id}/rubrics/{rubric_id}/calibration", {
    params: { path: { ...project, rubric_id: rubricId } },
  });
  const header = (
    <>
      <PageHeader title="Calibration" description={CALIBRATION_DESCRIPTION} />
      {rubrics.length > 1 && (
        <Form key={rubricId} className="picker" action="/calibration">
          <label className="picker-field">
            Rubric
            <select name="rubric" defaultValue={rubricId}>
              {rubrics.map((rubric) => (
                <option key={rubric.id} value={rubric.id}>
                  {rubric.name}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="button button-outline">
            Show
            <FormPending />
          </button>
        </Form>
      )}
    </>
  );
  if (!data) {
    if (response.status >= 500) throw new Error(`The API answered HTTP ${response.status}`);
    return (
      <>
        {header}
        <div className="callout callout-error" role="alert">
          <strong>This rubric can’t be shown:</strong> {apiErrorMessage(response.status, error)}
        </div>
      </>
    );
  }
  const selected = selectVersion(data.versions, params.version);
  const [low, high] = data.judge_bands;

  return (
    <>
      {header}
      {selected && (
        <Verdict
          rubric={rubrics.find((rubric) => rubric.id === rubricId)?.name ?? "Rubric"}
          version={selected}
          classes={data.classes}
          bands={[low, high]}
        />
      )}

      <section className="section" aria-labelledby="versions-title">
        <div className="section-head">
          <h2 id="versions-title">Rubric versions</h2>
          <p className="muted small">
            Changing a rubric changes the judge, so each version is measured on its own. κ (Cohen’s kappa) is agreement
            beyond luck: 0 is what guessing gives, 1 is perfect.
          </p>
        </div>
        {data.versions.length === 0 ? (
          <EmptyState title="This rubric has no versions" />
        ) : (
          <VersionsTable versions={data.versions} selected={selected} rubricId={rubricId} />
        )}
      </section>

      {runs.length > 0 && (
        <section className="section" aria-labelledby="retest-title">
          <div className="section-head">
            <h2 id="retest-title">Check your own consistency</h2>
            <p className="muted small">
              Label outputs you have already labelled a second time. A judge can’t be expected to agree with people more
              than people agree with themselves.
            </p>
          </div>
          <Form className="picker" action="/review">
            <input type="hidden" name="retest" value="1" />
            <RunSelect
              label="Run"
              name="run"
              value={null}
              options={runs.map((run) => ({ id: run.id, label: blindRunLabel(run) }))}
            />
            <label className="picker-field picker-number">
              Outputs
              <input
                type="number"
                inputMode="numeric"
                name="size"
                autoComplete="off"
                min={1}
                max={MAX_SAMPLE_SIZE}
                required
                defaultValue={DEFAULT_SAMPLE_SIZE / 2}
              />
            </label>
            <button type="submit" className="button button-outline">
              Label again
              <FormPending />
            </button>
          </Form>
        </section>
      )}
    </>
  );
}

/** The answer first, as a sentence; then the two matrices it comes from. */
function Verdict({
  rubric,
  version,
  classes,
  bands,
}: {
  rubric: string;
  version: VersionCalibration;
  classes: readonly string[];
  bands: [number, number];
}) {
  const { judge_vs_human: judge, retest } = version;
  return (
    <section className="section" aria-labelledby="verdict-title">
      <h2 id="verdict-title" className="truncate" title={rubric}>
        Version {version.version} of {rubric}
      </h2>
      {judge.n === 0 ? (
        <EmptyState
          title="No labels to compare with yet"
          action={
            <Link href="/review" className="button">
              Go to review
            </Link>
          }
        >
          Label outputs of a run that was judged with version {version.version}. The comparison appears here.
        </EmptyState>
      ) : (
        <p className="verdict">
          The judge agreed with people on <strong>{formatPercent(judge.percent)}</strong> of outputs (
          {formatCount(agreed(judge.matrix))} of {formatCount(judge.n)}).{" "}
          {judge.kappa === null
            ? "κ can’t be computed, because every label was the same."
            : judge.kappa <= 0
              ? `That is no better than guessing, κ ${formatKappa(judge.kappa)}.`
              : `Beyond luck that is ${kappaBand(judge.kappa)} agreement, κ ${formatKappa(judge.kappa)}.`}{" "}
          {retest.n > 0 && (
            <>
              People agreed with their own earlier labels on <strong>{formatPercent(retest.percent)}</strong> (
              {formatCount(agreed(retest.matrix))} of {formatCount(retest.n)}).
            </>
          )}
        </p>
      )}
      {(judge.n > 0 || retest.n > 0) && (
        <>
          <div className="matrices">
            {judge.n > 0 && (
              <ConfusionMatrix
                title="Judge against person"
                rows="Person said"
                columns="Judge said"
                classes={classes}
                agreement={judge}
              />
            )}
            {retest.n > 0 && (
              <ConfusionMatrix
                title="Same person, twice"
                rows="First label"
                columns="Second label"
                classes={classes}
                agreement={retest}
              />
            )}
          </div>
          <p className="muted small matrix-note">
            Outlined cells are where both agree. Percentages and shades are shares of the row. A judge score below{" "}
            {bands[0].toFixed(2)} counts as incorrect, above {bands[1].toFixed(2)} as correct, and in between as
            partial.
            {judge.n > 0 &&
              judge.n < FEW_PAIRS &&
              ` With only ${judge.n} ${judge.n === 1 ? "label" : "labels"}, a few more could change this a lot.`}{" "}
            The review sample favors outputs the judge was unsure about, so agreement over a whole run is probably
            higher.
          </p>
        </>
      )}
    </section>
  );
}

function VersionsTable({
  versions,
  selected,
  rubricId,
}: {
  versions: readonly VersionCalibration[];
  selected: VersionCalibration | null;
  rubricId: string;
}) {
  return (
    // Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics.
    <table className="table calibration-table" role="table" aria-labelledby="versions-title">
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            Version
          </th>
          <th scope="col" role="columnheader" className="num">
            Judge and person
          </th>
          <th scope="col" role="columnheader" className="num">
            κ
          </th>
          <th scope="col" role="columnheader" className="num">
            Same person, twice
          </th>
          <th scope="col" role="columnheader" className="num">
            κ
          </th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {versions.map((version) => (
          <tr key={version.rubric_version_id} role="row" className={version === selected ? "selected" : undefined}>
            <td role="cell" className="calibration-version">
              <Link
                href={`/calibration?rubric=${rubricId}&version=${version.version}`}
                aria-current={version === selected || undefined}
              >
                Version {version.version}
              </Link>{" "}
              <span className="muted small nowrap">{formatCreated(version.created_at)}</span>
            </td>
            {version.judge_vs_human.n + version.retest.n === 0 ? (
              <td role="cell" colSpan={4} className="num muted">
                No labels yet
              </td>
            ) : (
              <>
                <AgreementCells label="Judge and person" agreement={version.judge_vs_human} />
                <AgreementCells label="Same person, twice" agreement={version.retest} />
              </>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AgreementCells({ label, agreement }: { label: string; agreement: Agreement }) {
  if (agreement.n === 0) {
    return (
      <>
        <td role="cell" className="num muted">
          <span className="cell-label">{label} </span>No labels
        </td>
        <td role="cell" className="num muted">
          —
        </td>
      </>
    );
  }
  return (
    <>
      <td role="cell" className="num">
        <span className="cell-label">{label} </span>
        <span className="muted small">
          {formatCount(agreed(agreement.matrix))} of {formatCount(agreement.n)}
        </span>{" "}
        <span className="agreement-value">{formatPercent(agreement.percent)}</span>
      </td>
      <td role="cell" className="num">
        <span className="muted small">{agreement.kappa === null ? "all the same" : kappaBand(agreement.kappa)}</span>{" "}
        <span className="agreement-value">{formatKappa(agreement.kappa)}</span>
      </td>
    </>
  );
}
