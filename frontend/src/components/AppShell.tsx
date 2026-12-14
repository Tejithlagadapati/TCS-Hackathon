import { useState } from 'react';
import type { ReactNode } from 'react';
import {
  Activity,
  BarChart3,
  Bot,
  Boxes,
  CalendarClock,
  FlaskConical,
  LayoutDashboard,
  Menu,
  ShoppingCart,
  TrendingUp,
  Truck,
  Wrench,
  X,
} from 'lucide-react';
import type { HealthResponse, WorkspaceRoute } from '../types/planner';
import { AiAssistantPanel } from './AiAssistantPanel';
import { PartDetailDrawer } from './PartDetailDrawer';
import { StatusBadge } from './StatusBadge';

interface NavItem {
  route: WorkspaceRoute;
  label: string;
  group: 'Core workflow' | 'Planning and simulation' | 'Stock and suppliers';
  icon: typeof LayoutDashboard;
}

const NAV_ITEMS: NavItem[] = [
  { route: '/', label: 'Command Center', group: 'Core workflow', icon: LayoutDashboard },
  { route: '/reorder', label: 'Reorder Planner', group: 'Core workflow', icon: ShoppingCart },
  { route: '/assets', label: 'Asset Priority', group: 'Core workflow', icon: Wrench },
  { route: '/demand', label: 'Demand Outlook', group: 'Planning and simulation', icon: TrendingUp },
  { route: '/what-if', label: 'What-If Simulator', group: 'Planning and simulation', icon: FlaskConical },
  { route: '/impact', label: 'Impact and Backtest', group: 'Planning and simulation', icon: BarChart3 },
  { route: '/inventory', label: 'Inventory Health', group: 'Stock and suppliers', icon: Boxes },
  { route: '/suppliers', label: 'Supplier Performance', group: 'Stock and suppliers', icon: Truck },
];

const NAV_GROUPS: Array<NavItem['group']> = [
  'Core workflow',
  'Planning and simulation',
  'Stock and suppliers',
];

interface AppShellProps {
  route: WorkspaceRoute;
  onNavigate: (route: WorkspaceRoute) => void;
  health: HealthResponse | null;
  selectedPartId: string | null;
  onSelectPart: (partId: string | null) => void;
  onSimulatePart: (partId: string) => void;
  pendingPrompt: { text: string; partId?: string | null; nonce: number } | null;
  onAskAI: (prompt: string, partId?: string | null) => void;
  children: ReactNode;
}

