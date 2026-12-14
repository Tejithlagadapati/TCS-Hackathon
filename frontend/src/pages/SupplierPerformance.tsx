import { useEffect, useState } from 'react';
import { FlaskConical } from 'lucide-react';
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

  if (loading) return <LoadingPanel label="Loading supplier delivery times..." />;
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
        <h1 className="text-[var(--color-ink)]">
          Supplier Performance
        </h1>
        <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
          How fast and how reliable each supplier is, and which parts depend on them
          ({data.total_vendors} suppliers).
        </p>
      </div>

      {/* Lead-time variability chart */}
      <section className="panel-surface p-5 space-y-3 min-w-0">
        <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
          Typical vs. unpredictable delivery time (days)
        </h2>
        <div className="h-56 w-full min-w-0">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.items} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="var(--color-rule)" vertical={false} />
              <XAxis dataKey="vendor_id" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
              <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
              <Tooltip />
              <Legend />
              <Bar dataKey="lead_time_mean_days" name="Typical delivery (days)" fill="var(--color-chart-secondary)" maxBarSize={24} />
              <Bar dataKey="lead_time_std_days" name="Unpredictability (days)" fill="var(--color-chart-primary)" maxBarSize={24} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      {/* Suppliers Table */}
      <section className="panel-surface overflow-x-auto">
        <table className="planner-table">
          <thead>
            <tr>
              <th>Supplier</th>
              <th>Risk</th>
              <th className="num">Delivery (typical / varies)</th>
              <th className="num">On-time rate</th>
              <th className="num">Min. order</th>
              <th className="num">Open / Late orders</th>
              <th>Parts at risk</th>
              <th>Try a delay</th>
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
                    {v.parts_supplied_count} parts · {v.exposed_assets_count} machines depend on it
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
                      <FlaskConical className="w-4 h-4 shrink-0" aria-hidden="true" />
                      <span>Test a delay</span>
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <ActionFooter
        headline="See what a late delivery would cost you"
        guidance="Unreliable delivery times force you to keep more stock on hand. Test the impact before it happens."
        primaryLabel="Open the simulator"
        onPrimaryAction={() => onNavigate('/what-if')}
        aiPrompt="Which suppliers have late orders or unpredictable delivery, and which parts are at risk because of them?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
