import { useEffect, useState } from 'react';
import { AlertTriangle, ShieldCheck } from 'lucide-react';
import {
  CartesianGrid,
  Legend,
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
import type { BacktestResponse, WorkspaceRoute } from '../types/planner';

interface ImpactBacktestProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function ImpactBacktest({ onNavigate, onAskAI }: ImpactBacktestProps) {
  const [data, setData] = useState<BacktestResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    plannerApi
      .getBacktest()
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

  if (loading) return <LoadingPanel label="Running rolling-origin policy backtest and RAG evaluation..." />;
  if (error) return <ErrorPanel message={error} onRetry={load} />;
  if (!data) {
    return (
      <EmptyPanel
        title="No backtest results available"
        reason="The backtest endpoint returned an empty payload."
        actionLabel="Reload backtest"
        onAction={load}
      />
    );
  }

  const hm = data.heuristic_metrics;

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-[length:var(--text-2xl)] font-semibold text-[var(--color-ink)]">
          Impact and Backtest
        </h1>
        <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
          Leakage-free evaluation across {data.eval_window_days}-day forward windows (flag threshold{' '}
          {formatNumber(data.flag_threshold, 2)}, top-K {data.capacity_k}).
        </p>
      </div>

      {/* Honest benchmark disclaimer */}
      <div className="well-surface px-4 py-3 text-[length:var(--text-xs)] text-[var(--color-ink-2)] flex items-start gap-2">
        <AlertTriangle className="w-4 h-4 text-[var(--color-status-warning)] shrink-0 mt-0.5" aria-hidden="true" />
        <span>{data.disclaimer}</span>
      </div>

      {/* Failure Prediction Metrics */}
      <section className="panel-surface grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--color-rule)]">
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Precision@{data.capacity_k}</div>
          <div className="font-mono-num text-[length:var(--text-2xl)] font-semibold">
            {formatPercent(hm.precision_at_k, 1)}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Base failure rate {formatPercent(hm.base_rate, 1)}
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Recall@{data.capacity_k}</div>
          <div className="font-mono-num text-[length:var(--text-2xl)] font-semibold">
            {formatPercent(hm.recall_at_k, 1)}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            {hm.events_on_flagged} / {hm.total_failure_events} failure events on flagged
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Confusion (TP / FP / FN / TN)</div>
          <div className="font-mono-num text-[length:var(--text-lg)] font-semibold">
            {hm.tp} / {hm.fp} / {hm.fn} / {hm.tn}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Precision {formatPercent(hm.precision, 1)}, Recall {formatPercent(hm.recall, 1)}
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Heuristic vs. ML AUC</div>
          <div className="font-mono-num text-[length:var(--text-lg)] font-semibold">
            {data.ml_comparison?.heuristic_auc != null ? formatNumber(data.ml_comparison.heuristic_auc, 3) : 'N/A'} vs{' '}
            {data.ml_comparison?.ml_auc != null ? formatNumber(data.ml_comparison.ml_auc, 3) : 'N/A'}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            {data.ml_comparison?.notes || 'HistGradientBoosting baseline'}
          </div>
        </div>
      </section>

      {/* Rolling-Origin 3-Policy Comparison (Historical Mean vs Min/Max vs Planner MC ROP) */}
      <div className="grid grid-cols-1 2xl:grid-cols-12 gap-6">
        <section className="panel-surface p-5 2xl:col-span-6 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Cumulative stockouts across rolling windows (3 policies)
          </h2>
          <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Historical Mean vs Standard Min/Max vs Planner Risk-Uplifted + MC ROP
          </p>
          <div className="h-60 w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={
                  data.cumulative_stockouts && data.cumulative_stockouts.length > 0
                    ? data.cumulative_stockouts
                    : data.rolling_windows.map((w) => ({
                        cutoff_date: w.cutoff_date,
                        policy_a_cum_stockouts: w.policy_a_stockouts,
                        policy_c_minmax_cum_stockouts: w.policy_c_minmax_stockouts ?? 0,
                        policy_b_cum_stockouts: w.policy_b_stockouts,
                      }))
                }
                margin={{ top: 8, right: 12, left: 0, bottom: 0 }}
              >
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="cutoff_date" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
                <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
                <Tooltip />
                <Legend />
                <Line type="monotone" dataKey="policy_a_cum_stockouts" name="Historical Mean" stroke="var(--color-chart-muted)" strokeWidth={2} />
                <Line type="monotone" dataKey="policy_c_minmax_cum_stockouts" name="Standard Min/Max" stroke="var(--color-status-warning)" strokeWidth={2} />
                <Line type="monotone" dataKey="policy_b_cum_stockouts" name="Planner MC ROP" stroke="var(--color-chart-primary)" strokeWidth={2.5} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel-surface p-5 2xl:col-span-6 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Rolling cutoff 3-policy ledger (stockouts, expedite cost, exposure)
          </h2>
          <div className="overflow-x-auto">
            <table className="planner-table">
              <thead>
                <tr>
                  <th>Cutoff</th>
                  <th className="num">Hist Mean</th>
                  <th className="num">Min/Max</th>
                  <th className="num">Planner ROP</th>
                  <th className="num">Expedite (A / C / B)</th>
                </tr>
              </thead>
              <tbody>
                {data.rolling_windows.map((w) => (
                  <tr key={w.cutoff_date}>
                    <td className="font-mono-num whitespace-nowrap">{w.cutoff_date}</td>
                    <td className="num whitespace-nowrap">{w.policy_a_stockouts}</td>
                    <td className="num whitespace-nowrap">{w.policy_c_minmax_stockouts ?? 0}</td>
                    <td className="num font-semibold whitespace-nowrap">{w.policy_b_stockouts}</td>
                    <td className="num font-mono-num whitespace-nowrap text-[length:var(--text-xs)]">
                      {formatCurrency(w.policy_a_expedite_cost ?? 0)} / {formatCurrency(w.policy_c_minmax_expedite_cost ?? 0)} /{' '}
                      <span className="font-semibold text-[var(--color-ink)]">{formatCurrency(w.policy_b_expedite_cost ?? 0)}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.policy_summary && data.policy_summary.policy_b_stockouts_mean != null ? (
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)] font-mono-num">
              Mean ± std stockouts per window. Hist Mean: {String(data.policy_summary.policy_a_stockouts_mean)} ±{' '}
              {String(data.policy_summary.policy_a_stockouts_std)} | Min/Max: {String(data.policy_summary.policy_c_minmax_stockouts_mean)} ±{' '}
              {String(data.policy_summary.policy_c_minmax_stockouts_std)} | Planner ROP:{' '}
              <span className="text-[var(--color-ink)] font-semibold">
                {String(data.policy_summary.policy_b_stockouts_mean)} ± {String(data.policy_summary.policy_b_stockouts_std)}
              </span>
            </div>
          ) : null}
        </section>
      </div>

      {/* RAG Grounding & Retrieval Ablation (BM25 vs Dense vs Hybrid) */}
      <section className="panel-surface p-5 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-5 h-5 text-[var(--color-status-healthy)] shrink-0" aria-hidden="true" />
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            AI Assistant RAG ablation and grounding ({data.rag_eval.golden_set_size}-question golden set)
          </h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Hybrid RRF Recall@5</div>
            <div className="font-mono-num text-[length:var(--text-xl)] font-semibold">
              {formatPercent(data.rag_eval.recall_at_k, 1)}
            </div>
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)] font-mono-num">
              BM25 {formatPercent(data.rag_eval.bm25_recall_at_k ?? 0, 1)} · Dense {formatPercent(data.rag_eval.dense_recall_at_k ?? 0, 1)}
            </div>
          </div>
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Citation coverage</div>
            <div className="font-mono-num text-[length:var(--text-xl)] font-semibold">
              {formatPercent(data.rag_eval.citation_coverage, 1)}
            </div>
          </div>
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Numeric groundedness</div>
            <div className="font-mono-num text-[length:var(--text-xl)] font-semibold">
              {formatPercent(data.rag_eval.groundedness_rate, 1)}
            </div>
          </div>
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Prompt-injection safety</div>
            <div className="font-mono-num text-[length:var(--text-xl)] font-semibold">
              {formatPercent(data.rag_eval.prompt_injection_pass_rate, 1)}
            </div>
          </div>
        </div>
      </section>

      <ActionFooter
        headline="Inspect current inventory health or supplier risk next"
        guidance="All backtest scores strictly isolate pre-cutoff features from forward evaluation windows."
        primaryLabel="Open Inventory Health"
        onPrimaryAction={() => onNavigate('/inventory')}
        aiPrompt="Summarize the backtest comparison between Policy A and Policy B."
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
