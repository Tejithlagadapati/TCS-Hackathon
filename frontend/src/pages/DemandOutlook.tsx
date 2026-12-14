import { useEffect, useState } from 'react';
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatNumber, formatPercent, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type { DemandOutlookResponse, WorkspaceRoute } from '../types/planner';

interface DemandOutlookProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function DemandOutlook({
  onNavigate,
  onSelectPart,
  onAskAI,
}: DemandOutlookProps) {
  const [data, setData] = useState<DemandOutlookResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [onlySpikes, setOnlySpikes] = useState(false);

  const load = () => {
    setLoading(true);
    setError(null);
    plannerApi
      .getDemand()
      .then((res) => {
        setData(res);
        setLoading(false);
      })
      .catch((err: Error) => {
        setError(err.message);
        setLoading(false);
      });
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingPanel label="Forecasting how many parts you will need..." />;
  if (error) return <ErrorPanel message={error} onRetry={load} />;
  if (!data) {
    return (
      <EmptyPanel
        title="No demand forecast available"
        reason="The demand service returned no monthly forecast data."
        actionLabel="Reload demand"
        onAction={load}
      />
    );
  }

  const partsRows = onlySpikes ? data.parts.filter((p) => p.spike_flag) : data.parts;

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-[var(--color-ink)]">
          Demand Outlook
        </h1>
        <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
          How many parts we expect to use each month, based on past usage, planned production,
          and machine health. Data up to{' '}
          <span className="font-mono-num text-[var(--color-ink)]">{data.as_of_date}</span>.
        </p>
      </div>

      {/* Accuracy & Spike KPI strip */}
      <section className="panel-surface grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--color-rule)]">
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Planner forecast error</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {data.wape != null ? formatPercent(data.wape, 1) : 'N/A'}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Tested on past data — lower is better
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Simple average error</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {data.naive_wape != null ? formatPercent(data.naive_wape, 1) : 'N/A'}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">For comparison</div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">ML model error</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {data.ridge_wape != null ? formatPercent(data.ridge_wape, 1) : 'N/A'}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Machine-learning comparison</div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Parts with rising demand</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {data.spike_parts_count}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Being used more than usual</div>
        </div>
      </section>

      {/* Charts */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
        <section className="panel-surface p-5 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Real usage vs. forecast
          </h2>
          <div className="h-60 w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={data.monthly_series} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="month" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
                <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
                <Tooltip />
                <Legend />
                <Area
                  type="monotone"
                  dataKey="predicted_p90"
                  name="High estimate (P90)"
                  stroke="var(--color-chart-tertiary)"
                  fill="var(--color-chart-band)"
                  strokeWidth={1.5}
                />
                <Line
                  type="monotone"
                  dataKey="predicted_p50"
                  name="Best estimate (P50)"
                  stroke="var(--color-chart-primary)"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="actual_qty"
                  name="Actual usage"
                  stroke="var(--color-chart-secondary)"
                  strokeWidth={2}
                  dot={{ r: 3 }}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel-surface p-5 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            What drives the forecast
          </h2>
          <div className="h-60 w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.monthly_series} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="month" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
                <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
                <Tooltip />
                <Legend />
                <Bar dataKey="base_component" stackId="a" name="Normal usage" fill="var(--color-chart-secondary)" />
                <Bar dataKey="load_uplift_component" stackId="a" name="Extra from production plans" fill="var(--color-chart-tertiary)" />
                <Bar dataKey="risk_uplift_component" stackId="a" name="Extra from machine risk" fill="var(--color-chart-primary)" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      {/* Line demand summary */}
      <section className="panel-surface p-5 space-y-3">
        <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
          Expected usage by production line
        </h2>
        <div className="overflow-x-auto">
          <table className="planner-table">
            <thead>
              <tr>
                <th>Line</th>
                <th className="num">Normal daily use</th>
                <th className="num">Adjusted daily use</th>
                <th className="num">Production load</th>
                <th className="num">Rising parts</th>
              </tr>
            </thead>
            <tbody>
              {data.demand_by_line.map((line) => (
                <tr key={line.line_id}>
                  <td className="font-medium text-[var(--color-ink)]">{line.line_id}</td>
                  <td className="num">{formatNumber(line.total_d_base, 2)}</td>
                  <td className="num font-semibold">{formatNumber(line.total_d_adj, 2)}</td>
                  <td className="num">{formatNumber(line.avg_load_factor, 2)}x</td>
                  <td className="num">{line.spike_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Part-level forecast table */}
      <section className="panel-surface p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Forecast by part
          </h2>
          <label className="inline-flex items-center gap-2 text-[length:var(--text-sm)] cursor-pointer">
            <input
              type="checkbox"
              checked={onlySpikes}
              onChange={(e) => setOnlySpikes(e.target.checked)}
              className="accent-[var(--color-accent-2)]"
            />
            <span>Only show parts with rising demand</span>
          </label>
        </div>

        <div className="overflow-x-auto">
          <table className="planner-table">
            <thead>
              <tr>
                <th>Part</th>
                <th>Class</th>
                <th>Method</th>
                <th className="num">Normal (/day)</th>
                <th className="num">+ Production</th>
                <th className="num">+ Machine risk</th>
                <th className="num">Expected (/day)</th>
                <th className="num">High case (/day)</th>
                <th>Trend</th>
              </tr>
            </thead>
            <tbody>
              {partsRows.map((p) => (
                <tr
                  key={p.part_id}
                  className="interactive-row"
                  onClick={() => onSelectPart(p.part_id)}
                >
                  <td>
                    <span className="font-mono-num font-semibold text-[var(--color-ink)]">
                      {p.part_id}
                    </span>{' '}
                    <span className="text-[var(--color-ink-2)]">{p.part_name}</span>
                  </td>
                  <td>
                    <StatusBadge tone="neutral" label={`${p.ved_class}/${p.abc_class}/${p.fsn_class}`} showIcon={false} />
                  </td>
                  <td className="text-[length:var(--text-xs)] text-[var(--color-muted)]">{p.forecast_method}</td>
                  <td className="num">{formatNumber(p.d_base, 3)}</td>
                  <td className="num">{formatNumber(p.d_load_uplift, 3)}</td>
                  <td className="num">{formatNumber(p.d_risk_uplift, 3)}</td>
                  <td className="num font-semibold">{formatNumber(p.p50_demand, 3)}</td>
                  <td className="num">{formatNumber(p.p90_demand, 3)}</td>
                  <td>
                    {p.spike_flag ? (
                      <StatusBadge tone="amber" label={`Rising (${formatNumber(p.spike_ratio, 1)}x)`} />
                    ) : (
                      <StatusBadge tone="green" label="Normal" />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <ActionFooter
        headline="Test a demand jump before it happens"
        guidance="If usage keeps rising, current stock may not be enough. See what a jump would do in the simulator."
        primaryLabel="Open the simulator"
        onPrimaryAction={() => onNavigate('/what-if')}
        aiPrompt="Which parts are being used more than usual, and should we order more?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
