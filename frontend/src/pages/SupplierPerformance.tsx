import { useEffect, useState } from 'react';
import { SlidersHorizontal } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatNumber, formatPercent, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type { SuppliersResponse, WorkspaceRoute } from '../types/planner';

interface SupplierPerformanceProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onSimulatePart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function SupplierPerformance({
  onNavigate,
  onSelectPart,
  onSimulatePart,
  onAskAI,
}: SupplierPerformanceProps) {
  const [data, setData] = useState<SuppliersResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    plannerApi
      .getSuppliers()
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

  if (loading) return <LoadingPanel label="Loading vendor lead times and exposure metrics..." />;
  if (error) return <ErrorPanel message={error} onRetry={load} />;
  if (!data || data.items.length === 0) {
    return (
      <EmptyPanel
        title="No supplier records returned"
        reason="No vendors were returned by the supplier performance service."
        actionLabel="Reload suppliers"
        onAction={load}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-[length:var(--text-2xl)] font-semibold text-[var(--color-ink)]">
          Supplier Performance
        </h1>
        <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
          Vendor lead-time mean vs. standard deviation, on-time delivery rate, and exposed downstream parts ({data.total_vendors} vendors).
        </p>
      </div>

      {/* Lead-time variability chart */}
      <section className="panel-surface p-5 space-y-3 min-w-0">
        <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
          Vendor lead-time mean vs. variability (days)
        </h2>
        <div className="h-56 w-full min-w-0">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.items} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="var(--color-rule)" vertical={false} />
              <XAxis dataKey="vendor_id" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
              <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
              <Tooltip />
              <Legend />
              <Bar dataKey="lead_time_mean_days" name="Mean lead time (d)" fill="var(--color-chart-secondary)" maxBarSize={24} />
              <Bar dataKey="lead_time_std_days" name="Lead-time std (d)" fill="var(--color-chart-primary)" maxBarSize={24} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      {/* Suppliers Table */}
      <section className="panel-surface overflow-x-auto">
        <table className="planner-table">
          <thead>
            <tr>
              <th>Vendor</th>
              <th>Risk</th>
              <th className="num">Lead time (mean / std)</th>
              <th className="num">On-time rate</th>
              <th className="num">MOQ</th>
              <th className="num">Open / Overdue POs</th>
              <th>Exposed parts</th>
              <th>Stress test</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((v) => (
              <tr key={v.vendor_id}>
                <td>
                  <div className="font-mono-num text-[length:var(--text-xs)] text-[var(--color-muted)]">
                    {v.vendor_id}
                  </div>
                  <div className="font-medium text-[var(--color-ink)]">{v.vendor_name}</div>
                  <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                    {v.parts_supplied_count} parts, {v.exposed_assets_count} exposed assets
                  </div>
                </td>
                <td>
                  <StatusBadge tone={v.traffic_light} label={v.risk_status} />
                </td>
                <td className="num">
                  {formatNumber(v.lead_time_mean_days, 1)} d / {formatNumber(v.lead_time_std_days, 1)} d
                </td>
                <td className="num font-semibold">{formatPercent(v.on_time_rate, 0)}</td>
                <td className="num">{v.min_order_qty}</td>
                <td className="num">
                  {v.open_po_count} / {v.overdue_po_count}
                </td>
                <td>
                  <div className="flex flex-wrap gap-1">
                    {v.exposed_part_ids.slice(0, 4).map((pid) => (
                      <button
                        key={pid}
                        type="button"
                        onClick={() => onSelectPart(pid)}
                        className="px-2 py-0.5 rounded-[var(--radius-input)] bg-[var(--color-paper-2)] font-mono-num text-[length:var(--text-xs)] hover:text-[var(--color-accent-2)] cursor-pointer"
                      >
                        {pid}
                      </button>
                    ))}
                  </div>
                </td>
                <td>
                  {v.exposed_part_ids[0] ? (
                    <button
                      type="button"
                      onClick={() => onSimulatePart(v.exposed_part_ids[0])}
                      className="btn-secondary"
                    >
                      <SlidersHorizontal className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                      <span>Simulate delay</span>
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <ActionFooter
        headline="Test vendor delay impact before open POs slip"
        guidance="High lead-time variability directly inflates safety stock and Monte Carlo shortage probability."
        primaryLabel="Open What-If Simulator"
        onPrimaryAction={() => onNavigate('/what-if')}
        aiPrompt="Which suppliers have overdue POs or high lead-time variability exposing critical parts?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
