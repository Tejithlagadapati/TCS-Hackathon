import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import {
  BarChart3,
  Bot,
  Boxes,
  CalendarClock,
  ChevronDown,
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
import { StatusBadge } from './StatusBadge';

const AiAssistantPanel = lazy(() =>
  import('./AiAssistantPanel').then((m) => ({ default: m.AiAssistantPanel }))
);
const PartDetailDrawer = lazy(() =>
  import('./PartDetailDrawer').then((m) => ({ default: m.PartDetailDrawer }))
);

interface NavItem {
  route: WorkspaceRoute;
  label: string;
  icon: typeof LayoutDashboard;
}

interface NavGroup {
  id: string;
  label: string;
  items: NavItem[];
}

/* Three flyout groups, the cursor.com navbar pattern: short group labels in
 * the bar, full workspace labels inside the spring flyout card. */
const NAV_GROUPS: NavGroup[] = [
  {
    id: 'workflow',
    label: 'Daily work',
    items: [
      { route: '/', label: 'Today at a glance', icon: LayoutDashboard },
      { route: '/reorder', label: 'Parts to buy', icon: ShoppingCart },
      { route: '/assets', label: 'Machines to fix', icon: Wrench },
    ],
  },
  {
    id: 'planning',
    label: 'Plan ahead',
    items: [
      { route: '/demand', label: 'Future needs', icon: TrendingUp },
      { route: '/what-if', label: 'What if...?', icon: FlaskConical },
      { route: '/impact', label: 'Did the plan work?', icon: BarChart3 },
    ],
  },
  {
    id: 'supply',
    label: 'Stock and suppliers',
    items: [
      { route: '/inventory', label: 'Stock health', icon: Boxes },
      { route: '/suppliers', label: 'Suppliers', icon: Truck },
    ],
  },
];

const ALL_NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

/** Original cube mark: wireframe cube with an accent node at its core. */
function LogoMark() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <path
        d="M12 2.5 20.5 7.25v9.5L12 21.5l-8.5-4.75v-9.5L12 2.5Z"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path
        d="M3.5 7.25 12 12l8.5-4.75M12 12v9.5"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="12" r="1.5" fill="var(--accent)" />
    </svg>
  );
}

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
  const [copilotFullscreen, setCopilotFullscreen] = useState(false);
  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const desktopNavRef = useRef<HTMLDivElement>(null);

  const isDesktopViewport =
    typeof window !== 'undefined' &&
    window.matchMedia('(min-width: 1024px)').matches;

  const activeViewLabel =
    ALL_NAV_ITEMS.find((item) => item.route === route)?.label ?? 'Today at a glance';

  const handleNavClick = (target: WorkspaceRoute) => {
    onNavigate(target);
    setOpenGroup(null);
    setMobileNavOpen(false);
  };

  const handleAskFromAnywhere = (prompt: string, partId?: string | null) => {
    onAskAI(prompt, partId);
    if (typeof window !== 'undefined' && window.matchMedia('(max-width: 1023px)').matches) {
      setCopilotFullscreen(true);
    }
  };

  /* Escape closes whichever layer is open; copilot yields to open dialogs. */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (openGroup) {
        setOpenGroup(null);
        return;
      }
      if (mobileNavOpen) {
        setMobileNavOpen(false);
        return;
      }
      if (copilotFullscreen && !document.querySelector('dialog[open]')) {
        setCopilotFullscreen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openGroup, mobileNavOpen, copilotFullscreen]);

  /* Click outside the desktop nav closes any open flyout. */
  useEffect(() => {
    if (!openGroup) return;
    const onPointerDown = (e: PointerEvent) => {
      if (desktopNavRef.current && !desktopNavRef.current.contains(e.target as Node)) {
        setOpenGroup(null);
      }
    };
    document.addEventListener('pointerdown', onPointerDown);
    return () => document.removeEventListener('pointerdown', onPointerDown);
  }, [openGroup]);

  /* Lock page scroll while the mobile nav overlay is open. */
  useEffect(() => {
    document.body.style.overflow = mobileNavOpen ? 'hidden' : '';
    return () => {
      document.body.style.overflow = '';
    };
  }, [mobileNavOpen]);

  const provenanceLabel =
    health?.provenance_source === 'synthetic'
      ? 'Demo data — not a real factory'
      : 'Real machine data + demo stock data';

  return (
    <div className="min-h-dvh lg:h-dvh flex flex-col bg-[var(--bg)] text-[var(--fg)]">
      {/* Seamless sticky navbar: logo left, flyout nav center, actions right */}
      <header className="site-header sticky top-0 shrink-0 z-[var(--z-sticky-nav)]">
        <div className="relative h-[var(--header-height)] max-w-[var(--container)] mx-auto w-full px-4 flex items-center justify-between gap-3">
          {/* Left: mobile menu + mark + wordmark */}
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="btn-secondary !min-h-0 !px-2 !py-1.5 xl:hidden"
              aria-label="Open navigation"
            >
              <Menu className="w-4 h-4 shrink-0" aria-hidden="true" />
            </button>
            <div className="flex items-center gap-2 text-[var(--fg)] min-w-0">
              <LogoMark />
              <span className="font-semibold text-[length:var(--text-md)] tracking-[-0.01em] truncate">
                Spares Planner
              </span>
            </div>
          </div>

          {/* Center: flyout nav groups (desktop) */}
          <nav
            ref={desktopNavRef}
            aria-label="Workspace navigation"
            className="hidden xl:flex items-center gap-1 absolute left-1/2 -translate-x-1/2"
          >
            {NAV_GROUPS.map((group) => {
              const groupActive = group.items.some((item) => item.route === route);
              const expanded = openGroup === group.id;
              return (
                <div key={group.id} className="relative">
                  <button
                    type="button"
                    onClick={() => setOpenGroup(expanded ? null : group.id)}
                    aria-expanded={expanded}
                    aria-haspopup="true"
                    className={`relative nav-link ${groupActive ? 'nav-link--active' : ''} flex items-center gap-1 px-3 py-1.5 text-[length:var(--text-sm)] cursor-pointer`}
                  >
                    <span>{group.label}</span>
                    <ChevronDown
                      className={`nav-caret w-3.5 h-3.5 ${expanded ? 'nav-caret--open' : ''}`}
                      aria-hidden="true"
                    />
                    {groupActive && !expanded ? <span className="nav-dot" aria-hidden="true" /> : null}
                  </button>

                  <div
                    className={`nav-flyout absolute top-full left-0 pt-2 ${expanded ? 'nav-flyout--open' : ''}`}
                  >
                    <div className="nav-flyout-card">
                      <ul className="list-none m-0 p-0 flex flex-col gap-0.5">
                        {group.items.map((item) => {
                          const Icon = item.icon;
                          const active = route === item.route;
                          return (
                            <li key={item.route}>
                              <button
                                type="button"
                                onClick={() => handleNavClick(item.route)}
                                aria-current={active ? 'page' : undefined}
                                className={`nav-flyout-link ${active ? 'nav-flyout-link--active' : ''}`}
                              >
                                <Icon className="w-4 h-4 shrink-0 opacity-70" aria-hidden="true" />
                                <span className="truncate">{item.label}</span>
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  </div>
                </div>
              );
            })}
          </nav>

          {/* Right: cutoff chip, provenance, copilot pill */}
          <div className="flex items-center gap-2.5 shrink-0">
            <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-input)] bg-[var(--card-01)] border border-[var(--border-03)] text-[length:var(--text-xs)] font-mono-num text-[var(--fg-sec)]">
              <CalendarClock className="w-3 h-3 text-[var(--fg-ter)] shrink-0" aria-hidden="true" />
              <span>Data up to {health?.as_of_date ?? '2015-10-31'}</span>
            </span>

            <span className="hidden xl:inline-flex">
              <StatusBadge tone="amber" label={provenanceLabel} />
            </span>

            <button
              type="button"
              onClick={() => setCopilotFullscreen(true)}
              className="btn-primary !min-h-0 !px-3.5 !py-1.5"
              aria-label="Open help assistant"
            >
              <Bot className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span>Ask for help</span>
            </button>
          </div>
        </div>
      </header>

      {/* Main workbench: content canvas + persistent copilot rail */}
      <div className="flex-1 flex min-h-0 relative">
        <main className="flex-1 min-w-0 overflow-y-auto p-4 sm:p-6">
          <div key={route} className="page-enter max-w-[var(--container)] mx-auto w-full">
            {children}
          </div>
        </main>

        {/* Desktop persistent right AI assistant panel */}
        <aside className="hidden lg:block w-[320px] xl:w-[420px] shrink-0 h-full min-h-0">
          <Suspense
            fallback={
              <div className="h-full border-l border-[var(--border-02)]" aria-hidden="true" />
            }
          >
            <AiAssistantPanel
              geminiConfigured={Boolean(health?.gemini_configured)}
              geminiModel={health?.gemini_model ?? null}
              selectedPartId={selectedPartId}
              activeViewLabel={activeViewLabel}
              pendingPrompt={copilotFullscreen || !isDesktopViewport ? null : pendingPrompt}
              onSelectPart={(pid) => onSelectPart(pid)}
            />
          </Suspense>
        </aside>

        {/* Full-screen AI assistant overlay (navbar pill + mobile) */}
        {copilotFullscreen ? (
          <div
            className="fixed inset-0 z-[var(--z-modal)]"
            role="dialog"
            aria-modal="true"
            aria-label="Help assistant"
          >
            <Suspense
              fallback={<div className="fixed inset-0 z-[var(--z-modal)] bg-[var(--bg)]" />}
            >
              <AiAssistantPanel
                geminiConfigured={Boolean(health?.gemini_configured)}
                geminiModel={health?.gemini_model ?? null}
                selectedPartId={selectedPartId}
                activeViewLabel={activeViewLabel}
                pendingPrompt={pendingPrompt}
                onSelectPart={(pid) => {
                  onSelectPart(pid);
                  setCopilotFullscreen(false);
                }}
                onClose={() => setCopilotFullscreen(false)}
                fullscreen
              />
            </Suspense>
          </div>
        ) : null}

        {/* Mobile full-screen navigation with staggered item reveals */}
        {mobileNavOpen ? (
          <div
            className="mobile-nav-enter fixed inset-0 z-[var(--z-modal)] bg-[var(--bg)] flex flex-col"
            role="dialog"
            aria-modal="true"
            aria-label="Workspace navigation"
          >
            <div className="h-[var(--header-height)] px-4 flex items-center justify-between shrink-0 border-b border-[var(--border-02)]">
              <div className="flex items-center gap-2 text-[var(--fg)]">
                <LogoMark />
                <span className="font-semibold text-[length:var(--text-md)]">Spares Planner</span>
              </div>
              <button
                type="button"
                onClick={() => setMobileNavOpen(false)}
                className="btn-secondary !min-h-0 !px-2 !py-1.5"
                aria-label="Close navigation"
              >
                <X className="w-4 h-4 shrink-0" aria-hidden="true" />
              </button>
            </div>

            <nav className="flex-1 min-h-0 overflow-y-auto px-6 py-8" aria-label="Workspace navigation">
              {NAV_GROUPS.map((group, groupIndex) => (
                <div key={group.id} className={groupIndex > 0 ? 'mt-8' : ''}>
                  <div
                    className="nav-item-animate text-[length:var(--text-xs)] font-medium text-[var(--fg-ter)] mb-2"
                    style={{ animationDelay: `${80 + groupIndex * 40}ms` }}
                  >
                    {group.label}
                  </div>
                  <ul className="list-none m-0 p-0 flex flex-col">
                    {group.items.map((item, itemIndex) => {
                      const Icon = item.icon;
                      const active = route === item.route;
                      const delay = 120 + groupIndex * 90 + itemIndex * 45;
                      return (
                        <li key={item.route}>
                          <button
                            type="button"
                            onClick={() => handleNavClick(item.route)}
                            aria-current={active ? 'page' : undefined}
                            className={`nav-item-animate nav-link ${active ? 'nav-link--active font-semibold' : ''} flex items-center gap-3 w-full text-left text-[length:var(--text-lg)] py-3 cursor-pointer`}
                            style={{ animationDelay: `${delay}ms` }}
                          >
                            <Icon className="w-5 h-5 shrink-0 opacity-70" aria-hidden="true" />
                            <span>{item.label}</span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
            </nav>
          </div>
        ) : null}
      </div>

      {/* Global slide-over part detail drawer */}
      {selectedPartId ? (
        <Suspense fallback={null}>
          <PartDetailDrawer
            partId={selectedPartId}
            onClose={() => onSelectPart(null)}
            onAskAI={(prompt, pid) => handleAskFromAnywhere(prompt, pid)}
            onSimulatePart={(pid) => {
              onSelectPart(null);
              onSimulatePart(pid);
            }}
          />
        </Suspense>
      ) : null}
    </div>
  );
}
