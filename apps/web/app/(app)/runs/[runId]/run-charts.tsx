"use client";
// Mean per metric with its bootstrap CI as error bars. One chart per unit (quality 0–1,
// latency ms, cost USD) so no chart needs a second y-axis. Recharts renders in the browser,
// hence "use client"; the data arrives already shaped by lib/charts.ts.
// Colours come from CSS variables (--chart-*), so the charts follow light/dark mode with the page.

import { Bar, BarChart, CartesianGrid, ErrorBar, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatMetricValue, type MetricBar } from "@/lib/charts.ts";

import { EmptyState } from "../../../_components/empty-state.tsx";

interface ChartGroup {
  id: string;
  title: string;
  bars: MetricBar[];
}

const TICK = { fill: "var(--chart-axis)", fontSize: 12 };

interface BarTooltipProps {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: MetricBar }>;
  confidence: number;
}

function BarTooltip({ active, payload, confidence }: BarTooltipProps) {
  const bar = payload?.[0]?.payload;
  if (!active || !bar) return null;
  return (
    <div className="chart-tooltip">
      <p className="chart-tooltip-title">{bar.label}</p>
      <dl>
        <dt>Mean</dt>
        <dd>{formatMetricValue(bar.name, bar.mean)}</dd>
        <dt>{Math.round(confidence * 100)}% CI</dt>
        <dd>
          {formatMetricValue(bar.name, bar.ciLow)} – {formatMetricValue(bar.name, bar.ciHigh)}
        </dd>
        <dt>Cases</dt>
        <dd>{bar.nCases}</dd>
      </dl>
    </div>
  );
}

export function RunCharts({ groups, confidence }: { groups: ChartGroup[]; confidence: number }) {
  const visible = groups.filter((group) => group.bars.length > 0);
  if (visible.length === 0) {
    return (
      <EmptyState title="No metrics yet">
        Means and confidence intervals appear as results are stored.
      </EmptyState>
    );
  }
  return (
    <>
      <div className="chart-grid">
        {visible.map((group) => (
          <figure key={group.id} className="chart">
            <figcaption>{group.title}</figcaption>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={group.bars} margin={{ top: 12, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                <XAxis
                  dataKey="label"
                  tickLine={false}
                  axisLine={{ stroke: "var(--chart-axis-line)" }}
                  tick={TICK}
                  interval={0}
                />
                <YAxis
                  tick={TICK}
                  axisLine={false}
                  tickLine={false}
                  // Cost ticks are long decimals (0.00045): give that axis more room so they are not clipped.
                  width={group.id === "cost" ? 68 : 48}
                  domain={group.id === "quality" ? [0, 1] : [0, "auto"]}
                  allowDataOverflow={group.id === "quality"}
                  tickFormatter={(value: number) => String(Number(value.toPrecision(3)))}
                />
                <Tooltip
                  content={<BarTooltip confidence={confidence} />}
                  cursor={{ fill: "var(--chart-cursor)", stroke: "none" }}
                  isAnimationActive={false}
                />
                <Bar
                  dataKey="mean"
                  fill="var(--chart-bar)"
                  radius={[3, 3, 0, 0]}
                  maxBarSize={48}
                  isAnimationActive={false}
                >
                  {/* No animation: the page re-renders every 2 s while a run is live. */}
                  <ErrorBar dataKey="error" width={10} strokeWidth={1.5} stroke="var(--chart-ci)" />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </figure>
        ))}
      </div>
      {/* The same numbers as a table: readable without hovering or seeing colours. */}
      <div className="table-scroll">
        <table className="table small">
          <caption className="visually-hidden">Metrics with {Math.round(confidence * 100)}% confidence intervals</caption>
          <thead>
            <tr>
              <th scope="col">Metric</th>
              <th scope="col" className="num">
                Mean
              </th>
              <th scope="col" className="num">
                {Math.round(confidence * 100)}% CI
              </th>
              <th scope="col" className="num">
                Cases
              </th>
            </tr>
          </thead>
          <tbody>
            {visible.flatMap((group) =>
              group.bars.map((bar) => (
                <tr key={bar.name}>
                  <th scope="row">{bar.label}</th>
                  <td className="num">{formatMetricValue(bar.name, bar.mean)}</td>
                  <td className="num nowrap">
                    {formatMetricValue(bar.name, bar.ciLow)} – {formatMetricValue(bar.name, bar.ciHigh)}
                  </td>
                  <td className="num">{bar.nCases}</td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
