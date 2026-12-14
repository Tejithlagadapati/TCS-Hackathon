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

import { cachedGet, clearApiCache } from './httpCache';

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

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    // Network-level failure (backend down, restart window): say it plainly.
    throw new ApiError(
      0,
      'Cannot reach the planner API. Is the backend running on port 8000?'
    );
  }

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

/**
 * GET-only auto-retry. While the backend is starting up (or restarting), the
 * Vite proxy answers 502/503/504 and fetch throws network errors. Retrying a
 * GET is always safe; POSTs are never retried because they mutate planner
 * state (an override must not be saved twice).
 */
const RETRYABLE_STATUSES = new Set([0, 502, 503, 504]);
const GET_RETRY_DELAYS_MS = [400, 800, 1600];

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

async function fetchJsonWithGetRetry<T>(url: string, init?: RequestInit): Promise<T> {
  let lastError: ApiError | null = null;
  for (let attempt = 0; attempt <= GET_RETRY_DELAYS_MS.length; attempt++) {
    if (attempt > 0) await sleep(GET_RETRY_DELAYS_MS[attempt - 1]);
    try {
      return await fetchJson<T>(url, init);
    } catch (err) {
      if (!(err instanceof ApiError) || !RETRYABLE_STATUSES.has(err.status)) throw err;
      lastError = err;
    }
  }
  throw lastError ?? new ApiError(0, 'Cannot reach the planner API.');
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const url = `${API_BASE}${path}`;
  if (method === 'GET') {
    return cachedGet<T>(url, () => fetchJsonWithGetRetry<T>(url, init));
  }
  return fetchJson<T>(url, init);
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
    }).then((res) => {
      clearApiCache();
      return res;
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
