import { useEffect, useState } from 'react';
import { Bot, Wrench } from 'lucide-react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCurrency, formatNumber, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type {
  AssetDetailResponse,
  AssetsListResponse,
  WorkspaceRoute,
} from '../types/planner';

interface AssetPriorityProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

type SensorKey = 'vibration_mean' | 'pressure_mean' | 'volt_mean' | 'rotate_mean';

const SENSOR_LABELS: Record<SensorKey, string> = {
  vibration_mean: 'Vibration (mm/s)',
  pressure_mean: 'Pressure (bar)',
  volt_mean: 'Voltage (V)',
  rotate_mean: 'Rotation (RPM)',
};

export function AssetPriority({
  onNavigate,
  onSelectPart,
  onAskAI,
}: AssetPriorityProps) {
  const [listData, setListData] = useState<AssetsListResponse | null>(null);
  const [selectedAssetId, setSelectedAssetId] = useState<number | null>(null);
  const [detail, setDetail] = useState<AssetDetailResponse | null>(null);
  const [crewHours, setCrewHours] = useState<number>(40);
  const [sensorKey, setSensorKey] = useState<SensorKey>('vibration_mean');
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadList = (hours: number) => {
    setLoading(true);
    setError(null);
    plannerApi
      .getAssets(hours)
      .then((res) => {
        setListData(res);
        setLoading(false);
        if (res.items.length > 0 && selectedAssetId == null) {
          setSelectedAssetId(res.items[0].asset_id);
        }
      })
      .catch((err: Error) => {
        setError(err.message);
        setLoading(false);
      });
  };

  useEffect(() => {
    loadList(crewHours);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (selectedAssetId == null) return;
    let cancelled = false;
    setDetailLoading(true);
    plannerApi
      .getAssetDetail(selectedAssetId)
      .then((res) => {
        if (!cancelled) {
          setDetail(res);
          setDetailLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedAssetId]);

  if (loading && !listData) return <LoadingPanel label="Checking machine health and crew time..." />;
  if (error && !listData) return <ErrorPanel message={error} onRetry={() => loadList(crewHours)} />;
  if (!listData || listData.items.length === 0) {
    return (
      <EmptyPanel
        title="No assets returned"
        reason="The asset priority service returned no equipment records."
        actionLabel="Reload assets"
        onAction={() => loadList(crewHours)}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-1">
          <h1 className="text-[var(--color-ink)]">
            Machines to fix
          </h1>
          <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
            Machines ranked by how soon they need attention. We also check whether the parts
            and crew time are on hand to do the work.
          </p>
        </div>

        {/* Crew capacity slider */}
        <div className="panel-surface px-4 py-3 flex flex-col gap-2 sm:min-w-[300px]">
          <div className="flex items-center justify-between text-[length:var(--text-xs)]">
            <span className="font-medium text-[var(--color-ink)]">Crew hours available per week</span>
            <span className="font-mono-num text-[var(--color-ink)]">
              {formatNumber(listData.crew_hours_used, 1)} / {crewHours} hrs
            </span>
          </div>
          <div className="flex items-center gap-3">
            <input
              type="range"
              min="8"
              max="120"
              step="4"
              value={crewHours}
              aria-label="Weekly crew hours limit"
              onChange={(e) => setCrewHours(Number(e.target.value))}
              className="flex-1 accent-[var(--color-accent-2)]"
            />
            <button
              type="button"
              onClick={() => loadList(crewHours)}
              className="btn-secondary"
            >
              Apply
            </button>
          </div>
        </div>
      </div>

      {/* Main split: ranked list + deep dive */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        {/* Ranked Asset Table */}
        <section className="panel-surface xl:col-span-7 overflow-x-auto">
          <table className="planner-table">
            <thead>
              <tr>
                <th>Machine</th>
                <th className="num">Urgency</th>
                <th className="num">Failure risk</th>
                <th>Part needed</th>
                <th>Can we do it?</th>
              </tr>
            </thead>
            <tbody>
              {listData.items.slice(0, 20).map((asset) => {
                const isSelected = asset.asset_id === selectedAssetId;
                return (
                  <tr
                    key={asset.asset_id}
                    onClick={() => setSelectedAssetId(asset.asset_id)}
                    className={`interactive-row ${isSelected ? 'bg-[var(--color-paper-2)]' : ''}`}
                  >
                    <td>
                      <div className="flex items-center gap-2">
                        <span className="font-mono-num font-semibold text-[var(--color-ink)]">
                          Machine {asset.asset_id}
                        </span>
                        <StatusBadge
                          tone="neutral"
                          label={`Group ${asset.criticality}`}
                          showIcon={false}
                        />
                      </div>
                      <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                        {asset.line_id}, {asset.model}, {formatNumber(asset.estimated_crew_hours, 1)} crew hrs
                      </div>
                    </td>

                    <td className="num font-semibold">
                      {formatNumber(asset.maintenance_priority_score, 1)}
                    </td>

                    <td className="num">
                      <div>{formatNumber(asset.failure_risk_index, 2)}</div>
                      <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                        ML model {asset.ml_failure_score != null ? formatNumber(asset.ml_failure_score, 2) : 'N/A'}
                      </div>
                    </td>

                    <td onClick={(e) => e.stopPropagation()}>
                      {asset.required_part_id ? (
                        <button
                          type="button"
                          onClick={() => onSelectPart(asset.required_part_id!)}
                          className="metric-link font-mono-num text-[length:var(--text-xs)]"
                        >
                          {asset.required_part_id} ({asset.required_qty ?? 1})
                        </button>
                      ) : (
                        <span className="text-[length:var(--text-xs)] text-[var(--color-muted)]">None</span>
                      )}
                    </td>

                    <td>
                      <div className="space-y-1">
                        <StatusBadge tone={asset.traffic_light} label={asset.availability_status} />
                        <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                          {asset.crew_schedule_status}
                        </div>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>

        {/* Asset Deep Dive */}
        <section className="panel-surface p-5 xl:col-span-5 space-y-5 min-w-0">
          {detailLoading ? (
            <LoadingPanel label="Loading sensor history and notes..." />
          ) : detail ? (
            <>
              <div className="flex items-start justify-between gap-3 pb-3 border-b border-[var(--color-rule)]">
                <div>
                  <div className="flex items-center gap-2">
                    <Wrench className="w-4 h-4 text-[var(--color-accent-2)]" aria-hidden="true" />
                    <h2 className="text-[length:var(--text-lg)] font-semibold text-[var(--color-ink)]">
                      Machine {detail.asset.asset_id} ({detail.asset.model})
                    </h2>
                  </div>
                  <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                    Line {detail.asset.line_id}, {detail.age} years old, downtime cost {formatCurrency(detail.downtime_cost_per_hr)}/hr
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    onAskAI(
                      `Why is machine ${detail.asset.asset_id} marked ${detail.asset.availability_status}, and what parts does it need?`,
                      detail.asset.required_part_id
                    )
                  }
                  className="btn-secondary"
                >
                  <Bot className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>Ask AI</span>
                </button>
              </div>

              {/* Rule-based vs ML comparison */}
              <div className="well-surface p-3.5 space-y-2">
                <div className="flex items-center justify-between text-[length:var(--text-sm)]">
                  <span className="font-medium text-[var(--color-ink)]">Simple check vs. computer model</span>
                  <span className="font-mono-num">
                    {formatNumber(detail.score_comparison.heuristic_risk_index, 2)} vs{' '}
                    {detail.score_comparison.ml_failure_score != null
                      ? formatNumber(detail.score_comparison.ml_failure_score, 2)
                      : 'N/A'}
                  </span>
                </div>
                <p className="text-[length:var(--text-xs)] text-[var(--color-ink-2)]">
                  {detail.score_comparison.explanation}
                </p>
                {detail.asset.scheduling_constraint_reason ? (
                  <p className="text-[length:var(--text-xs)] text-[var(--color-status-warning)] font-medium">
                    Why it’s stuck: {detail.asset.scheduling_constraint_reason}
                  </p>
                ) : null}
              </div>

              {/* Sensor trend single-axis selector */}
              <div className="space-y-2 min-w-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-[length:var(--text-sm)] font-semibold text-[var(--color-ink)]">
                    Sensor readings over time
                  </h3>
                  <div className="flex flex-wrap gap-1">
                    {(Object.keys(SENSOR_LABELS) as SensorKey[]).map((key) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setSensorKey(key)}
                        className={`px-2 py-1 rounded-[var(--radius-input)] text-[length:var(--text-xs)] cursor-pointer ${
                          sensorKey === key
                            ? 'bg-[var(--color-board)] text-[var(--color-board-type)]'
                            : 'bg-[var(--color-paper-2)] text-[var(--color-ink-2)]'
                        }`}
                      >
                        {key.replace('_mean', '')}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="h-44 w-full min-w-0">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={detail.sensor_trends} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                      <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                      <XAxis dataKey="date" tick={{ fill: 'var(--color-muted)', fontSize: 10 }} />
                      <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 10 }} width={40} />
                      <Tooltip />
                      <Line
                        type="monotone"
                        dataKey={sensorKey}
                        name={SENSOR_LABELS[sensorKey]}
                        stroke="var(--color-chart-primary)"
                        strokeWidth={2}
                        dot={false}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Required parts */}
              <div className="space-y-2">
                <h3 className="text-[length:var(--text-sm)] font-semibold text-[var(--color-ink)]">
                  Parts needed for the repair
                </h3>
                {detail.required_parts.map((rp) => (
                  <div
                    key={rp.part_id}
                    className="well-surface p-3 flex items-center justify-between gap-2"
                  >
                    <div>
                      <button
                        type="button"
                        onClick={() => onSelectPart(rp.part_id)}
                        className="metric-link font-mono-num text-[length:var(--text-sm)] font-semibold"
                      >
                        {rp.part_id} {rp.part_name}
                      </button>
                      <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                        Need {rp.repair_qty}. In stock {rp.available_stock}. On order {rp.open_po_qty}.
                      </div>
                    </div>
                    <StatusBadge tone={rp.traffic_light} label={rp.stock_status} />
                  </div>
                ))}
              </div>

              {/* Recent notes */}
              {detail.recent_notes.length > 0 ? (
                <div className="space-y-2">
                  <h3 className="text-[length:var(--text-sm)] font-semibold text-[var(--color-ink)]">
                    Recent technician notes
                  </h3>
                  {detail.recent_notes.slice(0, 3).map((n) => (
                    <div key={n.note_id} className="well-surface p-2.5 text-[length:var(--text-xs)] space-y-1">
                      <div className="flex justify-between text-[var(--color-muted)] font-mono-num">
                        <span>[{n.note_id}]</span>
                        <span>{n.date}</span>
                      </div>
                      <p className="text-[var(--color-ink-2)]">{n.text}</p>
                    </div>
                  ))}
                </div>
              ) : null}
            </>
          ) : null}
        </section>
      </div>

      <ActionFooter
        headline="Get the missing parts moving"
        guidance="Machines marked Blocked or Constrained are likely to fail, but their repairs can't finish until the parts arrive or more crew time frees up."
        primaryLabel="Test rush options in the simulator"
        onPrimaryAction={() => onNavigate('/what-if')}
        aiPrompt="Which high-risk machines are stuck because parts are missing right now?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
