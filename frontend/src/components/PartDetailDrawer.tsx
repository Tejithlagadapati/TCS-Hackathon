import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  GitMerge,
  MessageSquare,
  Package,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCurrency, formatNumber, formatPercent, plannerApi } from '../api/client';
import type { PartDetailResponse } from '../types/planner';
import { ErrorPanel, LoadingPanel } from './DataState';
import { StatusBadge } from './StatusBadge';

interface PartDetailDrawerProps {
  partId: string | null;
  onClose: () => void;
  onAskAI: (prompt: string, partId?: string) => void;
  onSimulatePart: (partId: string) => void;
}

export function PartDetailDrawer({
  partId,
  onClose,
  onAskAI,
  onSimulatePart,
}: PartDetailDrawerProps) {
  const [data, setData] = useState<PartDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!partId) {
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    plannerApi
      .getPartDetail(partId)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setLoading(false);
        }
      })
      .catch((err: Error) => {
        if (!cancelled) {
          setError(err.message);
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [partId]);

  useEffect(() => {
    if (!partId) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [partId, onClose]);

  if (!partId) return null;

  const firstRop = data?.stock_timeline.find((p) => p.reorder_point != null)?.reorder_point ?? null;
  const firstSs = data?.stock_timeline.find((p) => p.safety_stock != null)?.safety_stock ?? null;

  return (
    <div
      className="fixed inset-0 z-[var(--z-modal)] flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label={`Part details for ${partId}`}
    >
      <div
        className="scrim-backdrop fixed inset-0"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className="drawer-panel relative z-10 w-full max-w-[640px] h-full overflow-y-auto p-6 space-y-6">
        <div className="flex items-start justify-between gap-4 pb-4 border-b border-[var(--color-rule)]">
          <div className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono-num text-[length:var(--text-sm)] font-medium px-2 py-0.5 rounded-[var(--radius-input)] bg-[var(--color-paper-2)] text-[var(--color-ink)]">
                {partId}
              </span>
              {data ? (
                <>
                  <StatusBadge tone={data.recommendation.traffic_light} label={data.recommendation.tier} />
                  <StatusBadge
                    tone="neutral"
                    label={`Class ${data.part.ved_class} / ${data.part.abc_class} / ${data.part.fsn_class}`}
                    showIcon={false}
                  />
                  {data.alias_provenance.merged_aliases.length > 0 ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-pill)] text-[length:var(--text-xs)] badge-info">
                      <GitMerge className="w-3 h-3 shrink-0" aria-hidden="true" />
                      <span>
                        Merged {data.alias_provenance.merged_aliases.length} aliases
                      </span>
                    </span>
                  ) : null}
                </>
              ) : null}
            </div>
            <h2 className="text-[length:var(--text-xl)] font-semibold text-[var(--color-ink)]">
              {data ? data.part.part_name : 'Loading part details'}
            </h2>
            {data ? (
              <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
                Vendor: {data.part.vendor_name} ({data.part.vendor_id}), Component:{' '}
                {data.part.component ?? 'Generic'}, Unit cost: {formatCurrency(data.part.unit_cost)}
              </p>
            ) : null}
          </div>

          <button
            type="button"
            onClick={onClose}
            className="btn-secondary shrink-0"
            aria-label="Close part detail drawer"
          >
            <X className="w-4 h-4 shrink-0" aria-hidden="true" />
          </button>
        </div>

        {loading ? <LoadingPanel label={`Loading ${partId} telemetry, stock, and RAG notes...`} /> : null}

        {error ? (
          <ErrorPanel
            title={`Failed to load ${partId}`}
            message={error}
            onRetry={() => {
              setLoading(true);
              setError(null);
              plannerApi
                .getPartDetail(partId)
                .then((res) => {
                  setData(res);
                  setLoading(false);
                })
                .catch((err: Error) => {
                  setError(err.message);
                  setLoading(false);
                });
            }}
          />
        ) : null}

        {data && !loading ? (
          <div className="space-y-6">
            {/* Key numeric grid in a single well */}
            <div className="well-surface p-4 grid grid-cols-2 sm:grid-cols-3 gap-4">
              <div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Available stock</div>
                <div className="font-mono-num text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                  {data.part.available_stock} units
                </div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  On hand {data.part.on_hand}, reserved {data.part.reserved_qty}
                </div>
              </div>
              <div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Open PO</div>
                <div className="font-mono-num text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                  {data.part.open_po_qty} units
                </div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  ETA: {data.part.open_po_eta_date ?? 'None scheduled'}
                </div>
              </div>
              <div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Shortage probability</div>
                <div className="font-mono-num text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                  {formatPercent(data.recommendation.shortage_probability)}
                </div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  Monte Carlo N=2000 model
                </div>
              </div>
              <div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Days of cover</div>
                <div className="font-mono-num text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                  {data.recommendation.days_of_cover != null
                    ? `${formatNumber(data.recommendation.days_of_cover, 1)} d`
                    : 'Zero demand'}
                </div>
              </div>
              <div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Lead-time gap</div>
                <div className="font-mono-num text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                  {data.recommendation.lead_time_gap != null
                    ? `${formatNumber(data.recommendation.lead_time_gap, 1)} d`
                    : 'N/A'}
                </div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  Negative means projected shortfall
                </div>
              </div>
              <div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Suggested reorder</div>
                <div className="font-mono-num text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                  {data.recommendation.suggested_order_qty ?? 0} units
                </div>
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  Est. {formatCurrency(data.recommendation.estimated_cost)}
                </div>
              </div>
            </div>

            {/* Action buttons */}
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                onClick={() => onAskAI(`Why is ${partId} (${data.part.part_name}) ranked ${data.recommendation.tier} and what are the citations?`, partId)}
                className="btn-primary"
              >
                <MessageSquare className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span>Ask AI why</span>
              </button>
              <button
                type="button"
                onClick={() => onSimulatePart(partId)}
                className="btn-secondary whitespace-nowrap"
              >
                <SlidersHorizontal className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span>Simulate delay</span>
              </button>
            </div>

            {/* Warnings & reasons */}
            {data.recommendation.reasons.length > 0 || data.recommendation.data_quality_warnings.length > 0 ? (
              <section className="space-y-2 pt-4 border-t border-[var(--color-rule)]">
                <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                  Planner reasoning and data warnings
                </h3>
                <ul className="space-y-1.5 text-[length:var(--text-sm)] text-[var(--color-ink-2)] list-disc pl-5">
                  {data.recommendation.reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
                {data.recommendation.data_quality_warnings.length > 0 ? (
                  <div className="well-surface p-3 flex items-start gap-2 text-[length:var(--text-sm)] text-[var(--color-status-warning)]">
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                    <span>{data.recommendation.data_quality_warnings.join('; ')}</span>
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* Stock vs Lead-Time Timeline Chart */}
            <section className="space-y-2 pt-4 border-t border-[var(--color-rule)] min-w-0">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                  Projected stock vs. lead-time horizon
                </h3>
                <span className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  Units over upcoming days
                </span>
              </div>
              <div className="h-52 w-full min-w-0">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={data.stock_timeline} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="var(--color-rule)" strokeDasharray="0" vertical={false} />
                    <XAxis
                      dataKey="day"
                      tick={{ fill: 'var(--color-muted)', fontSize: 11 }}
                      tickFormatter={(v) => `D+${v}`}
                    />
                    <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: 'var(--color-cotton)',
                        borderColor: 'var(--color-rule-2)',
                        fontSize: '12px',
                      }}
                    />
                    {firstRop != null ? (
                      <ReferenceLine
                        y={firstRop}
                        stroke="var(--color-status-warning)"
                        label={{ value: `ROP ${Math.round(firstRop)}`, fill: 'var(--color-status-warning)', fontSize: 11 }}
                      />
                    ) : null}
                    {firstSs != null ? (
                      <ReferenceLine
                        y={firstSs}
                        stroke="var(--color-status-critical)"
                        label={{ value: `SS ${Math.round(firstSs)}`, fill: 'var(--color-status-critical)', fontSize: 11 }}
                      />
                    ) : null}
                    <Line
                      type="monotone"
                      dataKey="projected_available"
                      name="Projected stock"
                      stroke="var(--color-chart-primary)"
                      strokeWidth={2}
                      dot={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </section>

            {/* Monthly Usage History */}
            <section className="space-y-2 pt-4 border-t border-[var(--color-rule)] min-w-0">
              <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                Monthly consumption history
              </h3>
              <div className="h-44 w-full min-w-0">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.usage_history} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                    <XAxis dataKey="month" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
                    <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: 'var(--color-cotton)',
                        borderColor: 'var(--color-rule-2)',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="qty" name="Monthly usage" fill="var(--color-chart-secondary)" maxBarSize={22} radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>

            {/* Exposed Assets */}
            <section className="space-y-2 pt-4 border-t border-[var(--color-rule)]">
              <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                Exposed assets ({data.linked_assets.length})
              </h3>
              {data.linked_assets.length === 0 ? (
                <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
                  No asset mappings recorded for this part.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="planner-table">
                    <thead>
                      <tr>
                        <th>Asset</th>
                        <th>Line</th>
                        <th>Crit</th>
                        <th className="num">Risk index</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.linked_assets.slice(0, 8).map((a) => (
                        <tr key={a.asset_id}>
                          <td className="font-mono-num">
                            #{a.asset_id} ({a.model})
                          </td>
                          <td>{a.line_id}</td>
                          <td>{a.criticality}</td>
                          <td className="num">{formatNumber(a.failure_risk_index, 2)}</td>
                          <td>
                            <StatusBadge
                              tone={
                                a.status === 'Blocked'
                                  ? 'red'
                                  : a.status === 'Constrained'
                                    ? 'amber'
                                    : 'green'
                              }
                              label={a.status}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Alias provenance */}
            {data.alias_provenance.merged_aliases.length > 0 ? (
              <section className="space-y-2 pt-4 border-t border-[var(--color-rule)]">
                <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                  Merged raw aliases
                </h3>
                <div className="flex flex-wrap gap-2">
                  {data.alias_provenance.merged_aliases.map((al) => (
                    <span
                      key={al}
                      className="px-2.5 py-1 rounded-[var(--radius-input)] bg-[var(--color-paper-2)] text-[length:var(--text-xs)] font-mono-num text-[var(--color-ink-2)]"
                    >
                      {al}
                    </span>
                  ))}
                </div>
              </section>
            ) : null}

            {/* RAG Citations */}
            <section className="space-y-2 pt-4 border-t border-[var(--color-rule)]">
              <div className="flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-[var(--color-muted)]" aria-hidden="true" />
                <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                  Field notes and OEM manual citations
                </h3>
              </div>
              {data.rag_citations.length === 0 ? (
                <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
                  No field notes or OEM passages matched this part before cutoff.
                </p>
              ) : (
                <div className="space-y-2">
                  {data.rag_citations.map((cit) => (
                    <div key={cit.citation_id} className="well-surface p-3 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono-num text-[length:var(--text-xs)] font-semibold text-[var(--color-accent-2)]">
                          [{cit.citation_id}]
                        </span>
                        <span className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                          {cit.date ?? cit.source_type}
                        </span>
                      </div>
                      <div className="text-[length:var(--text-sm)] font-medium text-[var(--color-ink)]">
                        {cit.title}
                      </div>
                      <p className="text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
                        {cit.snippet}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Substitute Parts */}
            <section className="space-y-2 pt-4 border-t border-[var(--color-rule)]">
              <div className="flex items-center gap-2">
                <Package className="w-4 h-4 text-[var(--color-muted)]" aria-hidden="true" />
                <h3 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                  Compatible or substitute parts
                </h3>
              </div>
              {data.substitute_parts.length === 0 ? (
                <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
                  No substitute parts listed in the catalog.
                </p>
              ) : (
                <div className="space-y-2">
                  {data.substitute_parts.map((sub) => (
                    <div
                      key={sub.part_id}
                      className="well-surface p-3 flex items-center justify-between gap-3"
                    >
                      <div className="min-w-0">
                        <div className="text-[length:var(--text-sm)] font-medium text-[var(--color-ink)]">
                          {sub.part_id} {sub.part_name}
                        </div>
                        <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                          {sub.compatibility_reason}
                        </div>
                      </div>
                      <div className="text-right shrink-0 font-mono-num text-[length:var(--text-xs)]">
                        <div>{sub.available_stock} avail</div>
                        <div className="text-[var(--color-muted)]">
                          {formatCurrency(sub.unit_cost)}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        ) : null}
      </aside>
    </div>
  );
}
