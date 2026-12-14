import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  Bot,
} from 'lucide-react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCurrency, formatNumber, formatPercent, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type { DashboardResponse, HeatmapCell, WorkspaceRoute } from '../types/planner';

interface CommandCenterProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function CommandCenter({
  onNavigate,
  onSelectPart,
  onAskAI,
}: CommandCenterProps) {
  const [data, setData] = useState<DashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    plannerApi
      .getDashboard()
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

  if (loading) return <LoadingPanel label="Computing plant risk and procurement KPIs..." />;
  if (error) return <ErrorPanel message={error} onRetry={load} />;
  if (!data) {
    return (
      <EmptyPanel
        title="No dashboard snapshot available"
        reason="The planner backend returned an empty dashboard payload."
        actionLabel="Reload dashboard"
        onAction={load}
      />
    );
  }

  const lines = Array.from(new Set(data.heatmap.map((c) => c.line_id))).sort();
  const criticalities: Array<'A' | 'B' | 'C'> = ['A', 'B', 'C'];
  const cellLookup = new Map<string, HeatmapCell>();
  for (const cell of data.heatmap) {
    cellLookup.set(`${cell.line_id}::${cell.criticality}`, cell);
  }

  const topUrgent = data.top_urgent_actions[0];

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1">
          <h1 className="text-[length:var(--text-2xl)] font-semibold text-[var(--color-ink)]">
            Command Center
          </h1>
          <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
            Plant-wide spare parts exposure, asset failure risk, and urgent actions as of{' '}
            <span className="font-mono-num text-[var(--color-ink)]">{data.as_of_date}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onNavigate('/reorder')}
            className="btn-primary"
          >
            <span>Open Reorder Planner</span>
            <ArrowUpRight className="w-4 h-4 shrink-0" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => onNavigate('/assets')}
            className="btn-secondary"
          >
            <span>Open Asset Priority</span>
          </button>
        </div>
      </div>

      {/* Honest heuristic disclaimer */}
      <div className="well-surface px-4 py-2.5 text-[length:var(--text-xs)] text-[var(--color-ink-2)] flex items-center gap-2">
        <AlertTriangle className="w-4 h-4 text-[var(--color-status-warning)] shrink-0" aria-hidden="true" />
        <span>{data.disclaimer}</span>
      </div>

      {/* Primary KPI Strip (single surface divided by hairlines, clickable figures) */}
      <section aria-label="Key planner metrics" className="panel-surface grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--color-rule)]">
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Order now parts</div>
          <button
            type="button"
            onClick={() => onNavigate('/reorder')}
            className="metric-link font-mono-num text-[length:var(--text-2xl)] font-semibold"
          >
            {data.kpis.order_now_count}
          </button>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Plus {data.kpis.order_this_week_count} due this week (of {data.kpis.total_parts} SKUs)
          </div>
        </div>

        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Suggested reorder spend</div>
          <button
            type="button"
            onClick={() => onNavigate('/reorder')}
            className="metric-link font-mono-num text-[length:var(--text-2xl)] font-semibold"
          >
            {formatCurrency(data.kpis.total_suggested_spend)}
          </button>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Avg shortage prob {formatPercent(data.kpis.avg_shortage_probability)}
          </div>
        </div>

        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Assets at risk / blocked</div>
          <button
            type="button"
            onClick={() => onNavigate('/assets')}
            className="metric-link font-mono-num text-[length:var(--text-2xl)] font-semibold"
          >
            {data.kpis.active_risk_assets_count} / {data.kpis.blocked_assets_count}
          </button>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            {data.kpis.constrained_assets_count} constrained by stock or crew
          </div>
        </div>

        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Heuristic downtime exposure</div>
          <button
            type="button"
            onClick={() => onNavigate('/what-if')}
            className="metric-link font-mono-num text-[length:var(--text-2xl)] font-semibold"
          >
            {formatCurrency(data.kpis.total_downtime_exposure)}
          </button>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Excess capital {formatCurrency(data.kpis.capital_tied_up)} ({data.kpis.overstock_review_count} overstock)
          </div>
        </div>
      </section>

      {/* Heatmap + Live Alert Feed */}
      <div className="grid grid-cols-1 2xl:grid-cols-12 gap-6">
        {/* Line x Criticality Risk Heatmap */}
        <section className="panel-surface p-5 2xl:col-span-7 space-y-4 min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                Line by criticality risk heatmap
              </h2>
              <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                Heuristic failure-risk index (0 to 1) across production lines and asset tiers
              </p>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('/assets')}
              className="metric-link text-[length:var(--text-xs)]"
            >
              Inspect asset queue
            </button>
          </div>

          {lines.length === 0 ? (
            <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">No heatmap cells returned.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="planner-table">
                <thead>
                  <tr>
                    <th>Line</th>
                    {criticalities.map((c) => (
                      <th key={c}>Criticality {c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {lines.map((lineId) => (
                    <tr key={lineId}>
                      <td className="font-medium text-[var(--color-ink)]">{lineId}</td>
                      {criticalities.map((crit) => {
                        const cell = cellLookup.get(`${lineId}::${crit}`);
                        if (!cell) {
                          return (
                            <td key={crit} className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                              No assets
                            </td>
                          );
                        }
                        const toneClass =
                          cell.status === 'critical'
                            ? 'badge-red'
                            : cell.status === 'warning'
                              ? 'badge-amber'
                              : 'badge-green';
                        return (
                          <td key={crit}>
                            <button
                              type="button"
                              onClick={() => onNavigate('/assets')}
                              className={`w-full text-left px-3 py-2 rounded-[var(--radius-input)] cursor-pointer ${toneClass}`}
                            >
                              <div className="font-mono-num text-[length:var(--text-sm)] font-semibold">
                                {cell.at_risk_count} / {cell.asset_count} at risk
                              </div>
                              <div className="font-mono-num text-[length:var(--text-xs)]">
                                Avg {formatNumber(cell.avg_risk_index, 2)} (max {formatNumber(cell.max_risk_index, 2)})
                              </div>
                            </button>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Live Alert Feed */}
        <section className="panel-surface p-5 2xl:col-span-5 space-y-4 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                Active alert feed
              </h2>
              <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                Click any alert to open part details or ask the copilot
              </p>
            </div>
            <span className="font-mono-num text-[length:var(--text-xs)] text-[var(--color-muted)]">
              {data.alert_feed.length} alerts
            </span>
          </div>

          {data.alert_feed.length === 0 ? (
            <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
              No active threshold breaches at cutoff.
            </p>
          ) : (
            <ul className="space-y-2.5 list-none m-0 p-0 max-h-[340px] overflow-y-auto">
              {data.alert_feed.slice(0, 8).map((alert) => (
                <li key={alert.alert_id} className="well-surface p-3 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge
                      tone={alert.severity}
                      label={alert.rule_id ? `${alert.category} (${alert.rule_id})` : alert.category}
                    />
                    <div className="flex items-center gap-2 shrink-0 whitespace-nowrap">
                      {alert.part_id ? (
                        <button
                          type="button"
                          onClick={() => onSelectPart(alert.part_id!)}
                          className="metric-link font-mono-num text-[length:var(--text-xs)]"
                        >
                          {alert.part_id}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() =>
                          onAskAI(
                            `Explain alert "${alert.title}": ${alert.message}`,
                            alert.part_id
                          )
                        }
                        className="metric-link text-[length:var(--text-xs)] inline-flex items-center gap-1"
                      >
                        <Bot className="w-3 h-3" aria-hidden="true" />
                        <span>Why?</span>
                      </button>
                    </div>
                  </div>
                  <div className="text-[length:var(--text-sm)] font-medium text-[var(--color-ink)]">
                    {alert.title}
                  </div>
                  <p className="text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
                    {alert.message}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {/* Top 5 Urgent Actions */}
      <section className="panel-surface p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
              Top urgent actions
            </h2>
            <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
              Highest-priority procurement reorders and blocked maintenance checks; click any row to inspect
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('/reorder')}
            className="metric-link text-[length:var(--text-xs)]"
          >
            View full reorder queue
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="planner-table">
            <thead>
              <tr>
                <th>Item</th>
                <th>Tier / Score</th>
                <th className="num">Gap / Prob</th>
                <th className="num">Order</th>
                <th>Explain</th>
              </tr>
            </thead>
            <tbody>
              {data.top_urgent_actions.map((item) => (
                <tr
                  key={item.id}
                  className="interactive-row"
                  onClick={() => {
                    if (item.part_id) onSelectPart(item.part_id);
                    else onNavigate('/assets');
                  }}
                >
                  <td className="max-w-[155px]">
                    <div className="font-medium text-[var(--color-ink)] truncate" title={item.title}>
                      {item.title}
                    </div>
                    <div
                      className="text-[length:var(--text-xs)] text-[var(--color-muted)] line-clamp-1"
                      title={item.reason}
                    >
                      {item.reason}
                    </div>
                  </td>
                  <td className="whitespace-nowrap">
                    <div className="flex flex-col items-start gap-1">
                      <StatusBadge tone={item.traffic_light} label={item.tier_or_status} />
                      <span className="font-mono-num text-[length:var(--text-xs)] font-semibold text-[var(--color-muted)]">
                        Score {formatNumber(item.priority_score, 1)}
                      </span>
                    </div>
                  </td>
                  <td className="num whitespace-nowrap">
                    <div>{item.lead_time_gap != null ? `${formatNumber(item.lead_time_gap, 1)}d` : 'N/A'}</div>
                    <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                      {formatPercent(item.shortage_probability)}
                    </div>
                  </td>
                  <td className="num whitespace-nowrap">
                    <div>{item.suggested_order_qty ?? 0}u</div>
                    <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                      {formatCurrency(item.estimated_cost)}
                    </div>
                  </td>
                  <td className="whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      onClick={() =>
                        onAskAI(
                          `Why is ${item.title} rated ${item.tier_or_status} with priority ${formatNumber(item.priority_score, 1)}?`,
                          item.part_id
                        )
                      }
                      className="btn-secondary !px-2.5 !py-1 !text-[length:var(--text-xs)]"
                    >
                      Why?
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Stockout & Downtime Exposure Trend */}
      <section className="panel-surface p-5 space-y-3 min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
              Risk and heuristic downtime exposure trend
            </h2>
            <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
              Pre-cutoff progression of exposed assets and heuristic downtime exposure ($)
            </p>
          </div>
        </div>
        <div className="h-56 w-full min-w-0">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data.stockout_downtime_trend} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="var(--color-rule)" vertical={false} />
              <XAxis dataKey="date" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
              <YAxis
                tick={{ fill: 'var(--color-muted)', fontSize: 11 }}
                width={64}
                tickFormatter={(v) => `$${Math.round(Number(v) / 1000)}k`}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: 'var(--color-cotton)',
                  borderColor: 'var(--color-rule-2)',
                  fontSize: '12px',
                }}
              />
              <Line
                type="monotone"
                dataKey="projected_exposure"
                name="Heuristic downtime exposure ($)"
                stroke="var(--color-chart-primary)"
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </section>

      <ActionFooter
        headline={
          topUrgent
            ? `Review ${topUrgent.title} (${topUrgent.tier_or_status})`
            : 'Review prioritized procurement and asset queues'
        }
        guidance={`${data.kpis.order_now_count} parts require immediate ordering and ${data.kpis.blocked_assets_count} assets are currently blocked by missing stock. Approve or adjust order quantities in the Reorder Planner.`}
        primaryLabel="Review reorder queue"
        onPrimaryAction={() => onNavigate('/reorder')}
        aiPrompt="Give me the top 3 urgent spare parts and blocked maintenance assets to act on today."
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