export function AppShell({
  route,
  onNavigate,
  health,
  selectedPartId,
  onSelectPart,
  onSimulatePart,
  pendingPrompt,
  onAskAI,
  children,
}: AppShellProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [mobileChatOpen, setMobileChatOpen] = useState(false);

  const handleNavClick = (target: WorkspaceRoute) => {
    onNavigate(target);
    setMobileNavOpen(false);
  };

  const handleAskFromAnywhere = (prompt: string, partId?: string | null) => {
    onAskAI(prompt, partId);
    setMobileChatOpen(true);
  };

  const sidebarContent = (
    <nav aria-label="Workspace navigation" className="p-3 space-y-5">
      {NAV_GROUPS.map((group) => (
        <div key={group} className="space-y-1">
          <div className="px-2.5 py-1 text-[length:var(--text-xs)] font-medium text-[var(--color-muted)]">
            {group}
          </div>
          <ul className="space-y-0.5 list-none m-0 p-0">
            {NAV_ITEMS.filter((i) => i.group === group).map((item) => {
              const Icon = item.icon;
              const active = route === item.route;
              return (
                <li key={item.route}>
                  <button
                    type="button"
                    onClick={() => handleNavClick(item.route)}
                    aria-current={active ? 'page' : undefined}
                    className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-[var(--radius-input)] text-[length:var(--text-sm)] text-left cursor-pointer transition-colors duration-100 ${
                      active
                        ? 'bg-[var(--color-board)] text-[var(--color-board-type)] font-medium'
                        : 'text-[var(--color-ink-2)] hover:bg-[var(--color-paper-2)] hover:text-[var(--color-ink)]'
                    }`}
                  >
                    <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{item.label}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );

  return (
    <div className="min-h-dvh lg:h-dvh flex flex-col bg-[var(--color-paper)] text-[var(--color-ink)]">
      {/* Top Bar with AS_OF_DATE and Provenance Banner */}
      <header className="desk-band px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 shrink-0 z-[var(--z-sticky-nav)]">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setMobileNavOpen((v) => !v)}
            className="btn-secondary lg:hidden"
            aria-label="Toggle workspace navigation"
          >
            <Menu className="w-4 h-4 shrink-0" aria-hidden="true" />
          </button>
          <div className="flex items-center gap-2 min-w-0">
            <Activity className="w-5 h-5 text-[var(--color-accent-2)] shrink-0" aria-hidden="true" />
            <span className="font-semibold text-[length:var(--text-md)] text-[var(--color-ink)] truncate">
              Spares &amp; Maintenance Planner
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-input)] bg-[var(--color-cotton)] border border-[var(--color-rule)] text-[length:var(--text-xs)] font-mono-num text-[var(--color-ink)]">
            <CalendarClock className="w-3.5 h-3.5 text-[var(--color-muted)] shrink-0" aria-hidden="true" />
            <span>Cutoff {health?.as_of_date ?? '2015-10-31'}</span>
          </span>

          <StatusBadge
            tone="amber"
            label={
              health?.provenance_source === 'synthetic'
                ? 'Full synthetic demo dataset'
                : 'Azure PdM + synthetic supply layer'
            }
          />

          <button
            type="button"
            onClick={() => setMobileChatOpen((v) => !v)}
            className="btn-primary lg:hidden"
            aria-label="Toggle AI planning copilot"
          >
            <Bot className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>Copilot</span>
          </button>
        </div>
      </header>

      {/* Main 3-column workbench */}
      <div className="flex-1 flex min-h-0 relative">
        {/* Desktop Left Sidebar */}
        <aside className="hidden lg:block w-56 shrink-0 border-r border-[var(--color-rule)] bg-[var(--color-cotton)] overflow-y-auto">
          {sidebarContent}
        </aside>

        {/* Mobile Left Drawer */}
        {mobileNavOpen ? (
          <div className="fixed inset-0 z-[var(--z-modal)] flex lg:hidden">
            <div
              className="scrim-backdrop fixed inset-0"
              onClick={() => setMobileNavOpen(false)}
              aria-hidden="true"
            />
            <aside className="relative z-10 w-64 max-w-[80vw] h-full bg-[var(--color-cotton)] border-r border-[var(--color-rule-2)] overflow-y-auto">
              <div className="p-3 border-b border-[var(--color-rule)] flex items-center justify-between">
                <span className="font-semibold text-[length:var(--text-sm)]">Workspaces</span>
                <button
                  type="button"
                  onClick={() => setMobileNavOpen(false)}
                  className="btn-secondary"
                  aria-label="Close navigation menu"
                >
                  <X className="w-4 h-4 shrink-0" aria-hidden="true" />
                </button>
              </div>
              {sidebarContent}
            </aside>
          </div>
        ) : null}

        {/* Center Main Content Canvas */}
        <main className="flex-1 min-w-0 overflow-y-auto p-4 sm:p-6">
          <div className="max-w-[var(--container)] mx-auto w-full">{children}</div>
        </main>

        {/* Desktop Persistent Right AI Assistant Panel (#9) */}
        <aside className="hidden lg:block w-[350px] xl:w-[390px] shrink-0 h-full min-h-0">
          <AiAssistantPanel
            geminiConfigured={Boolean(health?.gemini_configured)}
            pendingPrompt={pendingPrompt}
            onSelectPart={(pid) => onSelectPart(pid)}
          />
        </aside>

        {/* Mobile AI Assistant Sheet */}
        {mobileChatOpen ? (
          <div className="fixed inset-0 z-[var(--z-modal)] flex justify-end lg:hidden">
            <div
              className="scrim-backdrop fixed inset-0"
              onClick={() => setMobileChatOpen(false)}
              aria-hidden="true"
            />
            <div className="relative z-10 w-full max-w-[390px] h-full">
              <AiAssistantPanel
                geminiConfigured={Boolean(health?.gemini_configured)}
                pendingPrompt={pendingPrompt}
                onSelectPart={(pid) => {
                  onSelectPart(pid);
                  setMobileChatOpen(false);
                }}
                onCloseMobile={() => setMobileChatOpen(false)}
              />
            </div>
          </div>
        ) : null}
      </div>

      {/* Global Slide-Over Part Detail Drawer (#5) */}
      <PartDetailDrawer
        partId={selectedPartId}
        onClose={() => onSelectPart(null)}
        onAskAI={(prompt, pid) => handleAskFromAnywhere(prompt, pid)}
        onSimulatePart={(pid) => {
          onSelectPart(null);
          onSimulatePart(pid);
        }}
      />
    </div>
  );
}
