import React, { useState } from "react";
import { Bot, CheckCircle2, LineChart, RefreshCw, Zap } from "lucide-react";
import type { StrategyMeta, StrategySignal } from "../types";

interface Props {
  strategies: StrategyMeta[];
  signals: StrategySignal[];
  loading: boolean;
  onRefresh: (strategyId?: string) => void;
  onAutoTrade: (strategyId: string) => Promise<void>;
  onQuickBuy: (signal: StrategySignal) => Promise<void>;
  onSelectStock: (symbol: string, strategyId: string) => void;
}

export const SignalScanner: React.FC<Props> = ({
  strategies,
  signals,
  loading,
  onRefresh,
  onAutoTrade,
  onQuickBuy,
  onSelectStock,
}) => {
  const [filterStrategy, setFilterStrategy] = useState<string>("ALL");
  const [filterAction, setFilterAction] = useState<string>("ALL");
  const [runningAuto, setRunningAuto] = useState<string | null>(null);

  const visibleSignals = signals.filter((s) => {
    if (filterStrategy !== "ALL" && s.strategy_id !== filterStrategy) return false;
    if (filterAction !== "ALL" && s.action !== filterAction) return false;
    return true;
  });

  const handleAuto = async (id: string) => {
    setRunningAuto(id);
    try {
      await onAutoTrade(id);
    } finally {
      setRunningAuto(null);
    }
  };

  return (
    <div className="space-y-5">
      {/* 三大内置策略说明卡片 */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {strategies.map((st) => (
          <div
            key={st.id}
            className="bg-terminal-panel border border-terminal-border rounded-xl p-4 flex flex-col justify-between"
          >
            <div>
              <div className="flex items-center justify-between gap-2 mb-2">
                <h3 className="text-base font-bold text-white">{st.name}</h3>
                <span className="text-xs px-2 py-0.5 rounded-full bg-blue-500/15 text-blue-300">
                  {st.style}
                </span>
              </div>
              <p className="text-xs text-slate-400 mb-3 leading-relaxed">
                {st.description}
              </p>

              <div className="space-y-2 text-xs">
                <div>
                  <div className="text-slate-300 font-semibold mb-1">入场条件</div>
                  <ul className="space-y-1 text-slate-400">
                    {st.entry_rules.map((r, i) => (
                      <li key={i} className="flex items-start gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 text-ashare-up shrink-0 mt-0.5" />
                        <span>{r}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <div className="text-slate-300 font-semibold mb-1">出场与风控</div>
                  <ul className="space-y-1 text-slate-400">
                    {st.exit_rules.map((r, i) => (
                      <li key={i} className="flex items-start gap-1.5">
                        <span className="text-ashare-down font-bold">•</span>
                        <span>{r}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>

            <div className="mt-4 pt-3 border-t border-terminal-border flex items-center justify-between">
              <span className="text-xs text-slate-400">周期: {st.holding_period}</span>
              <button
                type="button"
                disabled={runningAuto !== null}
                onClick={() => handleAuto(st.id)}
                className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white flex items-center gap-1.5 transition disabled:opacity-50"
              >
                <Bot className="w-3.5 h-3.5" />
                {runningAuto === st.id ? "执行中..." : "一键按策略调仓"}
              </button>
            </div>
          </div>
        ))}
      </div>

      {/* 信号扫描列表 */}
      <div className="bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-terminal-border flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Zap className="w-4 h-4 text-amber-400" />
            <h3 className="text-sm font-semibold text-white">实时多策略信号扫描台</h3>
            <span className="text-xs text-slate-400">({visibleSignals.length} 条)</span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={filterStrategy}
              onChange={(e) => setFilterStrategy(e.target.value)}
              className="bg-terminal-card border border-terminal-border rounded-lg px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value="ALL">全部策略</option>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>

            <div className="flex rounded-lg overflow-hidden border border-terminal-border text-xs">
              {["ALL", "BUY", "SELL", "HOLD"].map((act) => (
                <button
                  key={act}
                  type="button"
                  onClick={() => setFilterAction(act)}
                  className={`px-2.5 py-1.5 transition ${
                    filterAction === act
                      ? "bg-blue-600 text-white font-semibold"
                      : "bg-terminal-card text-slate-400 hover:text-white"
                  }`}
                >
                  {act === "ALL" ? "全部" : act === "BUY" ? "买入" : act === "SELL" ? "卖出" : "观望"}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => onRefresh(filterStrategy === "ALL" ? undefined : filterStrategy)}
              className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 flex items-center gap-1"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              重新扫描
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-terminal-card text-slate-400 border-b border-terminal-border">
              <tr>
                <th className="px-4 py-2.5">标的</th>
                <th className="px-3 py-2.5">策略</th>
                <th className="px-3 py-2.5">信号</th>
                <th className="px-3 py-2.5">评分</th>
                <th className="px-3 py-2.5">现价 / 止损 / 止盈</th>
                <th className="px-3 py-2.5">触发理由</th>
                <th className="px-4 py-2.5 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60 tabular-nums">
              {visibleSignals.map((sig, idx) => (
                <tr key={`${sig.symbol}-${sig.strategy_id}-${idx}`} className="hover:bg-slate-800/40">
                  <td className="px-4 py-2.5">
                    <div className="font-semibold text-white">{sig.name}</div>
                    <div className="text-[11px] font-mono text-slate-400">{sig.symbol}</div>
                  </td>
                  <td className="px-3 py-2.5 text-slate-300">{sig.strategy_name}</td>
                  <td className="px-3 py-2.5">
                    <span
                      className={`px-2 py-0.5 rounded font-semibold ${
                        sig.action === "BUY"
                          ? "bg-red-500/20 text-ashare-up"
                          : sig.action === "SELL"
                          ? "bg-green-500/20 text-ashare-down"
                          : "bg-slate-700/50 text-slate-400"
                      }`}
                    >
                      {sig.action === "BUY" ? "买入 BUY" : sig.action === "SELL" ? "卖出 SELL" : "观望 HOLD"}
                    </span>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex items-center gap-2">
                      <div className="w-14 h-1.5 bg-slate-800 rounded-full overflow-hidden">
                        <div
                          className={`h-full ${
                            sig.score >= 75 ? "bg-ashare-up" : sig.score >= 55 ? "bg-amber-400" : "bg-slate-500"
                          }`}
                          style={{ width: `${sig.score}%` }}
                        />
                      </div>
                      <span className="font-mono text-slate-200">{sig.score}</span>
                    </div>
                  </td>
                  <td className="px-3 py-2.5 font-mono">
                    <span className="text-white">¥{sig.price.toFixed(2)}</span>
                    <span className="text-slate-500 mx-1">/</span>
                    <span className="text-ashare-down">{sig.stop_loss?.toFixed(2) ?? "-"}</span>
                    <span className="text-slate-500 mx-1">/</span>
                    <span className="text-ashare-up">{sig.take_profit?.toFixed(2) ?? "-"}</span>
                  </td>
                  <td className="px-3 py-2.5 text-slate-300 max-w-md">{sig.reason}</td>
                  <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                    <button
                      type="button"
                      onClick={() => onSelectStock(sig.symbol, sig.strategy_id)}
                      className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 inline-flex items-center gap-1"
                    >
                      <LineChart className="w-3 h-3" />
                      K线
                    </button>
                    {sig.action === "BUY" && (
                      <button
                        type="button"
                        onClick={() => onQuickBuy(sig)}
                        className="px-2.5 py-1 rounded bg-ashare-up hover:bg-red-600 text-white font-semibold"
                      >
                        跟单买入
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
