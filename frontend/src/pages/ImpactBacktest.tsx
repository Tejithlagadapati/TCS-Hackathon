import { useEffect, useState } from 'react';
import { AlertTriangle, ShieldCheck } from 'lucide-react';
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

      {/* Rolling-Origin Policy A vs Policy B */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <section className="panel-surface p-5 xl:col-span-6 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Policy A (Historical Mean) vs. Policy B (Risk-Uplifted + MC ROP): Stockouts
          </h2>
          <div className="h-60 w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.rolling_windows} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="cutoff_date" tick={{ fill: 'var(--color-muted)', fontSize: 11 }} />
                <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 11 }} width={36} />
                <Tooltip />
                <Legend />
                <Bar dataKey="policy_a_stockouts" name="Policy A stockouts" fill="var(--color-chart-muted)" maxBarSize={24} />
                <Bar dataKey="policy_b_stockouts" name="Policy B stockouts" fill="var(--color-chart-primary)" maxBarSize={24} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel-surface p-5 xl:col-span-6 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Rolling cutoff policy ledger
          </h2>
          <div className="overflow-x-auto">
            <table className="planner-table">
              <thead>
                <tr>
                  <th>Cutoff</th>
                  <th className="num">Policy A stockouts</th>
                  <th className="num">Policy B stockouts</th>
                  <th className="num">Policy A exposure</th>
                  <th className="num">Policy B exposure</th>
                </tr>
              </thead>
              <tbody>
                {data.rolling_windows.map((w) => (
                  <tr key={w.cutoff_date}>
                    <td className="font-mono-num">{w.cutoff_date}</td>
                    <td className="num">{w.policy_a_stockouts}</td>
                    <td className="num font-semibold">{w.policy_b_stockouts}</td>
                    <td className="num">{formatCurrency(w.policy_a_downtime_exposure)}</td>
                    <td className="num font-semibold">{formatCurrency(w.policy_b_downtime_exposure)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {/* RAG Grounding Metrics */}
      <section className="panel-surface p-5 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-5 h-5 text-[var(--color-status-healthy)] shrink-0" aria-hidden="true" />
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            AI Assistant RAG and grounding quality ({data.rag_eval.golden_set_size}-question golden set)
          </h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Retrieval Recall@K</div>
            <div className="font-mono-num text-[length:var(--text-xl)] font-semibold">
              {formatPercent(data.rag_eval.recall_at_k, 1)}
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
