import { useEffect, useState } from 'react';
import { formatCurrency, formatNumber, plannerApi } from '../api/client';
import { ActionFooter } from '../components/ActionFooter';
import { EmptyPanel, ErrorPanel, LoadingPanel } from '../components/DataState';
import { StatusBadge } from '../components/StatusBadge';
import type { AbcVedCell, InventoryHealthResponse, WorkspaceRoute } from '../types/planner';

interface InventoryHealthProps {
  onNavigate: (route: WorkspaceRoute) => void;
  onSelectPart: (partId: string) => void;
  onAskAI: (prompt: string, partId?: string | null) => void;
}

export function InventoryHealth({
  onNavigate,
  onSelectPart,
  onAskAI,
}: InventoryHealthProps) {
  const [data, setData] = useState<InventoryHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filterMode, setFilterMode] = useState<'all' | 'overstock' | 'dead'>('all');

  const load = () => {
    setLoading(true);
    setError(null);
    plannerApi
      .getInventoryHealth()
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

  if (loading) return <LoadingPanel label="Checking stock levels..." />;
  if (error) return <ErrorPanel message={error} onRetry={load} />;
  if (!data) {
    return (
      <EmptyPanel
        title="No inventory health snapshot available"
        reason="The inventory health endpoint returned no data."
        actionLabel="Reload inventory"
        onAction={load}
      />
    );
  }

  const abcRows: Array<'A' | 'B' | 'C'> = ['A', 'B', 'C'];
  const vedCols: Array<'V' | 'E' | 'D'> = ['V', 'E', 'D'];
  const matrixMap = new Map<string, AbcVedCell>();
  for (const cell of data.abc_ved_matrix) {
    matrixMap.set(`${cell.abc_class}::${cell.ved_class}`, cell);
  }

  const filteredItems = data.items.filter((it) => {
    if (filterMode === 'overstock') return it.is_overstock;
    if (filterMode === 'dead') return it.is_dead_stock;
    return true;
  });

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-[var(--color-ink)]">
          Inventory Health
        </h1>
        <p className="text-[length:var(--text-sm)] text-[var(--color-muted)]">
          See which parts have too much or too little stock, and how much money sits unused on
          shelves. Data up to{' '}
          <span className="font-mono-num text-[var(--color-ink)]">{data.as_of_date}</span>.
        </p>
      </div>

      {/* KPI Strip */}
      <section className="panel-surface grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[var(--color-rule)]">
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Total stock value</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {formatCurrency(data.total_inventory_value)}
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Money sitting in extra stock</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {formatCurrency(data.total_capital_tied_up)}
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Overstocked parts</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {data.overstock_count}
          </div>
        </div>
        <div className="p-4 space-y-1">
          <div className="text-[length:var(--text-xs)] text-[var(--color-muted)]">Dead stock (never used)</div>
          <div className="figure-display text-[length:var(--text-2xl)]">
            {data.dead_stock_count}
          </div>
        </div>
      </section>

      {/* ABC x VED Matrix */}
      <section className="panel-surface p-5 space-y-3">
        <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
          Value vs. importance grid
        </h2>
        <p className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
          Rows show how much you spend on the part (ABC). Columns show how critical it is (V/E/D).
        </p>
        <div className="overflow-x-auto">
          <table className="planner-table">
            <thead>
              <tr>
                <th>Spend group</th>
                {vedCols.map((v) => (
                  <th key={v}>Importance {v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {abcRows.map((a) => (
                <tr key={a}>
                  <span className="font-semibold text-[var(--color-ink)]">Class {a}</span>
                  {vedCols.map((v) => {
                    const cell = matrixMap.get(`${a}::${v}`);
                    if (!cell) {
                      return (
                        <td key={v} className="text-[length:var(--text-xs)] text-[var(--color-muted)]">
                          0 parts
                        </td>
                      );
                    }
                    return (
                      <td key={v}>
                        <div className="well-surface p-2.5 space-y-0.5">
                          <div className="font-mono-num text-[length:var(--text-sm)] font-semibold">
                            {cell.part_count} parts
                          </div>
                          <div className="font-mono-num text-[length:var(--text-xs)] text-[var(--color-muted)]">
                            {formatCurrency(cell.total_value)}, {cell.overstock_count} overstocked
                          </div>
                        </div>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Part Health Table */}
      <section className="panel-surface p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[length:var(--text-title)] font-semibold text-[var(--color-ink)]">
            Stock status of each part
          </h2>
          <div className="flex flex-wrap gap-1.5">
            {(['all', 'overstock', 'dead'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setFilterMode(mode)}
                className={filterMode === mode ? 'btn-primary' : 'btn-secondary'}
              >
                {mode === 'all' ? 'All parts' : mode === 'overstock' ? 'Overstock only' : 'Dead stock only'}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="planner-table">
            <thead>
              <tr>
                <th>Part</th>
                <th>Class</th>
                <th className="num">Stock / Max</th>
                <th className="num">Reorder point</th>
                <th className="num">Stock gap</th>
                <th className="num">Days left</th>
                <th className="num">Extra units</th>
                <th className="num">Money locked in</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {filteredItems.map((it) => (
                <tr
                  key={it.part_id}
                  className="interactive-row"
                  onClick={() => onSelectPart(it.part_id)}
                >
                  <td>
                    <span className="font-mono-num font-semibold text-[var(--color-ink)]">
                      {it.part_id}
                    </span>{' '}
                    <span className="text-[var(--color-ink-2)]">{it.part_name}</span>
                  </td>
                  <td>
                    <StatusBadge
                      tone="neutral"
                      label={`${it.abc_class}/${it.ved_class}/${it.fsn_class}`}
                      showIcon={false}
                    />
                  </td>
                  <td className="num">
                    {it.available_stock} / {it.max_stock}
                  </td>
                  <td className="num">{it.reorder_point != null ? formatNumber(it.reorder_point, 1) : 'N/A'}</td>
                  <td className="num">{it.stock_gap != null ? formatNumber(it.stock_gap, 1) : 'N/A'}</td>
                  <td className="num">{it.days_of_cover != null ? `${formatNumber(it.days_of_cover, 0)} d` : 'Not used'}</td>
                  <td className="num">{it.excess_qty}</td>
                  <td className="num font-semibold">{formatCurrency(it.capital_tied_up)}</td>
                  <td>
                    <StatusBadge
                      tone={it.traffic_light}
                      label={
                        it.is_dead_stock
                          ? 'Dead stock'
                          : it.is_overstock
                            ? 'Overstock'
                            : 'Balanced'
                      }
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <ActionFooter
        headline="Stop ordering parts you don't need"
        guidance="Parts that sit unused above their maximum tie up money without making you any safer. Consider using them elsewhere or pausing new orders."
        primaryLabel="Check supplier delivery times"
        onPrimaryAction={() => onNavigate('/suppliers')}
        aiPrompt="Which parts are overstocked or never used, and how much money is sitting in them?"
        onAskAI={(p) => onAskAI(p, null)}
      />
    </div>
  );
}
