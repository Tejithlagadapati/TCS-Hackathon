import { useCallback, useEffect, useRef, useState } from 'react';
import {
  BookOpen,
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  FileText,
  Layers,
  Package,
  Send,
  ShieldCheck,
  SquarePen,
  Wrench,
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
  geminiModel?: string | null;
  selectedPartId?: string | null;
  activeViewLabel?: string;
  pendingPrompt: { text: string; partId?: string | null; nonce: number } | null;
  onSelectPart: (partId: string) => void;
  onClose?: () => void;
  fullscreen?: boolean;
}

const WELCOME_MESSAGE =
  'Hi! Ask in simple words, for example: “Which parts should I order now?” I only share numbers already checked by the system. I do not guess and I cannot place orders.';

const SITUATION_CHIPS = [
  'Parts about to run out',
  'Asset #3 escalation (blocked)',
  'VND-01 delayed 14 days',
  'Overstock & dead stock',
  'Repeat failures in notes',
  'Alias merges & policy backtest',
] as const;

interface ModeMeta {
  label: string;
  tone: 'green' | 'amber' | 'info';
}

function getModeMeta(mode: string | undefined, geminiConfigured: boolean): ModeMeta {
  if (mode === 'scope_guard') {
    return { label: 'Not my area — try parts or machines', tone: 'amber' };
  }
  if (mode === 'gemini') {
    return { label: 'Live AI help', tone: 'green' };
  }
  if (mode === 'offline') {
    return { label: 'Works offline', tone: 'info' };
  }
  return geminiConfigured
    ? { label: 'Live model', tone: 'green' }
    : { label: 'Offline answers', tone: 'info' };
}

function extractChartData(
  miniChart: Record<string, unknown> | null
): { title: string | null; rows: Array<{ name: string; value: number }> } {
  if (!miniChart) return { title: null, rows: [] };
  const title = typeof miniChart.title === 'string' && miniChart.title.trim() ? miniChart.title.trim() : null;
  const xKey = typeof miniChart.x_key === 'string' ? miniChart.x_key : null;
  const yKey = typeof miniChart.y_key === 'string' ? miniChart.y_key : null;
  const data = miniChart.data ?? miniChart.items ?? miniChart.series;
  if (!Array.isArray(data)) return { title, rows: [] };

  const rows = data
    .slice(0, 6)
    .map((row) => {
      if (typeof row !== 'object' || row === null) return null;
      const r = row as Record<string, unknown>;
      const nameVal =
        (xKey ? r[xKey] : undefined) ??
        r.name ??
        r.label ??
        r.part_id ??
        r.asset_id ??
        r.stage ??
        '';
      const name = String(nameVal);
      const rawVal =
        (yKey ? r[yKey] : undefined) ??
        r.value ??
        r.priority_score ??
        r.exposure ??
        r.score ??
        r.qty ??
        r.shortage_probability ??
        0;
      const value = Number(rawVal);
      if (!name || Number.isNaN(value)) return null;
      return { name, value };
    })
    .filter((x): x is { name: string; value: number } => x !== null);

  return { title, rows };
}

