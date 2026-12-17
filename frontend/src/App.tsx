import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Bot,
  Calendar,
  FastForward,
  Radar,
  RotateCcw,
  TrendingUp,
  Wallet,
} from "lucide-react";
import {
  Area,
  AreaChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "./api/client";
import { BacktestPanel } from "./components/BacktestPanel";
import { KLineChart } from "./components/KLineChart";
import { SignalScanner } from "./components/SignalScanner";
import { TradePanel } from "./components/TradePanel";
import type {
  AccountSummary,
  CompareBacktestResponse,
  KLineResponse,
  StockInfo,
  StrategyMeta,
  StrategySignal,
} from "./types";

type TabKey = "paper" | "signals" | "backtest";

export default function App() {
  const [activeTab, setActiveTab] = useState<TabKey>("paper");
  const [stocks, setStocks] = useState<StockInfo[]>([]);
  const [selectedSymbol, setSelectedSymbol] = useState<string>("300059");
  const [strategies, setStrategies] = useState<StrategyMeta[]>([]);
  const [activeStrategyId, setActiveStrategyId] = useState<string>("volume_breakout");
  const [kline, setKline] = useState<KLineResponse | null>(null);
  const [klineLoading, setKlineLoading] = useState<boolean>(false);
  const [account, setAccount] = useState<AccountSummary | null>(null);
  const [signals, setSignals] = useState<StrategySignal[]>([]);
  const [signalsLoading, setSignalsLoading] = useState<boolean>(false);
  const [backtestData, setBacktestData] = useState<CompareBacktestResponse | null>(null);
  const [backtestLoading, setBacktestLoading] = useState<boolean>(false);
  const [toast, setToast] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [advancing, setAdvancing] = useState(false);

  const showToast = useCallback((type: "ok" | "err", text: string) => {
    setToast({ type, text });
    setTimeout(() => setToast(null), 4000);
  }, []);

  const loadCoreData = useCallback(async () => {
    try {
      const [stockList, stratList, acc] = await Promise.all([
        api.getStocks(),
        api.getStrategies(),
        api.getAccount(),
      ]);
      setStocks(stockList);
      setStrategies(stratList);
      setAccount(acc);
    } catch (e) {
      showToast("err", (e as Error).message);
    }
  }, [showToast]);

  const loadKLine = useCallback(
    async (symbol: string, stratId: string) => {
      setKlineLoading(true);
      try {
        const data = await api.getKLine(symbol, 120, stratId);
        setKline(data);
      } catch (e) {
        showToast("err", (e as Error).message);
      } finally {
        setKlineLoading(false);
      }
    },
    [showToast]
  );

  const loadSignals = useCallback(
    async (strategyId?: string) => {
      setSignalsLoading(true);
      try {
        const res = await api.getSignals(strategyId);
        setSignals(res.signals);
      } catch (e) {
        showToast("err", (e as Error).message);
      } finally {
        setSignalsLoading(false);
      }
    },
    [showToast]
  );

  const runCompareBacktest = useCallback(
    async (params: {
      days: number;
      initial_cash: number;
      stop_loss_pct: number;
      take_profit_pct: number;
      max_positions: number;
    }) => {
      setBacktestLoading(true);
      try {
        const res = await api.compareBacktest(params);
        setBacktestData(res);
      } catch (e) {
        showToast("err", (e as Error).message);
      } finally {
        setBacktestLoading(false);
      }
    },
    [showToast]
  );

  useEffect(() => {
    loadCoreData();
    loadSignals();
  }, [loadCoreData, loadSignals]);

  useEffect(() => {
    loadKLine(selectedSymbol, activeStrategyId);
  }, [selectedSymbol, activeStrategyId, loadKLine]);

  // 首次切换到回测 Tab 自动运行一次三策略对比
  useEffect(() => {
    if (activeTab === "backtest" && !backtestData && !backtestLoading) {
      runCompareBacktest({
        days: 180,
        initial_cash: 300000,
        stop_loss_pct: 0.05,
        take_profit_pct: 0.12,
        max_positions: 4,
      });
    }
  }, [activeTab, backtestData, backtestLoading, runCompareBacktest]);

  const selectedStock = useMemo(
    () => stocks.find((s) => s.symbol === selectedSymbol) ?? null,
    [stocks, selectedSymbol]
  );

  const handleOrder = async (payload: {
    symbol: string;
    side: "BUY" | "SELL";
    quantity: number;
    strategy_id?: string;
    reason?: string;
  }) => {
    try {
      const res = await api.placeOrder(payload);
      setAccount(res.account);
      showToast("ok", res.order.message);
    } catch (e) {
      showToast("err", (e as Error).message);
    }
  };

  const handleAutoTrade = async (strategyId: string) => {
    try {
      const res = await api.autoTrade({
        strategy_id: strategyId,
        max_positions: 4,
        position_pct: 0.22,
      });
      setAccount(res.account);
      if (res.executed_count > 0) {
        showToast("ok", `策略自动调仓完成：成交 ${res.executed_count} 笔`);
      } else {
        showToast(
          "ok",
          res.skipped[0] || "当前无新的可执行买卖信号，可点击“推进下一交易日”继续推演"
        );
      }
    } catch (e) {
      showToast("err", (e as Error).message);
    }
  };

  const handleAdvanceDay = async () => {
    setAdvancing(true);
    try {
      const acc = await api.advanceDay();
      setAccount(acc);
      await Promise.all([
        loadCoreData(),
        loadKLine(selectedSymbol, activeStrategyId),
        loadSignals(),
      ]);
      showToast("ok", `已推进至模拟交易日 ${acc.current_date}，昨日买入股份已 T+1 解冻`);
    } catch (e) {
      showToast("err", (e as Error).message);
    } finally {
      setAdvancing(false);
    }
  };

  const handleReset = async () => {
    try {
      const acc = await api.resetAccount(300000);
      setAccount(acc);
      await Promise.all([
        loadCoreData(),
        loadKLine(selectedSymbol, activeStrategyId),
        loadSignals(),
      ]);
      showToast("ok", "模拟盘已重置为 ¥300,000 初始资金");
    } catch (e) {
      showToast("err", (e as Error).message);
    }
  };

  const handleQuickBuyFromSignal = async (sig: StrategySignal) => {
    if (!account) return;
    const budget = Math.min(account.cash * 0.98, account.total_equity * sig.suggested_pct);
    const qty = Math.floor(budget / (sig.price * 100)) * 100;
    if (qty < 100) {
      showToast("err", "可用资金不足买入 1 手 (100股)");
      return;
    }
    await handleOrder({
      symbol: sig.symbol,
      side: "BUY",
      quantity: qty,
      strategy_id: sig.strategy_id,
      reason: `[信号跟单] ${sig.reason}`,
    });
  };

  const totalPnlUp = (account?.total_pnl ?? 0) >= 0;

  return (
    <div className="min-h-screen bg-terminal-bg text-slate-100 flex flex-col">
      {/* Toast 提示 */}
      {toast && (
        <div
          className={`fixed top-4 right-4 z-50 px-4 py-2.5 rounded-lg shadow-xl border text-xs font-medium max-w-md ${
            toast.type === "ok"
              ? "bg-emerald-950/95 border-emerald-500/50 text-emerald-200"
              : "bg-red-950/95 border-red-500/50 text-red-200"
          }`}
        >
          {toast.text}
        </div>
      )}

      {/* 顶部导航栏 */}
      <header className="sticky top-0 z-30 bg-terminal-panel/95 backdrop-blur border-b border-terminal-border px-4 lg:px-6 py-3">
        <div className="max-w-[1600px] mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-red-500 to-amber-500 flex items-center justify-center shadow-lg shadow-red-500/20">
              <TrendingUp className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">
                A股短线量化交易终端
              </h1>
              <div className="flex items-center gap-2 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1">
                  <Calendar className="w-3 h-3" />
                  模拟日: <strong className="text-slate-200 font-mono">{account?.current_date ?? "--"}</strong>
                </span>
                <span>·</span>
                <span className="px-1.5 py-0.2 rounded bg-slate-800 text-blue-300">
                  数据源: {account?.data_mode === "akshare_live" ? "AKShare 实时A股" : "高拟真A股引擎"}
                </span>
              </div>
            </div>
          </div>

          {/* 导航 Tab */}
          <nav className="flex items-center bg-terminal-card p-1 rounded-xl border border-terminal-border">
            {[
              { key: "paper", label: "模拟盘交易", icon: Wallet },
              { key: "signals", label: "策略信号扫描", icon: Radar },
              { key: "backtest", label: "历史回测对比", icon: BarChart3 },
            ].map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setActiveTab(t.key as TabKey)}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
                    activeTab === t.key
                      ? "bg-blue-600 text-white shadow"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {t.label}
                </button>
              );
            })}
          </nav>

          {/* 全局快捷控制 */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={advancing}
              onClick={handleAdvanceDay}
              className="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold flex items-center gap-1.5 transition disabled:opacity-50"
            >
              <FastForward className="w-3.5 h-3.5" />
              {advancing ? "推进中..." : "推进下一交易日 (T+1解冻)"}
            </button>
            <button
              type="button"
              onClick={() => handleAutoTrade(activeStrategyId)}
              className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-1.5 transition"
            >
              <Bot className="w-3.5 h-3.5" />
              策略自动调仓
            </button>
            <button
              type="button"
              onClick={handleReset}
              title="重置模拟盘资金"
              className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
            >
              <RotateCcw className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      {/* 主体内容 */}
      <main className="flex-1 max-w-[1600px] w-full mx-auto px-4 lg:px-6 py-4 space-y-4">
        {/* 账户核心指标条 */}
        <section className="grid grid-cols-2 lg:grid-cols-5 gap-3 tabular-nums">
          <div className="bg-terminal-panel border border-terminal-border rounded-xl p-3.5">
            <div className="text-xs text-slate-400">总资产 (CNY)</div>
            <div className="text-xl font-bold font-mono text-white mt-1">
              ¥{(account?.total_equity ?? 300000).toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
          </div>
          <div className="bg-terminal-panel border border-terminal-border rounded-xl p-3.5">
            <div className="text-xs text-slate-400">可用资金</div>
            <div className="text-xl font-bold font-mono text-slate-200 mt-1">
              ¥{(account?.cash ?? 300000).toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </div>
          </div>
          <div className="bg-terminal-panel border border-terminal-border rounded-xl p-3.5">
            <div className="text-xs text-slate-400">持仓市值 / 仓位</div>
            <div className="text-xl font-bold font-mono text-slate-200 mt-1">
              ¥{(account?.market_value ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}
              <span className="text-xs font-normal text-blue-400 ml-2">
                {account?.position_ratio_pct ?? 0}%
              </span>
            </div>
          </div>
          <div className="bg-terminal-panel border border-terminal-border rounded-xl p-3.5">
            <div className="text-xs text-slate-400">累计总盈亏 / 收益率</div>
            <div
              className={`text-xl font-bold font-mono mt-1 ${
                totalPnlUp ? "text-ashare-up" : "text-ashare-down"
              }`}
            >
              {totalPnlUp ? "+" : ""}¥{(account?.total_pnl ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}
              <span className="text-xs ml-1.5">
                ({totalPnlUp ? "+" : ""}
                {(account?.total_return_pct ?? 0).toFixed(2)}%)
              </span>
            </div>
          </div>
          <div className="bg-terminal-panel border border-terminal-border rounded-xl p-3.5 col-span-2 lg:col-span-1">
            <div className="text-xs text-slate-400 flex items-center justify-between">
              <span>持仓股数 / 成交笔数</span>
              <Activity className="w-3.5 h-3.5 text-blue-400" />
            </div>
            <div className="text-xl font-bold font-mono text-white mt-1">
              {account?.positions.length ?? 0} 只
              <span className="text-xs font-normal text-slate-400 ml-2">
                / {account?.trades.length ?? 0} 笔成交
              </span>
            </div>
          </div>
        </section>

        {/* Tab 1: 模拟盘交易终端 */}
        {activeTab === "paper" && (
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
            {/* 左侧：热门A股观察池 */}
            <aside className="xl:col-span-3 bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden flex flex-col max-h-[780px]">
              <div className="px-4 py-3 border-b border-terminal-border flex justify-between items-center">
                <h2 className="text-sm font-semibold text-white">短线活跃观察池</h2>
                <span className="text-[11px] text-slate-400">{stocks.length} 只标的</span>
              </div>
              <div className="overflow-y-auto divide-y divide-terminal-border/50">
                {stocks.map((st) => {
                  const up = st.pct_change >= 0;
                  const active = st.symbol === selectedSymbol;
                  return (
                    <button
                      key={st.symbol}
                      type="button"
                      onClick={() => setSelectedSymbol(st.symbol)}
                      className={`w-full px-4 py-2.5 flex items-center justify-between text-left transition ${
                        active ? "bg-blue-600/15 border-l-2 border-l-blue-500" : "hover:bg-slate-800/40"
                      }`}
                    >
                      <div>
                        <div className="text-sm font-semibold text-white flex items-center gap-1.5">
                          {st.name}
                          <span className="text-[10px] px-1 py-0.2 rounded bg-slate-800 text-slate-400">
                            {st.sector}
                          </span>
                        </div>
                        <div className="text-[11px] font-mono text-slate-400">{st.symbol}</div>
                      </div>
                      <div className="text-right tabular-nums">
                        <div className={`text-sm font-mono font-bold ${up ? "text-ashare-up" : "text-ashare-down"}`}>
                          ¥{st.last_close.toFixed(2)}
                        </div>
                        <div className={`text-[11px] font-mono ${up ? "text-ashare-up" : "text-ashare-down"}`}>
                          {up ? "+" : ""}
                          {st.pct_change.toFixed(2)}%
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </aside>

            {/* 中间：K线 + 持仓明细 + 成交记录 */}
            <div className="xl:col-span-6 space-y-4">
              <KLineChart
                data={kline}
                loading={klineLoading}
                strategies={strategies}
                activeStrategyId={activeStrategyId}
                onStrategyChange={setActiveStrategyId}
              />

              {/* 当前持仓表 */}
              <div className="bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden">
                <div className="px-4 py-2.5 border-b border-terminal-border flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-white">当前模拟持仓（含 T+1 冻结状态）</h3>
                  <span className="text-xs text-slate-400">共 {account?.positions.length ?? 0} 只</span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left tabular-nums">
                    <thead className="bg-terminal-card text-slate-400">
                      <tr>
                        <th className="px-3 py-2">标的</th>
                        <th className="px-2 py-2">持仓 / 可卖</th>
                        <th className="px-2 py-2">成本 / 现价</th>
                        <th className="px-2 py-2">浮动盈亏</th>
                        <th className="px-2 py-2">止损 / 止盈</th>
                        <th className="px-3 py-2 text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-terminal-border/50">
                      {!account || account.positions.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                            当前空仓，可在右侧手动下单或点击顶部“策略自动调仓”建仓
                          </td>
                        </tr>
                      ) : (
                        account.positions.map((pos) => {
                          const up = pos.unrealized_pnl >= 0;
                          return (
                            <tr key={pos.symbol} className="hover:bg-slate-800/30">
                              <td className="px-3 py-2">
                                <button
                                  type="button"
                                  onClick={() => setSelectedSymbol(pos.symbol)}
                                  className="text-left hover:underline"
                                >
                                  <div className="font-semibold text-white">{pos.name}</div>
                                  <div className="text-[10px] font-mono text-slate-400">{pos.symbol}</div>
                                </button>
                              </td>
                              <td className="px-2 py-2 font-mono">
                                <div>{pos.total_qty}</div>
                                <div className="text-[10px] text-amber-400">
                                  可卖 {pos.available_qty}
                                  {pos.frozen_qty > 0 ? ` (T+1冻${pos.frozen_qty})` : ""}
                                </div>
                              </td>
                              <td className="px-2 py-2 font-mono">
                                <div className="text-slate-400">{pos.avg_cost.toFixed(2)}</div>
                                <div className="text-white">{pos.last_price.toFixed(2)}</div>
                              </td>
                              <td className={`px-2 py-2 font-mono font-semibold ${up ? "text-ashare-up" : "text-ashare-down"}`}>
                                <div>
                                  {up ? "+" : ""}¥{pos.unrealized_pnl.toFixed(2)}
                                </div>
                                <div className="text-[10px]">
                                  {up ? "+" : ""}
                                  {pos.pnl_pct.toFixed(2)}%
                                </div>
                              </td>
                              <td className="px-2 py-2 font-mono text-[11px]">
                                <span className="text-ashare-down">{pos.stop_loss?.toFixed(2) ?? "-"}</span>
                                <span className="text-slate-500"> / </span>
                                <span className="text-ashare-up">{pos.take_profit?.toFixed(2) ?? "-"}</span>
                              </td>
                              <td className="px-3 py-2 text-right">
                                <button
                                  type="button"
                                  disabled={pos.available_qty <= 0}
                                  onClick={() =>
                                    handleOrder({
                                      symbol: pos.symbol,
                                      side: "SELL",
                                      quantity: pos.available_qty,
                                      reason: "持仓一键平仓",
                                    })
                                  }
                                  className="px-2 py-1 rounded bg-ashare-down/20 hover:bg-ashare-down/30 text-ashare-down font-semibold disabled:opacity-30"
                                >
                                  一键清仓
                                </button>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* 最近成交明细 */}
              <div className="bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden">
                <div className="px-4 py-2.5 border-b border-terminal-border">
                  <h3 className="text-sm font-semibold text-white">模拟盘成交记录</h3>
                </div>
                <div className="overflow-x-auto max-h-56 overflow-y-auto">
                  <table className="w-full text-xs text-left tabular-nums">
                    <thead className="bg-terminal-card text-slate-400 sticky top-0">
                      <tr>
                        <th className="px-3 py-2">日期</th>
                        <th className="px-2 py-2">标的</th>
                        <th className="px-2 py-2">方向</th>
                        <th className="px-2 py-2">价格×数量</th>
                        <th className="px-2 py-2">实现盈亏</th>
                        <th className="px-3 py-2">备注</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-terminal-border/50">
                      {!account || account.trades.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-4 py-5 text-center text-slate-500">
                            暂无成交记录
                          </td>
                        </tr>
                      ) : (
                        account.trades.map((tr) => (
                          <tr key={tr.id}>
                            <td className="px-3 py-2 font-mono text-slate-400">{tr.trade_date}</td>
                            <td className="px-2 py-2 text-white">{tr.name}</td>
                            <td className="px-2 py-2">
                              <span
                                className={`px-1.5 py-0.5 rounded font-semibold ${
                                  tr.side === "BUY"
                                    ? "bg-red-500/20 text-ashare-up"
                                    : "bg-green-500/20 text-ashare-down"
                                }`}
                              >
                                {tr.side === "BUY" ? "买入" : "卖出"}
                              </span>
                            </td>
                            <td className="px-2 py-2 font-mono">
                              ¥{tr.price.toFixed(2)} × {tr.quantity}
                            </td>
                            <td
                              className={`px-2 py-2 font-mono ${
                                tr.side === "BUY"
                                  ? "text-slate-500"
                                  : tr.realized_pnl >= 0
                                  ? "text-ashare-up"
                                  : "text-ashare-down"
                              }`}
                            >
                              {tr.side === "BUY"
                                ? "--"
                                : `${tr.realized_pnl >= 0 ? "+" : ""}¥${tr.realized_pnl.toFixed(2)}`}
                            </td>
                            <td className="px-3 py-2 text-slate-400 max-w-[200px] truncate">
                              {tr.reason}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            {/* 右侧：快捷下单 + 模拟盘净值曲线 */}
            <div className="xl:col-span-3 space-y-4">
              <TradePanel stock={selectedStock} account={account} onOrder={handleOrder} />

              <div className="bg-terminal-panel border border-terminal-border rounded-xl p-4">
                <h3 className="text-sm font-semibold text-white mb-2">模拟盘账户净值曲线</h3>
                <div className="h-44 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={account?.equity_history ?? []}>
                      <defs>
                        <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#ef4444" stopOpacity={0.35} />
                          <stop offset="95%" stopColor="#ef4444" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <XAxis dataKey="date" hide />
                      <YAxis
                        domain={["auto", "auto"]}
                        hide
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#161f30",
                          borderColor: "#223047",
                          borderRadius: "8px",
                          fontSize: "12px",
                        }}
                        formatter={(v: number) => `¥${v.toLocaleString()}`}
                      />
                      <Area
                        type="monotone"
                        dataKey="total_equity"
                        name="总资产"
                        stroke="#ef4444"
                        fill="url(#eqGrad)"
                        strokeWidth={2}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Tab 2: 多策略信号扫描台 */}
        {activeTab === "signals" && (
          <SignalScanner
            strategies={strategies}
            signals={signals}
            loading={signalsLoading}
            onRefresh={loadSignals}
            onAutoTrade={handleAutoTrade}
            onQuickBuy={handleQuickBuyFromSignal}
            onSelectStock={(symbol, strategyId) => {
              setSelectedSymbol(symbol);
              setActiveStrategyId(strategyId);
              setActiveTab("paper");
            }}
          />
        )}

        {/* Tab 3: 历史回测与横向对比 */}
        {activeTab === "backtest" && (
          <BacktestPanel
            data={backtestData}
            loading={backtestLoading}
            onRunCompare={runCompareBacktest}
          />
        )}
      </main>
    </div>
  );
}
