"use client";
// Mean per metric with its 95% bootstrap CI as error bars. One chart per unit (quality 0–1,
// latency ms, cost USD) so no chart needs a second y-axis. Recharts renders in the browser,
// hence "use client"; the data arrives already shaped by lib/charts.ts.

import { Bar, BarChart, CartesianGrid, ErrorBar, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatMetricValue, type MetricBar } from "@/lib/charts.ts";

interface ChartGroup {
  id: string;
  title: string;
  bars: MetricBar[];
}

function BarTooltip({ active, payload }: { active?: boolean; payload?: ReadonlyArray<{ payload?: MetricBar }> }) {
  const bar = payload?.[0]?.payload;
  if (!active || !bar) return null;
  return (
    <div className="chart-tooltip">
      <strong>{bar.label}</strong>
      <div>mean {formatMetricValue(bar.name, bar.mean)}</div>
      <div className="muted">
        95% CI {formatMetricValue(bar.name, bar.ciLow)} – {formatMetricValue(bar.name, bar.ciHigh)}
      </div>
      <div className="muted">{bar.nCases} cases</div>
    </div>
  );
}

export function RunCharts({ groups, confidence }: { groups: ChartGroup[]; confidence: number }) {
  const visible = groups.filter((group) => group.bars.length > 0);
  if (visible.length === 0) return <p className="muted">No metrics yet: they appear as results are stored.</p>;
  return (
    <>
      <div className="chart-grid">
        {visible.map((group) => (
          <figure key={group.id} className="chart">
            <figcaption>{group.title}</figcaption>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={group.bars} margin={{ top: 12, right: 12, bottom: 4, left: 4 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="label" tickLine={false} stroke="var(--muted)" fontSize={12} />
                <YAxis
                  stroke="var(--muted)"
                  fontSize={12}
                  tickLine={false}
                  width={56}
                  domain={group.id === "quality" ? [0, 1] : [0, "auto"]}
                  allowDataOverflow={group.id === "quality"}
                  tickFormatter={(value: number) => String(Number(value.toPrecision(3)))}
                />
                <Tooltip content={BarTooltip} cursor={{ fill: "var(--bg)" }} />
                <Bar dataKey="mean" fill="var(--accent)" radius={[4, 4, 0, 0]} maxBarSize={56} isAnimationActive={false}>
                  {/* No animation: the page re-renders every 2 s while a run is live. */}
                  <ErrorBar dataKey="error" width={10} strokeWidth={2} stroke="var(--text)" isAnimationActive={false} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </figure>
        ))}
      </div>
      {/* The same numbers as a table: readable without hovering or seeing colours. */}
      <table className="table small">
        <thead>
          <tr>
            <th>Metric</th>
            <th>Mean</th>
            <th>{Math.round(confidence * 100)}% CI</th>
            <th>Cases</th>
          </tr>
        </thead>
        <tbody>
          {visible.flatMap((group) =>
            group.bars.map((bar) => (
              <tr key={bar.name}>
                <td>{bar.label}</td>
                <td>{formatMetricValue(bar.name, bar.mean)}</td>
                <td>
                  {formatMetricValue(bar.name, bar.ciLow)} – {formatMetricValue(bar.name, bar.ciHigh)}
                </td>
                <td>{bar.nCases}</td>
              </tr>
            )),
          )}
        </tbody>
      </table>
    </>
  );
}
