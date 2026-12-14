import { useEffect, useState } from 'react';
import {
  Bot,
  Check,
  Edit3,
  Link,
  RotateCcw,
  X,
} from 'lucide-react';
import { formatCurrency, formatNumber, formatPercent, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type {
  OverrideAction,
  PrioritiesResponse,
  ProcurementRecommendation,
  WorkspaceRoute,
} from '../types/planner';

interface ReorderPlannerProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function ReorderPlanner({
  onNavigate,
  onSelectPart,
  onAskAI,
}: ReorderPlannerProps) {
  const [data, setData] = useState<PrioritiesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [tierFilter, setTierFilter] = useState<string>('all');
  const [vedFilter, setVedFilter] = useState<string>('all');
  const [vendorFilter, setVendorFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState('');

  // Server-computed priority weight controls + budget
  const [wVed, setWVed] = useState(0.4);
  const [wStock, setWStock] = useState(0.25);
  const [wRisk, setWRisk] = useState(0.2);
  const [wCost, setWCost] = useState(0.15);
  const [budgetLimit, setBudgetLimit] = useState<string>('');

  // Inline edit modal/row state
  const [editingPartId, setEditingPartId] = useState<string | null>(null);
  const [editQty, setEditQty] = useState<string>('');
  const [editReasonCode, setEditReasonCode] = useState<string>('budget_constraint');
  const [editReason, setEditReason] = useState<string>('');
  const [savingPartId, setSavingPartId] = useState<string | null>(null);
  const [overrideFeedback, setOverrideFeedback] = useState<string | null>(null);

  const load = (customParams?: {
    w_ved: number;
    w_stock: number;
    w_risk: number;
    w_cost: number;
    budget: number | null;
  }) => {
    setLoading(true);
    setError(null);
    const p = customParams ?? {
      w_ved: wVed,
      w_stock: wStock,
      w_risk: wRisk,
      w_cost: wCost,
      budget: budgetLimit.trim() ? Number(budgetLimit) : null,
    };
    plannerApi
      .getPriorities({
        w_ved: p.w_ved,
        w_stock: p.w_stock,
        w_risk: p.w_risk,
        w_cost: p.w_cost,
        budget: p.budget != null && !Number.isNaN(p.budget) ? p.budget : null,
      })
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleDecision(
    part: ProcurementRecommendation,
    action: OverrideAction,
    qtyOverride?: number | null,
    reasonText?: string,
    reasonCode?: string
  ) {
    setSavingPartId(part.part_id);
    setOverrideFeedback(null);
    try {
      const res = await plannerApi.submitOverride({
        part_id: part.part_id,
        action,
        edited_qty: action === 'edit' ? qtyOverride ?? part.suggested_order_qty ?? 0 : null,
        reason_code:
          reasonCode ||
          (action === 'approve'
            ? 'approved_as_is'
            : action === 'reject'
              ? 'low_criticality_defer'
              : 'budget_constraint'),
        reason:
          reasonText ||
          (action === 'approve'
            ? 'Approved by planner'
            : action === 'reject'
              ? 'Deferred by planner'
              : 'Adjusted reorder quantity'),
      });
      setOverrideFeedback(res.message);
      setEditingPartId(null);
      load();
    } catch (err) {
      setOverrideFeedback(err instanceof Error ? err.message : 'Override failed.');
    } finally {
      setSavingPartId(null);
    }
  }

  if (loading && !data) return <LoadingPanel label="Loading the buy list..." />;
  if (error && !data) return <ErrorPanel message={error} onRetry={() => load()} />;
  if (!data) {
    return (
      <EmptyPanel
        title="No procurement queue returned"
        reason="No parts were returned by the priorities endpoint."
        actionLabel="Reload queue"
        onAction={() => load()}
      />
    );
  }

  const vendors = Array.from(new Set(data.procurement.map((p) => p.vendor_name))).sort();
  const filtered = data.procurement.filter((item) => {
    if (tierFilter !== 'all' && item.tier !== tierFilter) return false;
    if (vedFilter !== 'all' && item.ved_class !== vedFilter) return false;
    if (vendorFilter !== 'all' && item.vendor_name !== vendorFilter) return false;
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      const match =
        item.part_id.toLowerCase().includes(q) ||
        item.part_name.toLowerCase().includes(q) ||
        item.vendor_name.toLowerCase().includes(q);
      if (!match) return false;
    }
    return true;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1">
          <h1 className="text-[var(--color-ink)]">
            Reorder Planner
          </h1>
          <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
            A ranked list of parts to buy. Set what matters most and your budget, then approve,
            edit, or reject each suggestion.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[length:var(--text-xs)] font-mono-num">
          <span className="well-surface px-3 py-1.5">
            Decisions: {data.override_metrics.total_decisions} / {data.override_metrics.total_actionable}
          </span>
          <span className="well-surface px-3 py-1.5">
            Changed by you: {formatPercent(data.override_metrics.override_rate)}
          </span>
          <span className="well-surface px-3 py-1.5">
            Planned spend: {formatCurrency(data.budget_allocated)}
          </span>
        </div>
      </div>

      {/* Priority weight sliders + Budget input */}
      <section className="panel-surface p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            What matters most (weights) and your budget
          </h2>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setWVed(0.4);
                setWStock(0.25);
                setWRisk(0.2);
                setWCost(0.15);
                setBudgetLimit('');
                load({ w_ved: 0.4, w_stock: 0.25, w_risk: 0.2, w_cost: 0.15, budget: null });
              }}
              className="btn-secondary"
            >
              <RotateCcw className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>Reset defaults</span>
            </button>
            <button type="button" onClick={() => load()} className="btn-primary">
              Apply and recalculate
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
          <label className="space-y-1 text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
            <div className="flex justify-between">
              <span>How critical the part is</span>
              <span className="font-mono-num">{formatNumber(wVed, 2)}</span>
            </div>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={wVed}
              onChange={(e) => setWVed(Number(e.target.value))}
              className="w-full accent-[var(--color-accent-2)]"
            />
          </label>

          <label className="space-y-1 text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
            <div className="flex justify-between">
              <span>How soon stock runs out</span>
              <span className="font-mono-num">{formatNumber(wStock, 2)}</span>
            </div>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={wStock}
              onChange={(e) => setWStock(Number(e.target.value))}
              className="w-full accent-[var(--color-accent-2)]"
            />
          </label>

          <label className="space-y-1 text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
            <div className="flex justify-between">
              <span>Machine failure risk</span>
              <span className="font-mono-num">{formatNumber(wRisk, 2)}</span>
            </div>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={wRisk}
              onChange={(e) => setWRisk(Number(e.target.value))}
              className="w-full accent-[var(--color-accent-2)]"
            />
          </label>

          <label className="space-y-1 text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
            <div className="flex justify-between">
              <span>Delivery time and cost</span>
              <span className="font-mono-num">{formatNumber(wCost, 2)}</span>
            </div>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={wCost}
              onChange={(e) => setWCost(Number(e.target.value))}
              className="w-full accent-[var(--color-accent-2)]"
            />
          </label>

          <div className="space-y-1">
            <label htmlFor="budget-cap" className="block text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
              Budget limit ($) — leave empty for no limit
            </label>
            <input
              id="budget-cap"
              type="number"
              min="0"
              step="500"
              value={budgetLimit}
              onChange={(e) => setBudgetLimit(e.target.value)}
              placeholder="No limit"
              className="field-control w-full"
            />
          </div>
        </div>
      </section>

      {/* Filters */}
      <section className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <label htmlFor="filter-search" className="block text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Search part or vendor
          </label>
          <input
            id="filter-search"
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="PRT-101, bearing..."
            className="field-control"
          />
        </div>

        <div className="space-y-1">
          <label htmlFor="filter-tier" className="block text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Show suggestions
          </label>
          <select
            id="filter-tier"
            value={tierFilter}
            onChange={(e) => setTierFilter(e.target.value)}
            className="field-control"
          >
            <option value="all">All suggestions</option>
            <option value="Order now">Order now</option>
            <option value="Order this week">Order this week</option>
            <option value="Overstock review">Too much stock — review</option>
            <option value="Monitor">Monitor only</option>
          </select>
        </div>

        <div className="space-y-1">
          <label htmlFor="filter-ved" className="block text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Part importance
          </label>
          <select
            id="filter-ved"
            value={vedFilter}
            onChange={(e) => setVedFilter(e.target.value)}
            className="field-control"
          >
            <option value="all">All importance</option>
            <option value="V">V — Vital (must have)</option>
            <option value="E">E — Essential</option>
            <option value="D">D — Desirable (nice to have)</option>
          </select>
        </div>

        <div className="space-y-1">
          <label htmlFor="filter-vendor" className="block text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Vendor
          </label>
          <select
            id="filter-vendor"
            value={vendorFilter}
            onChange={(e) => setVendorFilter(e.target.value)}
            className="field-control"
          >
            <option value="all">All vendors</option>
            {vendors.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </div>
      </section>

      {overrideFeedback ? (
        <div className="well-surface px-4 py-2.5 text-[length:var(--text-sm)] text-[var(--color-ink)]" role="status">
          {overrideFeedback}
        </div>
      ) : null}

      {/* Main Reorder Table */}
      <section className="panel-surface overflow-x-auto">
        {filtered.length === 0 ? (
          <div className="p-6">
            <EmptyPanel
              title="No parts match these filters"
              reason="Try clearing the filters above, or search for something else."
              actionLabel="Reset filters"
              onAction={() => {
                setTierFilter('all');
                setVedFilter('all');
                setVendorFilter('all');
                setSearchQuery('');
              }}
            />
          </div>
        ) : (
          <table className="planner-table">
            <thead>
              <tr>
                <th>Part</th>
                <th>Suggestion</th>
                <th className="num">Score</th>
                <th className="num">Run-short risk</th>
                <th className="num">Stock / On order</th>
                <th className="num">Delivery gap</th>
                <th className="num">Order</th>
                <th className="num">Est. cost</th>
                <th>Your decision</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((item) => {
                const isEditing = editingPartId === item.part_id;
                const decision = item.override_state;
                return (
                  <tr key={item.part_id}>
                    <td>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => onSelectPart(item.part_id)}
                          className="metric-link font-mono-num font-semibold"
                        >
                          {item.part_id}
                        </button>
                        <StatusBadge
                          tone="neutral"
                          label={`${item.ved_class}/${item.abc_class}/${item.fsn_class}`}
                          showIcon={false}
                        />
                        {item.alias_merged ? (
                          <span
                            title={`Merged aliases: ${item.aliases.join(', ')}`}
                            className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[var(--radius-input)] badge-info text-[length:var(--text-xs)]"
                          >
                            <Link className="w-3 h-3" aria-hidden="true" />
                            <span>Alias</span>
                          </span>
                        ) : null}
                      </div>
                      <div className="text-[length:var(--text-sm)] font-medium text-[var(--color-ink)]">
                        {item.part_name}
                      </div>
                      <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                        {item.vendor_name} · used by {item.exposed_assets_count} machines
                      </div>
                      {item.budget_status ? (
                        <div className="text-[length:var(--text-xs)] text-[var(--color-status-warning)]">
                          Budget: {item.budget_status}
                        </div>
                      ) : null}
                    </td>

                    <td>
                      <div className="space-y-1">
                        <StatusBadge tone={item.traffic_light} label={item.tier} />
                        {item.override_rules.length > 0 ? (
                          <div className="text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                            Rules: {item.override_rules.join(', ')}
                          </div>
                        ) : null}
                      </div>
                    </td>

                    <td className="num font-semibold">{formatNumber(item.priority_score, 1)}</td>
                    <td className="num">{formatPercent(item.shortage_probability)}</td>
                    <td className="num">
                      <div>{item.available_stock}</div>
                      <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                        +{item.open_po_qty} on order
                      </div>
                    </td>
                    <td className="num">
                      {item.lead_time_gap != null ? `${formatNumber(item.lead_time_gap, 1)} d` : 'N/A'}
                    </td>
                    <td className="num font-semibold">{item.suggested_order_qty ?? 0}</td>
                    <td className="num">{formatCurrency(item.estimated_cost)}</td>

                    <td>
                      {isEditing ? (
                        <div className="space-y-2 min-w-[200px]">
                          <input
                            type="number"
                            min="0"
                            value={editQty}
                            onChange={(e) => setEditQty(e.target.value)}
                            aria-label={`Edited quantity for ${item.part_id}`}
                            className="field-control w-24"
                          />
                          <select
                            value={editReasonCode}
                            onChange={(e) => setEditReasonCode(e.target.value)}
                            aria-label={`Reason code for ${item.part_id}`}
                            className="field-control w-full"
                          >
                            <option value="budget_constraint">Not enough budget right now</option>
                            <option value="lead_time_dispute">Supplier gave a different delivery date</option>
                            <option value="stock_verified">Stock verified on the shelf</option>
                            <option value="asset_scheduled">Machine scheduled for a full service</option>
                            <option value="low_criticality_defer">Not urgent — can wait</option>
                            <option value="other">Other</option>
                          </select>
                          <input
                            type="text"
                            value={editReason}
                            onChange={(e) => setEditReason(e.target.value)}
                            placeholder="Reason for adjustment"
                            aria-label={`Reason for ${item.part_id}`}
                            className="field-control w-full"
                          />
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              disabled={savingPartId === item.part_id}
                              onClick={() =>
                                void handleDecision(
                                  item,
                                  'edit',
                                  Number(editQty || 0),
                                  editReason,
                                  editReasonCode
                                )
                              }
                              className="btn-primary"
                            >
                              Save
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingPartId(null)}
                              className="btn-secondary"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-1.5">
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              disabled={savingPartId === item.part_id}
                              onClick={() => void handleDecision(item, 'approve')}
                              className="btn-secondary"
                              title="Approve suggested quantity"
                            >
                              <Check className="w-4 h-4 text-[var(--color-status-healthy)]" aria-hidden="true" />
                              <span>Approve</span>
                            </button>
                            <button
                              type="button"
                              disabled={savingPartId === item.part_id}
                              onClick={() => {
                                setEditingPartId(item.part_id);
                                setEditQty(String(item.suggested_order_qty ?? 0));
                                setEditReason(decision?.reason ?? '');
                              }}
                              className="btn-secondary"
                              title="Edit quantity"
                            >
                              <Edit3 className="w-4 h-4" aria-hidden="true" />
                              <span>Edit</span>
                            </button>
                            <button
                              type="button"
                              disabled={savingPartId === item.part_id}
                              onClick={() => void handleDecision(item, 'reject')}
                              className="btn-secondary"
                              title="Reject recommendation"
                            >
                              <X className="w-4 h-4 text-[var(--color-status-critical)]" aria-hidden="true" />
                              <span>Reject</span>
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                onAskAI(
                                  `Why is ${item.part_id} (${item.part_name}) in tier "${item.tier}" with suggested qty ${item.suggested_order_qty ?? 0}?`,
                                  item.part_id
                                )
                              }
                              className="btn-secondary"
                              aria-label={`Ask AI about ${item.part_id}`}
                            >
                              <Bot className="w-4 h-4" aria-hidden="true" />
                            </button>
                          </div>
                          {decision ? (
                            <div className="text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
                              Saved: <span className="font-medium">{decision.action}</span>
                              {decision.edited_qty != null ? ` (${decision.edited_qty} units)` : ''}
                            </div>
                          ) : null}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      {/* Audit log & Override feedback loop */}
      {data.recent_audit_log.length > 0 ? (
        <section className="panel-surface p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
              Your recent decisions (saved in the session log)
            </h2>
            {data.override_feedback?.by_ved_class ? (
              <div className="flex flex-wrap gap-2 text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                {(['V', 'E', 'D'] as const).map((ved) => {
                  const row = data.override_feedback?.by_ved_class?.[ved];
                  if (!row || row.total === 0) return null;
                  return (
                    <span key={ved} className="well-surface px-2 py-0.5">
                      Importance {ved}: changed {formatPercent(row.override_rate, 0)} ({row.overridden}/{row.total})
                    </span>
                  );
                })}
              </div>
            ) : null}
          </div>

          {data.override_feedback?.disagreement_flags &&
          data.override_feedback.disagreement_flags.length > 0 ? (
            <div className="space-y-1.5">
              {data.override_feedback.disagreement_flags.map((flag) => (
                <div
                  key={flag.part_id}
                  className="well-surface px-3 py-2 text-[length:var(--text-xs)] text-[var(--color-ink-2)] flex items-center justify-between gap-2"
                >
                  <span>
                    <strong className="font-mono-num">{flag.part_id}</strong>: {flag.note}
                  </span>
                  <span className="font-mono-num text-[var(--color-status-warning)] shrink-0">
                    Try weight {flag.suggested_priority_delta}
                  </span>
                </div>
              ))}
            </div>
          ) : null}

          <div className="overflow-x-auto">
            <table className="planner-table">
              <thead>
                <tr>
                  <th>Part</th>
                  <th>Action</th>
                  <th className="num">Edited qty</th>
                  <th>Reason</th>
                  <th>Note</th>
                  <th>Planner</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_audit_log.slice(0, 6).map((rec, i) => (
                  <tr key={rec.id ?? i}>
                    <td className="font-mono-num">
                      <button
                        type="button"
                        onClick={() => onSelectPart(rec.part_id)}
                        className="metric-link"
                      >
                        {rec.part_id}
                      </button>
                    </td>
                    <td>{rec.action}</td>
                    <td className="num">{rec.edited_qty ?? 'Default'}</td>
                    <td className="font-mono-num text-[length:var(--text-xs)]">{rec.reason_code ?? 'other'}</td>
                    <td>{rec.reason}</td>
                    <td>{rec.planner_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <ActionFooter
        headline="Finish your order list, or check machine crew limits"
        guidance="Your approvals and edits are saved in a decision log. The original data files are never changed."
        primaryLabel="Check machine priority"
        onPrimaryAction={() => onNavigate('/assets')}
        aiPrompt="Which 'Order now' parts will arrive too late, and how do I speed them up?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
