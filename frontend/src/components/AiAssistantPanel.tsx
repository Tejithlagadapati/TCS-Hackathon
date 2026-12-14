import { useEffect, useRef, useState } from 'react';
import {
  BookOpen,
  Bot,
  Check,
  Copy,
  FileText,
  Send,
  ShieldCheck,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCurrency, plannerApi } from '../api/client';
import type {
  BriefResponse,
  ChatHistoryMessage,
  ChatResponse,
  RagCitation,
} from '../types/planner';
import { StatusBadge } from './StatusBadge';

interface ChatTurn {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  response?: ChatResponse;
}

interface AiAssistantPanelProps {
  geminiConfigured: boolean;
  pendingPrompt: { text: string; partId?: string | null; nonce: number } | null;
  onSelectPart: (partId: string) => void;
  onCloseMobile?: () => void;
}

const SUGGESTED_PROMPTS = [
  'Which parts face imminent stockout?',
  'Explain blocked assets with missing parts',
  'What happens if VND-01 is delayed 14 days?',
  'Summarize repeat failures from technician notes',
  'Why is PRT-101 ranked Order now?',
];

export function AiAssistantPanel({
  geminiConfigured,
  pendingPrompt,
  onSelectPart,
  onCloseMobile,
}: AiAssistantPanelProps) {
  const [turns, setTurns] = useState<ChatTurn[]>([
    {
      id: 'welcome',
      role: 'assistant',
      content:
        'Ask about spare-part shortages, reorder priorities, blocked maintenance jobs, or what-if vendor delays. Every number is computed in Python and verified against tool outputs.',
    },
  ]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [brief, setBrief] = useState<BriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [copiedBrief, setCopiedBrief] = useState(false);
  const briefDialogRef = useRef<HTMLDialogElement | null>(null);
  const lastNonceRef = useRef<number>(0);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  async function sendQuery(queryText: string, contextPartId?: string | null) {
    const trimmed = queryText.trim();
    if (!trimmed || sending) return;

    setErrorMsg(null);
    const userTurn: ChatTurn = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: trimmed,
    };

    const history: ChatHistoryMessage[] = turns
      .filter((t) => t.id !== 'welcome')
      .map((t) => ({ role: t.role, content: t.content }));

    setTurns((prev) => [...prev, userTurn]);
    setInput('');
    setSending(true);

    try {
      const res = await plannerApi.chat({
        query: trimmed,
        history,
        part_id: contextPartId ?? null,
      });
      const assistantTurn: ChatTurn = {
        id: `a-${Date.now()}`,
        role: 'assistant',
        content: res.answer,
        response: res,
      };
      setTurns((prev) => [...prev, assistantTurn]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Assistant request failed.');
    } finally {
      setSending(false);
    }
  }

  useEffect(() => {
    if (pendingPrompt && pendingPrompt.nonce !== lastNonceRef.current) {
      lastNonceRef.current = pendingPrompt.nonce;
      void sendQuery(pendingPrompt.text, pendingPrompt.partId);
    }
  }, [pendingPrompt]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [turns, sending]);

  async function openWeeklyBrief() {
    setBriefLoading(true);
    try {
      const res = await plannerApi.getBrief();
      setBrief(res);
      briefDialogRef.current?.showModal();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not load weekly brief.');
    } finally {
      setBriefLoading(false);
    }
  }

  function handleCopyBrief() {
    if (!brief) return;
    navigator.clipboard.writeText(brief.markdown);
    setCopiedBrief(true);
    setTimeout(() => setCopiedBrief(false), 2000);
  }

  function extractChartRows(miniChart: Record<string, unknown> | null): Array<{ name: string; value: number }> {
    if (!miniChart) return [];
    const data = miniChart.data ?? miniChart.items ?? miniChart.series;
    if (!Array.isArray(data)) return [];
    return data
      .slice(0, 6)
      .map((row) => {
        if (typeof row !== 'object' || row === null) return null;
        const r = row as Record<string, unknown>;
        const name = String(r.name ?? r.label ?? r.part_id ?? r.asset_id ?? '');
        const rawVal = r.value ?? r.priority_score ?? r.score ?? r.qty ?? r.shortage_probability ?? 0;
        const value = Number(rawVal);
        if (!name || Number.isNaN(value)) return null;
        return { name, value };
      })
      .filter((x): x is { name: string; value: number } => x !== null);
  }

  function renderCitations(citations: RagCitation[]) {
    if (citations.length === 0) return null;
    return (
      <div className="flex flex-wrap gap-1.5 pt-2">
        {citations.map((c) => {
          const partMatch = c.snippet.match(/PRT-\d+/);
          return (
            <button
              key={c.citation_id}
              type="button"
              onClick={() => {
                if (partMatch) onSelectPart(partMatch[0]);
              }}
              title={`${c.title}: ${c.snippet}`}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-input)] bg-[var(--color-paper-2)] text-[length:var(--text-xs)] font-mono-num text-[var(--color-ink-2)] border border-[var(--color-rule)] hover:border-[var(--color-accent-2)] cursor-pointer"
            >
              <BookOpen className="w-3 h-3 text-[var(--color-accent-2)] shrink-0" aria-hidden="true" />
              <span>[{c.citation_id}]</span>
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full bg-[var(--color-cotton)] border-l border-[var(--color-rule)]">
      {/* Header */}
      <div className="p-4 border-b border-[var(--color-rule)] space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Bot className="w-5 h-5 text-[var(--color-accent-2)] shrink-0" aria-hidden="true" />
            <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)] truncate">
              Planning Copilot
            </h2>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <StatusBadge
              tone={geminiConfigured ? 'green' : 'info'}
              label={geminiConfigured ? 'Gemini active' : 'Offline grounded'}
              showIcon={false}
            />
            {onCloseMobile ? (
              <button
                type="button"
                onClick={onCloseMobile}
                className="btn-secondary lg:hidden"
                aria-label="Close assistant panel"
              >
                <X className="w-4 h-4 shrink-0" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>

        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1 text-[length:var(--text-xs)] text-[var(--color-muted)]">
            <ShieldCheck className="w-3.5 h-3.5 text-[var(--color-status-healthy)] shrink-0" aria-hidden="true" />
            <span>Read-only, tool-grounded</span>
          </span>
          <button
            type="button"
            onClick={openWeeklyBrief}
            disabled={briefLoading}
            className="btn-secondary"
          >
            <FileText className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
            <span>{briefLoading ? 'Loading brief...' : 'Weekly brief'}</span>
          </button>
        </div>
      </div>

      {/* Suggested prompts */}
      <div className="px-4 py-2.5 border-b border-[var(--color-rule)] bg-[var(--color-paper)] flex flex-wrap gap-1.5">
        {SUGGESTED_PROMPTS.map((p) => (
          <button
            key={p}
            type="button"
            disabled={sending}
            onClick={() => void sendQuery(p)}
            className="text-left text-[length:var(--text-xs)] px-2.5 py-1 rounded-[var(--radius-pill)] bg-[var(--color-cotton)] border border-[var(--color-rule-2)] text-[var(--color-ink-2)] hover:border-[var(--color-accent-2)] hover:text-[var(--color-ink)] cursor-pointer disabled:opacity-55 disabled:cursor-not-allowed"
          >
            {p}
          </button>
        ))}
      </div>

      {/* Conversation feed */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {turns.map((turn) => {
          const chartRows = turn.response ? extractChartRows(turn.response.mini_chart) : [];
          return (
            <div
              key={turn.id}
              className={
                turn.role === 'user'
                  ? 'ml-6 p-3 rounded-[var(--radius-card)] bg-[var(--color-board)] text-[var(--color-board-type)] text-[length:var(--text-sm)]'
                  : 'mr-2 p-3.5 rounded-[var(--radius-card)] well-surface text-[length:var(--text-sm)] text-[var(--color-ink)] space-y-2'
              }
            >
              {turn.role === 'assistant' && turn.response ? (
                <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 border-b border-[var(--color-rule)]">
                  <StatusBadge
                    tone={turn.response.grounded ? 'green' : 'amber'}
                    label={turn.response.grounded ? 'Grounded' : 'Deterministic fallback'}
                  />
                  <span className="text-[length:var(--text-xs)] text-[var(--color-muted)] font-mono-num">
                    {turn.response.mode} ({turn.response.agent_steps} steps)
                  </span>
                </div>
              ) : null}

              <div className="whitespace-pre-wrap leading-relaxed">{turn.content}</div>

              {chartRows.length > 0 ? (
                <div className="h-32 w-full min-w-0 pt-2">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartRows} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                      <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                      <XAxis dataKey="name" tick={{ fill: 'var(--color-muted)', fontSize: 10 }} />
                      <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 10 }} width={30} />
                      <Tooltip />
                      <Bar dataKey="value" fill="var(--color-chart-primary)" maxBarSize={18} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : null}

              {turn.response && turn.response.structured_actions.length > 0 ? (
                <div className="pt-2 overflow-x-auto">
                  <table className="planner-table text-[length:var(--text-xs)]">
                    <thead>
                      <tr>
                        <th>Item</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {turn.response.structured_actions.slice(0, 4).map((act, idx) => {
                        const partIdVal = typeof act.part_id === 'string' ? act.part_id : null;
                        return (
                          <tr key={idx}>
                            <td>
                              {partIdVal ? (
                                <button
                                  type="button"
                                  className="metric-link font-mono-num"
                                  onClick={() => onSelectPart(partIdVal)}
                                >
                                  {partIdVal}
                                </button>
                              ) : (
                                String(act.title ?? act.asset_id ?? 'Action')
                              )}
                            </td>
                            <td>{String(act.tier ?? act.action ?? act.summary ?? 'Review')}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}

              {turn.response ? renderCitations(turn.response.citations) : null}
            </div>
          );
        })}

        {sending ? (
          <div className="mr-2 p-3 well-surface text-[length:var(--text-sm)] text-[var(--color-muted)]" role="status">
            Running grounded tool lookup…
          </div>
        ) : null}

        {errorMsg ? (
          <div className="p-3 rounded-[var(--radius-input)] badge-red text-[length:var(--text-xs)]" role="alert">
            {errorMsg}
          </div>
        ) : null}
        <div ref={scrollEndRef} />
      </div>

      {/* Input form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendQuery(input);
        }}
        className="p-3 border-t border-[var(--color-rule)] bg-[var(--color-cotton)] flex items-center gap-2"
      >
        <label htmlFor="copilot-query" className="visually-hidden">
          Ask the planning copilot
        </label>
        <input
          id="copilot-query"
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask why a part or asset is flagged"
          disabled={sending}
          className="field-control flex-1 min-w-0"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="btn-primary shrink-0"
          aria-label="Send query to copilot"
        >
          <Send className="w-4 h-4 shrink-0" aria-hidden="true" />
        </button>
      </form>

      {/* Weekly Brief Native Dialog */}
      <dialog
        ref={briefDialogRef}
        className="p-0 rounded-[var(--radius-card)] border border-[var(--color-rule-2)] bg-[var(--color-cotton)] text-[var(--color-ink)] w-full max-w-[720px] max-h-[85dvh] m-auto"
        onClick={(e) => {
          if (e.target === briefDialogRef.current) briefDialogRef.current?.close();
        }}
      >
        {brief ? (
          <div className="flex flex-col max-h-[85dvh]">
            <div className="p-4 border-b border-[var(--color-rule)] flex items-center justify-between gap-4">
              <div>
                <h3 className="text-[length:var(--text-lg)] font-semibold">
                  Weekly Operations Brief &amp; Purchase Request Draft
                </h3>
                <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  Cutoff {brief.as_of_date}, {brief.top_procurement_count} priority parts, estimated spend{' '}
                  {formatCurrency(brief.total_estimated_spend)}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button type="button" onClick={handleCopyBrief} className="btn-secondary">
                  {copiedBrief ? (
                    <Check className="w-4 h-4 shrink-0" aria-hidden="true" />
                  ) : (
                    <Copy className="w-4 h-4 shrink-0" aria-hidden="true" />
                  )}
                  <span>{copiedBrief ? 'Copied' : 'Copy markdown'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => briefDialogRef.current?.close()}
                  className="btn-secondary"
                  aria-label="Close weekly brief"
                >
                  <X className="w-4 h-4 shrink-0" aria-hidden="true" />
                </button>
              </div>
            </div>
            <div className="p-5 overflow-y-auto space-y-4">
              <pre className="whitespace-pre-wrap text-[length:var(--text-sm)] font-sans well-surface p-4">
                {brief.markdown}
              </pre>
              {brief.purchase_request_rows.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className="planner-table">
                    <thead>
                      <tr>
                        <th>Part</th>
                        <th>Vendor</th>
                        <th className="num">Order qty</th>
                        <th className="num">Est. cost</th>
                      </tr>
                    </thead>
                    <tbody>
                      {brief.purchase_request_rows.map((row, idx) => {
                        const pid = String(row.part_id ?? '');
                        return (
                          <tr key={idx}>
                            <td className="font-mono-num">{pid}</td>
                            <td>{String(row.vendor_name ?? row.vendor_id ?? '')}</td>
                            <td className="num">{String(row.suggested_order_qty ?? 0)}</td>
                            <td className="num">{formatCurrency(Number(row.estimated_cost ?? 0))}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </dialog>
    </div>
  );
}
