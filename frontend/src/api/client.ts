import type {
  AssetDetailResponse,
  AssetsListResponse,
  BacktestResponse,
  BriefResponse,
  ChatRequest,
  ChatResponse,
  DashboardResponse,
  DemandOutlookResponse,
  HealthResponse,
  InventoryHealthResponse,
  OverrideRequest,
  OverrideResponse,
  PartDetailResponse,
  PartsListResponse,
  PrioritiesResponse,
  ScenariosListResponse,
  SimulateRequest,
  SimulateResponse,
  SuppliersResponse,
} from '../types/planner';

const API_BASE = '/api';

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const payload = (await res.json()) as { detail?: string };
      if (payload?.detail) detail = payload.detail;
    } catch {
      // keep default detail
    }
    throw new ApiError(res.status, detail);
  }

  return (await res.json()) as T;
}

export interface PrioritiesQuery {
  budget?: number | null;
  crew_hours?: number | null;
  w_risk?: number;
  w_stock?: number;
  w_ved?: number;
  w_cost?: number;
}

export const plannerApi = {
  getHealth: () => requestJson<HealthResponse>('/health'),

  getDashboard: () => requestJson<DashboardResponse>('/dashboard'),

  getParts: () => requestJson<PartsListResponse>('/parts'),

  getPartDetail: (partId: string) =>
    requestJson<PartDetailResponse>(`/parts/${encodeURIComponent(partId)}`),

  getPriorities: (params: PrioritiesQuery = {}) => {
    const qs = new URLSearchParams();
    if (params.budget != null) qs.set('budget', String(params.budget));
    if (params.crew_hours != null) qs.set('crew_hours', String(params.crew_hours));
    if (params.w_risk != null) qs.set('w_risk', String(params.w_risk));
    if (params.w_stock != null) qs.set('w_stock', String(params.w_stock));
    if (params.w_ved != null) qs.set('w_ved', String(params.w_ved));
    if (params.w_cost != null) qs.set('w_cost', String(params.w_cost));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return requestJson<PrioritiesResponse>(`/priorities${suffix}`);
  },

  submitOverride: (payload: OverrideRequest) =>
    requestJson<OverrideResponse>('/overrides', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getDemand: () => requestJson<DemandOutlookResponse>('/demand'),

  getAssets: (crewHours?: number) => {
    const suffix = crewHours != null ? `?crew_hours=${encodeURIComponent(String(crewHours))}` : '';
    return requestJson<AssetsListResponse>(`/assets${suffix}`);
  },

  getAssetDetail: (assetId: number) =>
    requestJson<AssetDetailResponse>(`/assets/${assetId}`),

  getInventoryHealth: () => requestJson<InventoryHealthResponse>('/inventory-health'),

  getSuppliers: () => requestJson<SuppliersResponse>('/suppliers'),

  getBacktest: () => requestJson<BacktestResponse>('/backtest'),

  getScenarios: () => requestJson<ScenariosListResponse>('/scenarios'),

  simulate: (payload: SimulateRequest) =>
    requestJson<SimulateResponse>('/simulate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  chat: (payload: ChatRequest) =>
    requestJson<ChatResponse>('/chat', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getBrief: () => requestJson<BriefResponse>('/brief'),
};

export function formatCurrency(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return 'N/A';
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0,
  }).format(value);
}

export function formatNumber(value: number | null | undefined, digits = 1): string {
  if (value == null || Number.isNaN(value)) return 'N/A';
  return value.toFixed(digits);
}

export function formatPercent(value: number | null | undefined, digits = 0): string {
  if (value == null || Number.isNaN(value)) return 'N/A';
  return `${(value * 100).toFixed(digits)}%`;
}
