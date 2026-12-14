import { useEffect, useRef, useState } from 'react';
import { FlaskConical, Play, RotateCcw, ShieldCheck } from 'lucide-react';
import { formatCurrency, formatNumber, formatPercent, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type {
  PartSummary,
  ScenarioPreset,
  SimulateResponse,
  WorkspaceRoute,
} from '../types/planner';

interface WhatIfSimulatorProps {
  initialPartId?: string | null;
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function WhatIfSimulator({
  initialPartId,
  onNavigate,
  onSelectPart,
  onAskAI,
}: WhatIfSimulatorProps) {
  const [presets, setPresets] = useState<ScenarioPreset[]>([]);
  const [parts, setParts] = useState<PartSummary[]>([]);
  const [loadingInit, setLoadingInit] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SimulateResponse | null>(null);

  // Simulation controls
  const [selectedPresetId, setSelectedPresetId] = useState<string>('');
  const [partId, setPartId] = useState<string>(initialPartId ?? 'PRT-101');
  const [vendorDelayDays, setVendorDelayDays] = useState<number>(0);
  const [demandMultiplier, setDemandMultiplier] = useState<number>(1.0);
  const [orderQtyOverride, setOrderQtyOverride] = useState<string>('');
  const [onHandOverride, setOnHandOverride] = useState<string>('');
  const [expedite, setExpedite] = useState<boolean>(false);

  useEffect(() => {
    if (initialPartId) setPartId(initialPartId);
  }, [initialPartId]);

  const initRef = useRef(false);

  useEffect(() => {
    if (initRef.current) return;
    initRef.current = true;
    Promise.all([plannerApi.getScenarios(), plannerApi.getParts()])
      .then(([scRes, pRes]) => {
        setPresets(scRes.scenarios);
        setParts(pRes.items);
        const defaultPart = initialPartId ?? pRes.items[0]?.part_id ?? 'PRT-101';
        setPartId(defaultPart);
        setLoadingInit(false);
        return plannerApi.simulate({
          part_id: defaultPart,
          vendor_delay_days: 10,
          demand_multiplier: 1.0,
          expedite: false,
        });
      })
      .then((simRes) => {
        setResult(simRes);
      })
      .catch((err: Error) => {
        setError(err.message);
        setLoadingInit(false);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function runSimulation(overridePresetId?: string) {
    setRunning(true);
    setError(null);
    const presetToUse = overridePresetId !== undefined ? overridePresetId : selectedPresetId;
    try {
      const res = await plannerApi.simulate({
        scenario_id: presetToUse || null,
        part_id: partId || null,
        vendor_delay_days: vendorDelayDays,
        demand_multiplier: demandMultiplier,
        order_qty_override: orderQtyOverride.trim() ? Number(orderQtyOverride) : null,
        on_hand_override: onHandOverride.trim() ? Number(onHandOverride) : null,
        expedite,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The test did not run. Please try again.');
    } finally {
      setRunning(false);
    }
  }

  if (loadingInit) return <LoadingPanel label="Loading test scenarios..." />;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1">
          <h1 className="text-[var(--color-ink)]">
            What if…?
          </h1>
          <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
            Ask “what happens if…” before you decide. Change delivery delays, demand, or stock
            and see the impact right away. Nothing here changes real data.
          </p>
        </div>

        <div className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[var(--radius-input)] badge-green text-[length:var(--text-xs)]">
          <ShieldCheck className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>
            {result && !result.baseline_mutated
              ? 'Safe to test. Real data is not changed'
              : 'Test mode. Nothing is saved'}
          </span>
        </div>
      </div>

      {/* Preset scenarios */}
      <section className="panel-surface p-4 space-y-3">
        <div className="flex items-center gap-2">
          <FlaskConical className="w-4 h-4 text-[var(--color-accent-2)]" aria-hidden="true" />
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Try an example
          </h2>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {presets.map((sc) => {
            const active = selectedPresetId === sc.id;
            return (
              <button
                key={sc.id}
                type="button"
                onClick={() => {
                  setSelectedPresetId(sc.id);
                  if (sc.part_id) setPartId(sc.part_id);
                  setVendorDelayDays(0);
                  setDemandMultiplier(1.0);
                  setOrderQtyOverride('');
                  setOnHandOverride('');
                  setExpedite(false);
                  void runSimulation(sc.id);
                }}
                className={`text-left p-3 rounded-[var(--radius-input)] border cursor-pointer ${
                  active
                    ? 'bg-[var(--color-board)] text-[var(--color-board-type)] border-[var(--color-board)]'
                    : 'bg-[var(--color-paper)] text-[var(--color-ink)] border-[var(--color-rule)] hover:border-[var(--color-accent-2)]'
                }`}
              >
                <div className="font-mono-num text-[length:var(--text-xs)] font-semibold">{sc.id}</div>
                <div className="text-[length:var(--text-sm)]">{sc.description}</div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Custom parameters */}
      <section className="panel-surface p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Or set your own situation
          </h2>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => {
                setSelectedPresetId('');
                setVendorDelayDays(0);
                setDemandMultiplier(1.0);
                setOrderQtyOverride('');
                setOnHandOverride('');
                setExpedite(false);
              }}
              className="btn-secondary"
            >
              <RotateCcw className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>Clear</span>
            </button>
            <button
              type="button"
              disabled={running}
              onClick={() => void runSimulation()}
              className="btn-primary"
            >
              <Play className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>{running ? 'Simulating...' : 'Run simulation'}</span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <div className="space-y-1">
            <label htmlFor="sim-part" className="block text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
              Pick a part
            </label>
            <select
              id="sim-part"
              value={partId}
              onChange={(e) => {
                setSelectedPresetId('');
                setPartId(e.target.value);
              }}
              className="field-control w-full"
            >
              {parts.map((p) => (
                <option key={p.part_id} value={p.part_id}>
                  {p.part_id} {p.part_name}
                </option>
              ))}
            </select>
          </div>

          <label className="space-y-1 text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
            <div className="flex justify-between">
              <span>Supplier delay (days)</span>
              <span className="font-mono-num">
                {vendorDelayDays >= 0 ? `+${vendorDelayDays}` : vendorDelayDays} d
              </span>
            </div>
            <input
              type="range"
              min="-15"
              max="45"
              step="1"
              value={vendorDelayDays}
              onChange={(e) => {
                setSelectedPresetId('');
                setVendorDelayDays(Number(e.target.value));
              }}
              className="w-full accent-[var(--color-accent-2)]"
            />
          </label>

          <label className="space-y-1 text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
            <div className="flex justify-between">
              <span>How much demand changes</span>
              <span className="font-mono-num">{formatNumber(demandMultiplier, 2)}x</span>
            </div>
            <input
              type="range"
              min="0.5"
              max="2.5"
              step="0.1"
              value={demandMultiplier}
              onChange={(e) => {
                setSelectedPresetId('');
                setDemandMultiplier(Number(e.target.value));
              }}
              className="w-full accent-[var(--color-accent-2)]"
            />
          </label>

          <div className="space-y-1">
            <label htmlFor="sim-qty" className="block text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
              Order quantity (optional)
            </label>
            <input
              id="sim-qty"
              type="number"
              min="0"
              value={orderQtyOverride}
              onChange={(e) => {
                setSelectedPresetId('');
                setOrderQtyOverride(e.target.value);
              }}
              placeholder="Use current order"
              className="field-control w-full"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="sim-onhand" className="block text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
              Stock on shelf (optional)
            </label>
            <input
              id="sim-onhand"
              type="number"
              min="0"
              value={onHandOverride}
              onChange={(e) => {
                setSelectedPresetId('');
                setOnHandOverride(e.target.value);
              }}
              placeholder="Use current stock"
              className="field-control w-full"
            />
          </div>

          <div className="flex items-end pb-1">
            <label className="inline-flex items-center gap-2 text-[length:var(--text-sm)] cursor-pointer">
              <input
                type="checkbox"
                checked={expedite}
                onChange={(e) => {
                  setSelectedPresetId('');
                  setExpedite(e.target.checked);
                }}
                className="accent-[var(--color-accent-2)]"
              />
              <span>Rush the delivery (faster, but costs 35% more)</span>
            </label>
          </div>
        </div>
      </section>

      {error ? <ErrorPanel message={error} onRetry={() => void runSimulation()} /> : null}

      {result ? (
        <div className="space-y-6">
          {/* Before vs After Snapshot */}
          <section className="panel-surface p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                Impact: {result.scenario_label}
              </h2>
              <StatusBadge
                tone={result.deltas.downtime_exposure_delta > 0 ? 'red' : 'green'}
                label={
                  result.deltas.downtime_exposure_delta > 0
                    ? 'Risk went up'
                    : 'Risk went down (or stayed level)'
                }
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
              <div className="well-surface p-3 space-y-1">
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Parts to order now</div>
                <div className="figure-display text-[length:var(--text-lg)]">
                  {result.before.order_now_count} to {result.after.order_now_count}
                </div>
                <div className="text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                  Change {result.deltas.order_now_delta >= 0 ? `+${result.deltas.order_now_delta}` : result.deltas.order_now_delta}
                </div>
              </div>

              <div className="well-surface p-3 space-y-1">
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Suggested spend</div>
                <div className="figure-display text-[length:var(--text-lg)]">
                  {formatCurrency(result.after.total_suggested_spend)}
                </div>
                <div className="text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                  Change {formatCurrency(result.deltas.spend_delta)}
                </div>
              </div>

              <div className="well-surface p-3 space-y-1">
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Downtime cost at risk</div>
                <div className="figure-display text-[length:var(--text-lg)]">
                  {formatCurrency(result.after.total_downtime_exposure)}
                </div>
                <div className="text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                  Change {formatCurrency(result.deltas.downtime_exposure_delta)}
                </div>
              </div>

              <div className="well-surface p-3 space-y-1">
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Chance of running short</div>
                <div className="figure-display text-[length:var(--text-lg)]">
                  {formatPercent(result.after.avg_shortage_probability)}
                </div>
                <div className="text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                  Change {formatPercent(result.deltas.shortage_prob_delta, 1)}
                </div>
              </div>

              <div className="well-surface p-3 space-y-1">
                <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Machines on hold</div>
                <div className="figure-display text-[length:var(--text-lg)]">
                  {result.before.blocked_assets_count} to {result.after.blocked_assets_count}
                </div>
                <div className="text-[length:var(--text-xs)] font-mono-num text-[var(--color-muted)]">
                  Change {result.deltas.blocked_assets_delta >= 0 ? `+${result.deltas.blocked_assets_delta}` : result.deltas.blocked_assets_delta}
                </div>
              </div>
            </div>

            {result.part_comparison ? (
              <div className="well-surface p-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectPart(result.part_comparison!.part_id)}
                    className="metric-link font-mono-num font-semibold text-[length:var(--text-sm)]"
                  >
                    {result.part_comparison.part_id} {result.part_comparison.part_name}
                  </button>
                  <span className="font-mono-num text-[length:var(--text-xs)] text-[var(--color-muted)]">
                    Suggestion level: {result.part_comparison.before_tier} to {result.part_comparison.after_tier}
                  </span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-[length:var(--text-sm)]">
                  <div>
                    Chance of running short:{' '}
                    <span className="font-mono-num font-semibold">
                      {formatPercent(result.part_comparison.before_shortage_prob)} to{' '}
                      {formatPercent(result.part_comparison.after_shortage_prob)}
                    </span>
                  </div>
                  <div>
                    Delivery gap:{' '}
                    <span className="font-mono-num font-semibold">
                      {formatNumber(result.part_comparison.before_lead_time_gap, 1)}d to{' '}
                      {formatNumber(result.part_comparison.after_lead_time_gap, 1)}d
                    </span>
                  </div>
                  <div>
                    Rush delivery cost:{' '}
                    <span className="font-mono-num font-semibold">
                      {formatCurrency(result.part_comparison.expedite_premium_cost)}
                    </span>
                  </div>
                </div>
                <p className="text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
                  {result.part_comparison.mitigation_summary}
                </p>
              </div>
            ) : null}

            <div className="text-[length:var(--text-sm)] text-[var(--color-ink)]">
              <span className="font-semibold">What we suggest: </span>
              {result.recommended_mitigation}
            </div>
          </section>

          {/* Newly critical parts */}
          {result.newly_critical_parts.length > 0 ? (
            <section className="panel-surface p-5 space-y-3">
              <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
                Parts that became urgent ({result.newly_critical_parts.length})
              </h2>
              <div className="overflow-x-auto">
                <table className="planner-table">
                  <thead>
                    <tr>
                      <th>Part</th>
                      <th>New level</th>
                      <th className="num">Chance of running short</th>
                      <th className="num">Order</th>
                      <th className="num">Est. cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.newly_critical_parts.map((p) => (
                      <tr
                        key={p.part_id}
                        className="interactive-row"
                        onClick={() => onSelectPart(p.part_id)}
                      >
                        <td className="font-mono-num font-semibold">
                          {p.part_id} {p.part_name}
                        </td>
                        <td>
                          <StatusBadge tone={p.traffic_light} label={p.tier} />
                        </td>
                        <td className="num">{formatPercent(p.shortage_probability)}</td>
                        <td className="num">{p.suggested_order_qty ?? 0}</td>
                        <td className="num">{formatCurrency(p.estimated_cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </div>
      ) : null}

      <ActionFooter
        headline="Use what you learned in the buy list"
        guidance="This was a test on a copy. Your real data and files stay unchanged."
        primaryLabel="See parts to buy"
        onPrimaryAction={() => onNavigate('/reorder')}
        aiPrompt={`What happens if ${partId} arrives ${vendorDelayDays} days late, and what should I do about it?`}
        onAskAI={(p) => onAskAI(p, partId)}
      />
    </div>
  );
}
