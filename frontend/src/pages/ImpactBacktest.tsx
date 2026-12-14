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

  if (loading) return <LoadingPanel label="Checking how well the plan would have worked..." />;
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
        <h1 className="text-[var(--color-ink)]">
          Impact and Backtest
        </h1>
        <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
          We replayed the last {data.eval_window_days} days to see how well the planner's picks
          would have worked. Each step only uses information known at that time.
        </p>
      </div>

      {/* Honest benchmark disclaimer */}
      <div className="well-surface px-4 py-3 text-[length:var(--text-xs)] text-[var(--color-ink-2)] flex items-start gap-2">
        <AlertTriangle className="w-4 h-4 text-[var(--color-status-warning)] shrink-0 mt-0.5" aria-hidden="true" />
        <span>{data.disclaimer}</span>
      </div>

      {/* How well did failure flags work? */}
      <section className="panel-surface grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--color-rule)]">
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Flagged machines that really failed (Precision@{data.capacity_k})
          </div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {formatPercent(hm.precision_at_k, 1)}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Machines usually fail only {formatPercent(hm.base_rate, 1)} of the time
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Real failures we caught (Recall@{data.capacity_k})
          </div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {formatPercent(hm.recall_at_k, 1)}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Caught {hm.events_on_flagged} of {hm.total_failure_events} failure events
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Right calls vs. mistakes
          </div>
          <div className="figure-display text-[length:var(--text-lg)]">
            {hm.tp} / {hm.fp} / {hm.fn} / {hm.tn}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Hits / false alarms / misses / correct passes
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Rule-based score vs. ML score (AUC)
          </div>
          <div className="figure-display text-[length:var(--text-lg)]">
            {data.ml_comparison?.heuristic_auc != null ? formatNumber(data.ml_comparison.heuristic_auc, 3) : 'N/A'} vs{' '}
            {data.ml_comparison?.ml_auc != null ? formatNumber(data.ml_comparison.ml_auc, 3) : 'N/A'}
          </div>
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            {data.ml_comparison?.notes || 'Machine-learning comparison'}
          </div>
        </div>
      </section>

      {/* Rolling-Origin 3-Policy Comparison (Historical Mean vs Min/Max vs Planner MC ROP) */}
      <div className="grid grid-cols-1 2xl:grid-cols-12 gap-6">
        <section className="panel-surface p-5 2xl:col-span-6 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Total stockouts over time (3 buying rules)
          </h2>
          <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Buying the monthly average vs. a fixed min/max rule vs. this planner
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
                <Line type="monotone" dataKey="policy_a_cum_stockouts" name="Buy monthly average" stroke="var(--color-chart-muted)" strokeWidth={2} />
                <Line type="monotone" dataKey="policy_c_minmax_cum_stockouts" name="Fixed min/max rule" stroke="var(--color-status-warning)" strokeWidth={2} />
                <Line type="monotone" dataKey="policy_b_cum_stockouts" name="This planner" stroke="var(--color-chart-primary)" strokeWidth={2.5} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel-surface p-5 2xl:col-span-6 space-y-3 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Results by test period
          </h2>
          <div className="overflow-x-auto">
            <table className="planner-table">
              <thead>
                <tr>
                  <th>Period ending</th>
                  <th className="num">Average rule</th>
                  <th className="num">Min/max rule</th>
                  <th className="num">Planner</th>
                  <th className="num">Rush-order cost (avg / min-max / planner)</th>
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
              Average stockouts per period. Average rule: {String(data.policy_summary.policy_a_stockouts_mean)} (varies{' '}
              ±{String(data.policy_summary.policy_a_stockouts_std)}) | Min/max rule: {String(data.policy_summary.policy_c_minmax_stockouts_mean)} (±{' '}
              {String(data.policy_summary.policy_c_minmax_stockouts_std)}) | Planner:{' '}
              <span className="text-[var(--color-ink)] font-semibold">
                {String(data.policy_summary.policy_b_stockouts_mean)} ± {String(data.policy_summary.policy_b_stockouts_std)}
              </span>
            </div>
          ) : null}
        </section>
      </div>

      {/* How accurate is the AI assistant? */}
      <section className="panel-surface p-5 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-5 h-5 text-[var(--color-status-healthy)] shrink-0" aria-hidden="true" />
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            AI assistant checks ({data.rag_eval.golden_set_size} test questions)
          </h2>
        </div>
        <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">We ask the assistant known questions and check that answers are right, show sources, and resist tricks.</p>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Finds the right answer (Top 5)</div>
            <div className="figure-display text-[length:var(--text-xl)]">
              {formatPercent(data.rag_eval.recall_at_k, 1)}
            </div>
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)] font-mono-num">
              Simple search {formatPercent(data.rag_eval.bm25_recall_at_k ?? 0, 1)} · Meaning-based search {formatPercent(data.rag_eval.dense_recall_at_k ?? 0, 1)}
            </div>
          </div>
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Answers show a source</div>
            <div className="figure-display text-[length:var(--text-xl)]">
              {formatPercent(data.rag_eval.citation_coverage, 1)}
            </div>
          </div>
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Numbers match the data</div>
            <div className="figure-display text-[length:var(--text-xl)]">
              {formatPercent(data.rag_eval.groundedness_rate, 1)}
            </div>
          </div>
          <div className="well-surface p-3 space-y-1">
            <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Resists trick questions</div>
            <div className="figure-display text-[length:var(--text-xl)]">
              {formatPercent(data.rag_eval.prompt_injection_pass_rate, 1)}
            </div>
          </div>
        </div>
      </section>

      <ActionFooter
        headline="Now check today's stock and supplier risk"
        guidance="These checks use only past data. They cannot prove future savings, but they show whether the plan would have helped before."
        primaryLabel="Open stock health"
        onPrimaryAction={() => onNavigate('/inventory')}
        aiPrompt="In simple words, did this planner beat the simpler buying rules in the test?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
