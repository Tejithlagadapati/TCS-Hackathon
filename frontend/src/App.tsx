import { lazy, Suspense, useEffect, useState } from 'react';
import { plannerApi } from './api/client';
import { AppShell } from './components/AppShell';
import { LoadingPanel } from './components/DataState';
import type { HealthResponse, WorkspaceRoute } from './types/planner';

const CommandCenter = lazy(() =>
  import('./pages/CommandCenter').then((m) => ({ default: m.CommandCenter }))
);
const ReorderPlanner = lazy(() =>
  import('./pages/ReorderPlanner').then((m) => ({ default: m.ReorderPlanner }))
);
const AssetPriority = lazy(() =>
  import('./pages/AssetPriority').then((m) => ({ default: m.AssetPriority }))
);
const DemandOutlook = lazy(() =>
  import('./pages/DemandOutlook').then((m) => ({ default: m.DemandOutlook }))
);
const WhatIfSimulator = lazy(() =>
  import('./pages/WhatIfSimulator').then((m) => ({ default: m.WhatIfSimulator }))
);
const ImpactBacktest = lazy(() =>
  import('./pages/ImpactBacktest').then((m) => ({ default: m.ImpactBacktest }))
);
const InventoryHealth = lazy(() =>
  import('./pages/InventoryHealth').then((m) => ({ default: m.InventoryHealth }))
);
const SupplierPerformance = lazy(() =>
  import('./pages/SupplierPerformance').then((m) => ({ default: m.SupplierPerformance }))
);

const VALID_ROUTES: WorkspaceRoute[] = [
  '/',
  '/reorder',
  '/assets',
  '/demand',
  '/what-if',
  '/impact',
  '/inventory',
  '/suppliers',
];

function parseRoute(pathname: string): WorkspaceRoute {
  if (VALID_ROUTES.includes(pathname as WorkspaceRoute)) {
    return pathname as WorkspaceRoute;
  }
  return '/';
}

export function App() {
  const [route, setRoute] = useState<WorkspaceRoute>(() =>
    parseRoute(window.location.pathname)
  );
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [selectedPartId, setSelectedPartId] = useState<string | null>(null);
  const [simInitialPartId, setSimInitialPartId] = useState<string | null>(null);
  const [pendingPrompt, setPendingPrompt] = useState<{
    text: string;
    partId?: string | null;
    nonce: number;
  } | null>(null);

  useEffect(() => {
    plannerApi
      .getHealth()
      .then((res) => setHealth(res))
      .catch(() => {
        // Handled per-page with retry
      });
  }, []);

  useEffect(() => {
    const onPopState = () => setRoute(parseRoute(window.location.pathname));
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const navigate = (next: WorkspaceRoute) => {
    if (window.location.pathname !== next) {
      window.history.pushState({}, '', next);
    }
    setRoute(next);
  };

  const handleAskAI = (prompt: string, partId?: string | null) => {
    setPendingPrompt({ text: prompt, partId: partId ?? null, nonce: Date.now() });
  };

  const handleSimulatePart = (partId: string) => {
    setSimInitialPartId(partId);
    navigate('/what-if');
  };

  return (
    <AppShell
      route={route}
      onNavigate={navigate}
      health={health}
      selectedPartId={selectedPartId}
      onSelectPart={setSelectedPartId}
      onSimulatePart={handleSimulatePart}
      pendingPrompt={pendingPrompt}
      onAskAI={handleAskAI}
    >
      <Suspense fallback={<LoadingPanel label="Loading view..." />}>
      {route === '/' ? (
        <CommandCenter
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onAskAI={handleAskAI}
        />
      ) : null}
      {route === '/reorder' ? (
        <ReorderPlanner
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onAskAI={handleAskAI}
        />
      ) : null}
      {route === '/assets' ? (
        <AssetPriority
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onAskAI={handleAskAI}
        />
      ) : null}
      {route === '/demand' ? (
        <DemandOutlook
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onAskAI={handleAskAI}
        />
      ) : null}
      {route === '/what-if' ? (
        <WhatIfSimulator
          initialPartId={simInitialPartId}
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onAskAI={handleAskAI}
        />
      ) : null}
      {route === '/impact' ? (
        <ImpactBacktest onNavigate={navigate} onAskAI={handleAskAI} />
      ) : null}
      {route === '/inventory' ? (
        <InventoryHealth
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onAskAI={handleAskAI}
        />
      ) : null}
      {route === '/suppliers' ? (
        <SupplierPerformance
          onNavigate={navigate}
          onSelectPart={(pid) => setSelectedPartId(pid)}
          onSimulatePart={handleSimulatePart}
          onAskAI={handleAskAI}
        />
      ) : null}
      </Suspense>
    </AppShell>
  );
}

export default App;
