import { AlertCircle, RefreshCw, Inbox } from 'lucide-react';

export function LoadingPanel({ label = 'Loading planner data...' }: { label?: string }) {
  return (
    <div className="panel-surface p-6 space-y-4" role="status" aria-live="polite">
      <div className="flex items-center justify-between gap-4">
        <div className="h-5 w-48 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
        <div className="h-5 w-24 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="h-20 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
        <div className="h-20 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
        <div className="h-20 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
        <div className="h-20 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
      </div>
      <div className="h-44 rounded-[var(--radius-input)] bg-[var(--color-paper-2)]" />
      <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">{label}</p>
    </div>
  );
}

export function ErrorPanel({
  title = 'Unable to load planner data',
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="panel-surface p-6 space-y-3" role="alert">
      <div className="flex items-start gap-3">
        <AlertCircle
          className="w-5 h-5 text-[var(--color-status-critical)] shrink-0 mt-0.5"
          aria-hidden="true"
        />
        <div className="space-y-1 min-w-0">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            {title}
          </h2>
          <p className="text-[length:var(--text-sm)] text-[var(--color-ink-2)]">{message}</p>
        </div>
      </div>
      {onRetry ? (
        <button type="button" onClick={onRetry} className="btn-secondary">
          <RefreshCw className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>Retry request</span>
        </button>
      ) : null}
    </div>
  );
}

export function EmptyPanel({
  title,
  reason,
  actionLabel,
  onAction,
}: {
  title: string;
  reason: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div className="panel-surface p-6 flex flex-col items-start gap-3">
      <div className="flex items-center gap-2 text-[var(--color-ink)]">
        <Inbox className="w-5 h-5 text-[var(--color-muted)] shrink-0" aria-hidden="true" />
        <h3 className="text-[length:var(--text-title)] font-semibold">{title}</h3>
      </div>
      <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">{reason}</p>
      {actionLabel && onAction ? (
        <button type="button" onClick={onAction} className="btn-secondary">
          {actionLabel}
        </button>
      ) : null}
    </div>
  );
}
