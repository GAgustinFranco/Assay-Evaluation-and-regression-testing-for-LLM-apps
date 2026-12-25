// Overview: the last measurement first, then recent runs. Each block loads in its own <Suspense>, so the
// header appears at once and the skeletons hold the space the data will take.
import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { expectData } from "@/lib/api/data.ts";
import { getCurrentUser, getServerApiClient } from "@/lib/auth/server.ts";
import { CHART_GROUPS, metricBars } from "@/lib/charts.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { EmptyState } from "../_components/empty-state.tsx";
import { PageHeader } from "../_components/page-header.tsx";
import { NoProject } from "./no-project.tsx";
import { Measurements, MeasurementsSkeleton } from "./runs/measurements.tsx";
import { RunsTable, RunsTableSkeleton } from "./runs/runs-table.tsx";

export const metadata: Metadata = { title: "Overview · Assay" };

const RECENT_RUNS = 5;

export default async function OverviewPage() {
  const [user, { current }] = await Promise.all([getCurrentUser(), getProjectContext()]);
  return (
    <>
      <PageHeader
        title="Overview"
        description={current ? `The latest measurements in ${current.name}.` : "Create a project to start measuring."}
        actions={
          current && (
            <Link href="/runs#new-run" className="button">
              New run
            </Link>
          )
        }
      />
      {current ? (
        <Suspense fallback={<ActivitySkeleton />}>
          <Activity projectId={current.id} />
        </Suspense>
      ) : (
        <NoProject />
      )}
      <section className="section" aria-labelledby="organizations-title">
        <h2 id="organizations-title">Organizations</h2>
        <ul className="plain-list">
          {user.memberships.map((membership) => (
            <li key={membership.organization_id}>
              <span>{membership.organization_name}</span>
              <span className="muted small">{membership.role}</span>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

async function Activity({ projectId }: { projectId: string }) {
  const client = await getServerApiClient();
  const runs = expectData(
    await client.GET("/projects/{project_id}/runs", { params: { path: { project_id: projectId } } }),
  );
  if (runs.length === 0) return <Setup projectId={projectId} />;

  const latest = runs.find((run) => run.status === "completed");
  const metrics =
    latest &&
    expectData(
      await client.GET("/projects/{project_id}/runs/{run_id}/metrics", {
        params: { path: { project_id: projectId, run_id: latest.id } },
      }),
    );
  const bars = CHART_GROUPS.flatMap((group) => metricBars(metrics?.metrics ?? [], group.metrics));

  return (
    <>
      <section className="section" aria-labelledby="latest-title">
        <div className="section-head">
          <h2 id="latest-title">Latest completed run</h2>
          {latest && (
            <p className="muted small latest-run">
              <Link href={`/runs/${latest.id}`}>{latest.model}</Link> <span className="mono">{latest.id.slice(0, 8)}</span>
            </p>
          )}
        </div>
        {latest ? (
          <Measurements bars={bars} confidence={metrics?.confidence ?? 0.95} />
        ) : (
          <EmptyState title="No run has completed yet">
            Its metrics and confidence intervals will show here as soon as one does.
          </EmptyState>
        )}
      </section>
      <section className="section" aria-labelledby="recent-title">
        <div className="section-head section-head-row">
          <h2 id="recent-title">Recent runs</h2>
          <Link href="/runs" className="small">
            View all runs
          </Link>
        </div>
        <RunsTable runs={runs.slice(0, RECENT_RUNS)} label="Recent runs" />
      </section>
    </>
  );
}

/** First-time checklist. It is numbered because the order is real: a run needs a dataset and a prompt. */
async function Setup({ projectId }: { projectId: string }) {
  const client = await getServerApiClient();
  const params = { path: { project_id: projectId } };
  const [datasetsResult, promptsResult] = await Promise.all([
    client.GET("/projects/{project_id}/datasets", { params }),
    client.GET("/projects/{project_id}/prompts", { params }),
  ]);
  const datasets = expectData(datasetsResult);
  const prompts = expectData(promptsResult);
  const steps = [
    { href: "/datasets", label: "Add a dataset", hint: "The cases every run will answer.", done: datasets.length > 0 },
    { href: "/prompts", label: "Write a prompt", hint: "Versioned, so runs stay comparable.", done: prompts.length > 0 },
    { href: "/runs#new-run", label: "Start a run", hint: "Get scores with confidence intervals.", done: false },
  ];
  return (
    <section className="section" aria-labelledby="setup-title">
      <h2 id="setup-title">Set up your first measurement</h2>
      <ol className="setup-list">
        {steps.map((step) => (
          <li key={step.href}>
            <Link href={step.href}>{step.label}</Link>
            <span className="muted small">{step.hint}</span>
            {step.done && <span className="badge badge-success">Done</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

function ActivitySkeleton() {
  return (
    <div role="status" aria-label="Loading runs">
      <div className="section" aria-hidden="true">
        <div className="section-head">
          <h2>Latest completed run</h2>
          <span className="skeleton skeleton-line" style={{ width: "220px" }} />
        </div>
        <MeasurementsSkeleton />
      </div>
      <div className="section" aria-hidden="true">
        <div className="section-head section-head-row">
          <h2>Recent runs</h2>
          <span className="small">View all runs</span>
        </div>
        <RunsTableSkeleton rows={RECENT_RUNS} />
      </div>
    </div>
  );
}
