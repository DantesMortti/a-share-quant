import type {
  AccountSummary,
  CompareBacktestResponse,
  KLineResponse,
  StockInfo,
  StrategyMeta,
  StrategySignal,
} from "../types";

const API_BASE = "/api";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = err.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStocks: () => request<StockInfo[]>("/stocks"),

  getKLine: (symbol: string, days = 120, strategyId?: string) => {
    const qs = new URLSearchParams({ days: String(days) });
    if (strategyId) qs.set("strategy_id", strategyId);
    return request<KLineResponse>(`/market/${symbol}/kline?${qs.toString()}`);
  },

  switchDataMode: (preferLive: boolean) =>
    request<{ prefer_live: boolean; data_mode: string }>(
      `/market/mode?prefer_live=${preferLive}`,
      { method: "POST" }
    ),

  getStrategies: () => request<StrategyMeta[]>("/strategies"),

  getSignals: (strategyId?: string) => {
    const qs = strategyId ? `?strategy_id=${encodeURIComponent(strategyId)}` : "";
    return request<{ current_date: string; count: number; signals: StrategySignal[] }>(
      `/signals${qs}`
    );
  },

  getAccount: () => request<AccountSummary>("/paper/account"),

  placeOrder: (payload: {
    symbol: string;
    side: "BUY" | "SELL";
    quantity: number;
    price?: number;
    strategy_id?: string;
    reason?: string;
  }) =>
    request<{ order: { message: string }; account: AccountSummary }>("/paper/order", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  autoTrade: (payload: {
    strategy_id: string;
    max_positions?: number;
    position_pct?: number;
  }) =>
    request<{
      strategy_id: string;
      executed_count: number;
      executed: Array<{ message: string }>;
      skipped: string[];
      account: AccountSummary;
    }>("/paper/auto-trade", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  advanceDay: () =>
    request<AccountSummary>("/paper/advance-day", { method: "POST" }),

  resetAccount: (initialCash = 300000) =>
    request<AccountSummary>("/paper/reset", {
      method: "POST",
      body: JSON.stringify({ initial_cash: initialCash }),
    }),

  compareBacktest: (payload: {
    days: number;
    initial_cash: number;
    stop_loss_pct: number;
    take_profit_pct: number;
    max_positions: number;
  }) =>
    request<CompareBacktestResponse>("/backtest/compare", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
