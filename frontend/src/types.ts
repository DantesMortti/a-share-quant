export interface StockInfo {
  symbol: string;
  name: string;
  sector: string;
  board: string;
  price_limit_pct: number;
  last_close: number;
  pct_change: number;
  volume: number;
  amount: number;
  data_source: string;
}

export interface BarData {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  amount: number;
  pct_change: number;
  ma5: number | null;
  ma10: number | null;
  ma20: number | null;
  rsi14: number | null;
  macd: number | null;
  macd_signal: number | null;
  macd_hist: number | null;
  boll_upper: number | null;
  boll_mid: number | null;
  boll_lower: number | null;
  vol_ratio: number | null;
}

export interface KLineMarker {
  date: string;
  action: "BUY" | "SELL";
  price: number;
  score: number;
  reason: string;
}

export interface KLineResponse {
  symbol: string;
  name: string;
  sector: string;
  board: string;
  price_limit_pct: number;
  data_source: string;
  bars: BarData[];
  markers: KLineMarker[];
}

export interface StrategyMeta {
  id: string;
  name: string;
  style: string;
  holding_period: string;
  description: string;
  entry_rules: string[];
  exit_rules: string[];
  default_params: Record<string, number>;
}

export interface StrategySignal {
  symbol: string;
  name: string;
  strategy_id: string;
  strategy_name: string;
  action: "BUY" | "SELL" | "HOLD";
  score: number;
  price: number;
  date: string;
  reason: string;
  stop_loss: number | null;
  take_profit: number | null;
  suggested_pct: number;
  metrics: Record<string, number>;
}

export interface Position {
  symbol: string;
  name: string;
  total_qty: number;
  frozen_qty: number;
  available_qty: number;
  avg_cost: number;
  last_price: number;
  day_pct: number;
  market_value: number;
  unrealized_pnl: number;
  pnl_pct: number;
  strategy_id: string;
  stop_loss: number | null;
  take_profit: number | null;
  last_buy_date: string;
}

export interface TradeRecord {
  id: number;
  trade_date: string;
  timestamp: string;
  symbol: string;
  name: string;
  side: "BUY" | "SELL";
  quantity: number;
  price: number;
  amount: number;
  fee: number;
  realized_pnl: number;
  strategy_id: string;
  reason: string;
}

export interface EquityPoint {
  date: string;
  total_equity: number;
  cash: number;
  market_value: number;
  return_pct: number;
}

export interface AccountSummary {
  current_date: string;
  data_mode: string;
  sim_step_count: number;
  initial_cash: number;
  cash: number;
  market_value: number;
  total_equity: number;
  total_pnl: number;
  total_return_pct: number;
  unrealized_pnl: number;
  position_ratio_pct: number;
  positions: Position[];
  trades: TradeRecord[];
  equity_history: EquityPoint[];
}

export interface BacktestMetrics {
  initial_cash: number;
  final_equity: number;
  total_return_pct: number;
  benchmark_return_pct: number;
  excess_return_pct: number;
  annual_return_pct: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  total_trades: number;
  closed_trades: number;
  win_rate_pct: number;
  avg_win: number;
  avg_loss: number;
  profit_factor: number;
}

export interface BacktestResult {
  strategy_id: string;
  strategy_name: string;
  period: string;
  trading_days: number;
  metrics: BacktestMetrics;
  equity_curve: Array<{
    date: string;
    equity: number;
    return_pct: number;
    benchmark_pct: number;
    positions_count: number;
  }>;
  trades: Array<{
    date: string;
    symbol: string;
    name: string;
    side: "BUY" | "SELL";
    quantity: number;
    price: number;
    amount: number;
    fee: number;
    pnl: number;
    pnl_pct: number;
    reason: string;
  }>;
}

export interface CompareBacktestResponse {
  best_strategy_id: string | null;
  results: BacktestResult[];
}
