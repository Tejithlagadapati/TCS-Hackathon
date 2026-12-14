import { AlertOctagon, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import type { TrafficLight } from '../types/planner';

interface StatusBadgeProps {
  tone: TrafficLight | 'info' | 'neutral';
  label: string;
  showIcon?: boolean;
}

export function StatusBadge({ tone, label, showIcon = true }: StatusBadgeProps) {
  const toneClass =
    tone === 'red'
      ? 'badge-red'
      : tone === 'amber'
        ? 'badge-amber'
        : tone === 'green'
          ? 'badge-green'
          : tone === 'info'
            ? 'badge-info'
            : 'badge-neutral';

  const Icon =
    tone === 'red'
      ? AlertOctagon
      : tone === 'amber'
        ? AlertTriangle
        : tone === 'green'
          ? CheckCircle2
          : Info;

  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-[var(--radius-pill)] text-[length:var(--text-xs)] font-medium whitespace-nowrap ${toneClass}`}
    >
      {showIcon ? <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" /> : null}
      <span>{label}</span>
    </span>
  );
}