export function AiAssistantPanel({
  geminiConfigured,
  geminiModel,
  selectedPartId,
  activeViewLabel,
  pendingPrompt,
  onSelectPart,
  onClose,
  fullscreen = false,
}: AiAssistantPanelProps) {
  const [turns, setTurns] = useState<ChatTurn[]>([
    { id: 'welcome', role: 'assistant', content: WELCOME_MESSAGE },
  ]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [expandedCitations, setExpandedCitations] = useState<Record<string, boolean>>({});
  const [brief, setBrief] = useState<BriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [copiedBrief, setCopiedBrief] = useState(false);
  const [copiedTurnId, setCopiedTurnId] = useState<string | null>(null);
  const briefDialogRef = useRef<HTMLDialogElement | null>(null);
  const lastNonceRef = useRef<number>(0);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const turnsRef = useRef<ChatTurn[]>(turns);
  const sendingRef = useRef<boolean>(false);

  useEffect(() => {
    turnsRef.current = turns;
  }, [turns]);

  const latestResponse = [...turns]
    .reverse()
    .find((t) => t.role === 'assistant' && t.response)?.response;
  const headerMode = getModeMeta(latestResponse?.mode, geminiConfigured);

  const sendQuery = useCallback(
    async (queryText: string, contextPartId?: string | null) => {
      const trimmed = queryText.trim();
      if (!trimmed || sendingRef.current) return;

      setErrorMsg(null);
      const userTurn: ChatTurn = {
        id: `u-${Date.now()}`,
        role: 'user',
        content: trimmed,
      };

      const history: ChatHistoryMessage[] = turnsRef.current
        .filter((t) => t.id !== 'welcome')
        .map((t) => ({ role: t.role, content: t.content }));

      setTurns((prev) => [...prev, userTurn]);
      setInput('');
      setSending(true);
      sendingRef.current = true;

      const effectivePartId = contextPartId !== undefined ? contextPartId : selectedPartId ?? null;

      try {
        const res = await plannerApi.chat({
          query: trimmed,
          history,
          part_id: effectivePartId,
        });
        const assistantTurn: ChatTurn = {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: res.answer,
          response: res,
        };
        setTurns((prev) => [...prev, assistantTurn]);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : 'The assistant did not answer. Please try again.');
      } finally {
        setSending(false);
        sendingRef.current = false;
      }
    },
    [selectedPartId]
  );

  useEffect(() => {
    if (pendingPrompt && pendingPrompt.nonce !== lastNonceRef.current) {
      lastNonceRef.current = pendingPrompt.nonce;
      void sendQuery(pendingPrompt.text, pendingPrompt.partId);
    }
  }, [pendingPrompt, sendQuery]);

  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    scrollEndRef.current?.scrollIntoView({
      behavior: prefersReduced ? 'auto' : 'smooth',
    });
  }, [turns, sending]);

  async function openWeeklyBrief() {
    setBriefLoading(true);
    try {
      const res = await plannerApi.getBrief();
      setBrief(res);
      briefDialogRef.current?.showModal();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not load the weekly summary.');
    } finally {
      setBriefLoading(false);
    }
  }

  function handleCopyBrief() {
    if (!brief) return;
    navigator.clipboard
      .writeText(brief.markdown)
      .then(() => setCopiedBrief(true))
      .catch(() => setCopiedBrief(false));
    setTimeout(() => setCopiedBrief(false), 2000);
  }

  function handleCopyTurn(turn: ChatTurn) {
    navigator.clipboard
      .writeText(turn.content)
      .then(() => setCopiedTurnId(turn.id))
      .catch(() => setCopiedTurnId(null));
    setTimeout(() => setCopiedTurnId(null), 2000);
  }

  function resetConversation() {
    setTurns([{ id: 'welcome', role: 'assistant', content: WELCOME_MESSAGE }]);
    setErrorMsg(null);
    setExpandedCitations({});
  }

  function toggleCitation(turnId: string, citationId: string) {
    const key = `${turnId}:${citationId}`;
    setExpandedCitations((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function renderCitations(turnId: string, citations: RagCitation[]) {
    if (citations.length === 0) return null;
    return (
      <div className="pt-2 border-t border-[var(--color-rule)] space-y-2">
        <div className="flex flex-wrap gap-1.5">
          {citations.map((c) => {
            const key = `${turnId}:${c.citation_id}`;
            const isExpanded = Boolean(expandedCitations[key]);
            return (
              <button
                key={c.citation_id}
                type="button"
                aria-expanded={isExpanded}
                onClick={() => toggleCitation(turnId, c.citation_id)}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-input)] text-[length:var(--text-xs)] font-mono-num border transition-colors duration-100 cursor-pointer active:translate-y-px focus-visible:outline-2 focus-visible:outline-[var(--color-focus)] focus-visible:outline-offset-2 ${
                  isExpanded
                    ? 'bg-[var(--color-board)] text-[var(--color-board-type)] border-[var(--color-board)]'
                    : 'bg-[var(--color-cotton)] text-[var(--color-ink-2)] border-[var(--color-rule-2)] hover:border-[var(--color-accent-2)]'
                }`}
              >
                <BookOpen className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span>[{c.citation_id}]</span>
                {isExpanded ? (
                  <ChevronUp className="w-3 h-3 shrink-0" aria-hidden="true" />
                ) : (
                  <ChevronDown className="w-3 h-3 shrink-0" aria-hidden="true" />
                )}
              </button>
            );
          })}
        </div>

        {citations.map((c) => {
          const key = `${turnId}:${c.citation_id}`;
          if (!expandedCitations[key]) return null;
          const partMatch = `${c.title} ${c.snippet}`.match(/PRT-\d+/);
          return (
            <div
              key={`${c.citation_id}-detail`}
              className="pl-2.5 border-l-2 border-[var(--color-accent-2)] text-[length:var(--text-xs)] space-y-1"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-[var(--color-ink)]">{c.title}</span>
                <span className="font-mono-num text-[var(--color-muted)]">
                  {c.source_type}
                  {c.date ? `, ${c.date}` : ''}
                </span>
              </div>
              <p className="text-[var(--color-ink-2)] leading-relaxed">{c.snippet}</p>
              {partMatch ? (
                <button
                  type="button"
                  onClick={() => onSelectPart(partMatch[0])}
                  className="metric-link text-[length:var(--text-xs)] font-mono-num"
                >
                  Inspect {partMatch[0]}
                </button>
              ) : null}
            </div>
          );
        })}
      </div>
    );
  }

  function renderStructuredActions(actions: Array<Record<string, unknown>>) {
    if (actions.length === 0) return null;
    return (
      <div className="pt-2 border-t border-[var(--color-rule)] flex flex-wrap gap-1.5">
        {actions.slice(0, 6).map((act, idx) => {
          const partIdVal = typeof act.part_id === 'string' ? act.part_id : null;
          const assetIdVal =
            typeof act.asset_id === 'number' || typeof act.asset_id === 'string'
              ? String(act.asset_id)
              : null;
          const rawLabel =
            act.label ??
            act.title ??
            (partIdVal ? `Inspect ${partIdVal}` : assetIdVal ? `Asset #${assetIdVal}` : 'Review');
          const label = String(rawLabel);
          const extraDetail = act.tier ?? act.action ?? act.summary;
          const detailText =
            typeof extraDetail === 'string' && extraDetail && extraDetail !== label
              ? extraDetail
              : null;

          if (partIdVal) {
            return (
              <button
                key={`${partIdVal}-${idx}`}
                type="button"
                onClick={() => onSelectPart(partIdVal)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-input)] bg-[var(--color-cotton)] border border-[var(--color-rule-2)] text-[length:var(--text-xs)] font-medium text-[var(--color-ink)] hover:border-[var(--color-accent-2)] hover:text-[var(--color-accent-2)] active:translate-y-px focus-visible:outline-2 focus-visible:outline-[var(--color-focus)] focus-visible:outline-offset-2 transition-colors duration-100 cursor-pointer"
              >
                <ExternalLink className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span>{label}</span>
                {detailText ? (
                  <span className="text-[var(--color-muted)]">({detailText})</span>
                ) : null}
              </button>
            );
          }

          return (
            <span
              key={`action-${idx}`}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-input)] bg-[var(--color-cotton)] border border-[var(--color-rule)] text-[length:var(--text-xs)] text-[var(--color-ink-2)]"
            >
              <span>{label}</span>
              {detailText ? <span className="text-[var(--color-muted)]">({detailText})</span> : null}
            </span>
          );
        })}
      </div>
    );
  }

  return (
    <div
      className={`flex flex-col h-full bg-[var(--color-cotton)] ${
        fullscreen ? 'border' : 'border-l'
      } border-[var(--color-rule)]`}
    >
      {/* Header */}
      <div className="p-4 border-b border-[var(--color-rule)] space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Bot className="w-5 h-5 text-[var(--color-accent-2)] shrink-0" aria-hidden="true" />
            <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)] truncate">
              Help assistant
            </h2>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span title={geminiModel ? `Model: ${geminiModel}` : undefined}>
              <StatusBadge
                tone={headerMode.tone}
                label={headerMode.label}
                showIcon={false}
              />
            </span>
            {onClose ? (
              <button
                type="button"
                onClick={onClose}
                className="btn-secondary"
                aria-label="Close assistant panel"
              >
                <X className="w-4 h-4 shrink-0" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5 min-w-0">
            {latestResponse ? (
              <span
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-pill)] text-[length:var(--text-xs)] font-medium ${
                  latestResponse.grounded ? 'badge-green' : 'badge-amber'
                }`}
              >
                <ShieldCheck className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span>{latestResponse.grounded ? 'Checked against data' : 'Simple answer'}</span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-pill)] badge-neutral text-[length:var(--text-xs)] font-medium">
                <ShieldCheck className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span>Answers only</span>
              </span>
            )}
            {selectedPartId ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-pill)] badge-neutral text-[length:var(--text-xs)] font-mono-num">
                <Package className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span>{selectedPartId}</span>
              </span>
            ) : activeViewLabel ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-pill)] badge-neutral text-[length:var(--text-xs)] truncate max-w-[160px]">
                <Layers className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span className="truncate">{activeViewLabel}</span>
              </span>
            ) : null}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={resetConversation}
              disabled={sending}
              className="btn-secondary shrink-0"
              aria-label="Start a new conversation"
              title="New conversation"
            >
              <SquarePen className="w-4 h-4 shrink-0" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={openWeeklyBrief}
              disabled={briefLoading}
              className="btn-secondary shrink-0"
            >
              <FileText className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>{briefLoading ? 'Loading…' : 'Weekly summary'}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Product-only situation chips */}
      <div
        aria-label="Product situation prompts"
        className="px-4 py-2 border-b border-[var(--color-rule)] bg-[var(--color-paper)] space-y-1.5 shrink-0"
      >
        {turns.some((t) => t.role === 'user') ? null : (
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
            Try asking:
          </div>
        )}
        <div
          className={
            turns.some((t) => t.role === 'user')
              ? 'flex flex-nowrap gap-1.5 overflow-x-auto pb-1 [&>button]:whitespace-nowrap [&>button]:shrink-0'
              : 'flex flex-wrap gap-1.5'
          }
        >
          {SITUATION_CHIPS.map((chip) => (
            <button
              key={chip}
              type="button"
              disabled={sending}
              onClick={() => void sendQuery(chip)}
              className="text-left text-[length:var(--text-xs)] px-2.5 py-1 rounded-[var(--radius-input)] bg-[var(--color-cotton)] border border-[var(--color-rule-2)] text-[var(--color-ink-2)] hover:border-[var(--color-accent-2)] hover:text-[var(--color-ink)] active:translate-y-px focus-visible:outline-2 focus-visible:outline-[var(--color-focus)] focus-visible:outline-offset-2 transition-colors duration-100 cursor-pointer disabled:opacity-55 disabled:cursor-not-allowed"
            >
              {chip}
            </button>
          ))}
        </div>
      </div>

      {/* Conversation feed */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4" role="log" aria-live="polite">
        {turns.map((turn) => {
          const chart = turn.response
            ? extractChartData(turn.response.mini_chart)
            : { title: null, rows: [] };
          const turnMode = turn.response
            ? getModeMeta(turn.response.mode, geminiConfigured)
            : null;
          const toolsCalled = turn.response?.tools_called ?? [];

          return (
            <div
              key={turn.id}
              className={
                turn.role === 'user'
                  ? 'ml-6 p-3 rounded-[var(--radius-card)] bg-[var(--color-board)] text-[var(--color-board-type)] text-[length:var(--text-sm)]'
                  : 'mr-2 p-3.5 rounded-[var(--radius-card)] well-surface text-[length:var(--text-sm)] text-[var(--color-ink)] space-y-2.5'
              }
            >
              {turn.role === 'assistant' && turn.response && turnMode ? (
                <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 border-b border-[var(--color-rule)]">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge
                      tone={turn.response.grounded ? 'green' : 'amber'}
                      label={turn.response.grounded ? 'Checked against data' : 'Simple answer'}
                    />
                    <StatusBadge tone={turnMode.tone} label={turnMode.label} showIcon={false} />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => handleCopyTurn(turn)}
                      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[var(--radius-input)] text-[length:var(--text-xs)] text-[var(--color-muted)] hover:text-[var(--color-ink)] hover:bg-[var(--color-paper-2)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus)] focus-visible:outline-offset-2 transition-colors duration-100 cursor-pointer"
                      aria-label="Copy answer"
                    >
                      {copiedTurnId === turn.id ? (
                        <Check className="w-3 h-3 shrink-0" aria-hidden="true" />
                      ) : (
                        <Copy className="w-3 h-3 shrink-0" aria-hidden="true" />
                      )}
                      <span>{copiedTurnId === turn.id ? 'Copied' : 'Copy'}</span>
                    </button>
                    <span className="text-[length:var(--text-xs)] text-[var(--color-muted)] font-mono-num">
                      {turn.response.agent_steps}{' '}
                      {turn.response.agent_steps === 1 ? 'step' : 'steps'}
                    </span>
                  </div>
                </div>
              ) : null}

              {turn.role === 'assistant' && toolsCalled.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1">
                  <span className="inline-flex items-center gap-1 text-[length:var(--text-xs)] text-[var(--color-muted)] mr-0.5">
                    <Wrench className="w-3 h-3 shrink-0" aria-hidden="true" />
                    <span>Tools</span>
                  </span>
                  {toolsCalled.map((toolName, idx) => (
                    <span
                      key={`${toolName}-${idx}`}
                      className="inline-flex items-center px-2 py-0.5 rounded-[var(--radius-pill)] bg-[var(--color-cotton)] border border-[var(--color-rule)] text-[length:var(--text-xs)] font-mono-num text-[var(--color-ink-2)] whitespace-nowrap"
                    >
                      {toolName}
                    </span>
                  ))}
                </div>
              ) : null}

              <div className="whitespace-pre-wrap leading-relaxed">{turn.content}</div>

              {chart.rows.length > 0 ? (
                <div className="pt-2 border-t border-[var(--color-rule)] space-y-1.5">
                  {chart.title ? (
                    <div className="text-[length:var(--text-xs)] font-medium text-[var(--color-muted)]">
                      {chart.title}
                    </div>
                  ) : null}
                  <div className="h-36 w-full min-w-0">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={chart.rows} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                        <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                        <XAxis dataKey="name" tick={{ fill: 'var(--color-muted)', fontSize: 10 }} />
                        <YAxis tick={{ fill: 'var(--color-muted)', fontSize: 10 }} width={34} />
                        <Tooltip
                          contentStyle={{
                            backgroundColor: 'var(--color-cotton)',
                            border: '1px solid var(--color-rule-2)',
                            borderRadius: 'var(--radius-input)',
                            fontSize: 'var(--text-xs)',
                          }}
                        />
                        <Bar
                          dataKey="value"
                          fill="var(--color-chart-primary)"
                          maxBarSize={20}
                          radius={[3, 3, 0, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              ) : null}

              {turn.response ? renderStructuredActions(turn.response.structured_actions) : null}
              {turn.response ? renderCitations(turn.id, turn.response.citations) : null}
            </div>
          );
        })}

        {sending ? (
          <div className="mr-2 p-3 well-surface text-[length:var(--text-sm)] text-[var(--color-muted)]" role="status">
            Checking planner data…
          </div>
        ) : null}

        {errorMsg ? (
          <div className="p-3 rounded-[var(--radius-input)] badge-red text-[length:var(--text-xs)]" role="alert">
            {errorMsg}
          </div>
        ) : null}
        <div ref={scrollEndRef} />
      </div>

      {/* Input form + product scope note */}
      <div className="p-3 border-t border-[var(--color-rule)] bg-[var(--color-cotton)] space-y-2">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void sendQuery(input);
          }}
          className="flex items-end gap-2"
        >
          <label
            htmlFor={fullscreen ? 'copilot-query-fullscreen' : 'copilot-query'}
            className="visually-hidden"
          >
            Ask the help assistant
          </label>
          <textarea
            id={fullscreen ? 'copilot-query-fullscreen' : 'copilot-query'}
            rows={1}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              e.target.style.height = 'auto';
              e.target.style.height = e.target.value
                ? `${Math.min(e.target.scrollHeight, 120)}px`
                : 'auto';
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void sendQuery(input);
              }
            }}
            placeholder="Ask about low stock, repairs, or delays"
            className="field-control flex-1 min-w-0 resize-none"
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
        <p className="text-[length:var(--text-xs)] text-[var(--color-muted)] leading-snug">
          This assistant only answers questions about this planner: low stock, repairs, suppliers, and tests.
        </p>
      </div>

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
                  Weekly summary and order list
                </h3>
                <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                  Data up to {brief.as_of_date}, {brief.top_procurement_count} urgent parts, estimated cost{' '}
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
                  <span>{copiedBrief ? 'Copied' : 'Copy text'}</span>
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
