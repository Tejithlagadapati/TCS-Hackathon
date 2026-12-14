import { ArrowRight, MessageSquare } from 'lucide-react';
import type { ReactNode } from 'react';

interface ActionFooterProps {
  headline: string;
  guidance: string;
  primaryLabel?: string;
  onPrimaryAction?: () => void;
  aiPrompt?: string;
  onAskAI?: (prompt: string) => void;
  extra?: ReactNode;
}

export function ActionFooter({
  headline,
  guidance,
  primaryLabel,
  onPrimaryAction,
  aiPrompt,
  onAskAI,
  extra,
}: ActionFooterProps) {
  return (
    <section
      aria-label="Recommended next action"
      className="board-band p-5 mt-6 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between"
    >
      <div className="min-w-0 space-y-1">
        <h2 className="text-[length:var(--text-lg)] font-semibold text-[var(--color-board-type)]">
          What should I do? {headline}
        </h2>
        <p className="text-[length:var(--text-sm)] text-[var(--color-paper-2)] max-w-[65ch]">
          {guidance}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3 shrink-0">
        {extra}
        {aiPrompt && onAskAI ? (
          <button
            type="button"
            onClick={() => onAskAI(aiPrompt)}
            className="btn-secondary"
          >
            <MessageSquare className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>Ask AI why</span>
          </button>
        ) : null}
        {primaryLabel && onPrimaryAction ? (
          <button
            type="button"
            onClick={onPrimaryAction}
            className="btn-primary"
          >
            <span>{primaryLabel}</span>
            <ArrowRight className="w-4 h-4 shrink-0" aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </section>
  );
}
