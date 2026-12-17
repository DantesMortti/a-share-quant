import React, { useMemo, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Play, Trophy } from "lucide-react";
import type { BacktestResult, CompareBacktestResponse } from "../types";

interface Props {
  data: CompareBacktestResponse | null;
  loading: boolean;
  onRunCompare: (params: {
    days: number;
    initial_cash: number;
    stop_loss_pct: number;
    take_profit_pct: number;
    max_positions: number;
  }) => Promise<void>;
}

const STRATEGY_COLORS: Record<string, string> = {
  volume_breakout: "#ef4444",
  ma_pullback: "#38bdf8",
  rsi_reversion: "#f59e0b",
};

export const BacktestPanel: React.FC<Props> = ({ data, loading, onRunCompare }) => {
  const [days, setDays] = useState(180);
  const [initialCash, setInitialCash] = useState(300000);
  const [stopLoss, setStopLoss] = useState(5);
  const [takeProfit, setTakeProfit] = useState(12);
  const [maxPositions, setMaxPositions] = useState(4);
  const [selectedStrategyId, setSelectedStrategyId] = useState<string>("");

  const handleRun = async () => {
    await onRunCompare({
      days,
      initial_cash: initialCash,
      stop_loss_pct: stopLoss / 100,
      take_profit_pct: takeProfit / 100,
      max_positions: maxPositions,
    });
  };

  // 合并三条策略曲线和基准曲线到一个数组供 Recharts 渲染
  const mergedChartData = useMemo(() => {
    if (!data || data.results.length === 0) return [];
    const base = data.results[0].equity_curve;
    return base.map((pt, idx) => {
      const row: Record<string, string | number> = {
        date: pt.date.slice(5),
        benchmark: pt.benchmark_pct,
      };
      for (const r of data.results) {
        row[r.strategy_id] = r.equity_curve[idx]?.return_pct ?? 0;
      }
      return row;
    });
  }, [data]);

  const activeDetail: BacktestResult | null = useMemo(() => {
    if (!data || data.results.length === 0) return null;
    return (
      data.results.find((r) => r.strategy_id === selectedStrategyId) ?? data.results[0]
    );
  }, [data, selectedStrategyId]);

  return (
    <div className="space-y-5">
      {/* 回测参数栏 */}
      <div className="bg-terminal-panel border border-terminal-border rounded-xl p-4 flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-xs text-slate-400 mb-1">回测周期</label>
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="bg-terminal-card border border-terminal-border rounded-lg px-3 py-1.5 text-xs text-white"
          >
            <option value={90}>近 90 交易日</option>
            <option value={150}>近 150 交易日</option>
            <option value={180}>近 180 交易日</option>
            <option value={250}>近 250 交易日 (约1年)</option>
          </select>
        </div>

        <div>
          <label className="block text-xs text-slate-400 mb-1">初始资金 (元)</label>
          <input
            type="number"
            step={50000}
            value={initialCash}
            onChange={(e) => setInitialCash(Number(e.target.value))}
            className="w-32 bg-terminal-card border border-terminal-border rounded-lg px-3 py-1.5 text-xs font-mono text-white"
          />
        </div>

        <div>
          <label className="block text-xs text-slate-400 mb-1">止损 (%)</label>
          <input
            type="number"
            step={0.5}
            min={1}
            max={25}
            value={stopLoss}
            onChange={(e) => setStopLoss(Number(e.target.value))}
            className="w-20 bg-terminal-card border border-terminal-border rounded-lg px-3 py-1.5 text-xs font-mono text-white"
          />
        </div>

        <div>
          <label className="block text-xs text-slate-400 mb-1">止盈 (%)</label>
          <input
            type="number"
            step={1}
            min={3}
            max={60}
            value={takeProfit}
            onChange={(e) => setTakeProfit(Number(e.target.value))}
            className="w-20 bg-terminal-card border border-terminal-border rounded-lg px-3 py-1.5 text-xs font-mono text-white"
          />
        </div>

        <div>
          <label className="block text-xs text-slate-400 mb-1">最大持股数</label>
          <input
            type="number"
            min={1}
            max={8}
            value={maxPositions}
            onChange={(e) => setMaxPositions(Number(e.target.value))}
            className="w-20 bg-terminal-card border border-terminal-border rounded-lg px-3 py-1.5 text-xs font-mono text-white"
          />
        </div>

        <button
          type="button"
          disabled={loading}
          onClick={handleRun}
          className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white flex items-center gap-1.5 transition disabled:opacity-50"
        >
          <Play className="w-3.5 h-3.5" />
          {loading ? "正在运行全策略回测..." : "运行三策略横向对比回测"}
        </button>
      </div>

      {data && (
        <>
          {/* 收益曲线对比图 */}
          <div className="bg-terminal-panel border border-terminal-border rounded-xl p-4">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-white">
                多策略累计收益率曲线 vs 等权股票池基准 (%)
              </h3>
              <span className="text-xs text-slate-400">
                区间: {data.results[0]?.period} ({data.results[0]?.trading_days} 交易日)
              </span>
            </div>
            <div className="h-[320px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={mergedChartData}>
                  <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                  <XAxis dataKey="date" stroke="#64748b" tick={{ fontSize: 11 }} />
                  <YAxis
                    stroke="#64748b"
                    tick={{ fontSize: 11 }}
                    tickFormatter={(v) => `${v}%`}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#161f30",
                      borderColor: "#223047",
                      borderRadius: "8px",
                      fontSize: "12px",
                    }}
                    formatter={(val: number) => `${val > 0 ? "+" : ""}${val.toFixed(2)}%`}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  {data.results.map((r) => (
                    <Line
                      key={r.strategy_id}
                      type="monotone"
                      dataKey={r.strategy_id}
                      name={r.strategy_name}
                      stroke={STRATEGY_COLORS[r.strategy_id] ?? "#a855f7"}
                      strokeWidth={2.2}
                      dot={false}
                    />
                  ))}
                  <Line
                    type="monotone"
                    dataKey="benchmark"
                    name="等权股票池基准"
                    stroke="#64748b"
                    strokeDasharray="5 5"
                    strokeWidth={1.6}
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* 策略绩效横向对比表 */}
          <div className="bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden">
            <div className="px-4 py-3 border-b border-terminal-border">
              <h3 className="text-sm font-semibold text-white">
                策略绩效指标对比（点击行查看该策略历史交割单）
              </h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-terminal-card text-slate-400 border-b border-terminal-border">
                  <tr>
                    <th className="px-4 py-2.5">策略名称</th>
                    <th className="px-3 py-2.5">期末总资产</th>
                    <th className="px-3 py-2.5">总收益率</th>
                    <th className="px-3 py-2.5">超额收益</th>
                    <th className="px-3 py-2.5">年化收益</th>
                    <th className="px-3 py-2.5">最大回撤</th>
                    <th className="px-3 py-2.5">夏普比率</th>
                    <th className="px-3 py-2.5">胜率</th>
                    <th className="px-3 py-2.5">盈亏比</th>
                    <th className="px-3 py-2.5">平仓笔数</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-terminal-border/60">
                  {data.results.map((r) => {
                    const m = r.metrics;
                    const isBest = r.strategy_id === data.best_strategy_id;
                    const isSelected = activeDetail?.strategy_id === r.strategy_id;
                    return (
                      <tr
                        key={r.strategy_id}
                        onClick={() => setSelectedStrategyId(r.strategy_id)}
                        className={`cursor-pointer transition ${
                          isSelected ? "bg-blue-500/10" : "hover:bg-slate-800/40"
                        }`}
                      >
                        <td className="px-4 py-2.5 font-semibold text-white flex items-center gap-1.5">
                          <span
                            className="w-2.5 h-2.5 rounded-full"
                            style={{ backgroundColor: STRATEGY_COLORS[r.strategy_id] ?? "#fff" }}
                          />
                          {r.strategy_name}
                          {isBest && (
                            <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 text-[10px]">
                              <Trophy className="w-2.5 h-2.5" /> 最优
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 font-mono">¥{m.final_equity.toLocaleString()}</td>
                        <td
                          className={`px-3 py-2.5 font-mono font-semibold ${
                            m.total_return_pct >= 0 ? "text-ashare-up" : "text-ashare-down"
                          }`}
                        >
                          {m.total_return_pct >= 0 ? "+" : ""}
                          {m.total_return_pct.toFixed(2)}%
                        </td>
                        <td
                          className={`px-3 py-2.5 font-mono ${
                            m.excess_return_pct >= 0 ? "text-ashare-up" : "text-ashare-down"
                          }`}
                        >
                          {m.excess_return_pct >= 0 ? "+" : ""}
                          {m.excess_return_pct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-2.5 font-mono">{m.annual_return_pct.toFixed(2)}%</td>
                        <td className="px-3 py-2.5 font-mono text-ashare-down">
                          -{m.max_drawdown_pct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-2.5 font-mono">{m.sharpe_ratio.toFixed(2)}</td>
                        <td className="px-3 py-2.5 font-mono">{m.win_rate_pct.toFixed(1)}%</td>
                        <td className="px-3 py-2.5 font-mono">{m.profit_factor.toFixed(2)}</td>
                        <td className="px-3 py-2.5 font-mono">{m.closed_trades}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* 选中策略交割单明细 */}
          {activeDetail && (
            <div className="bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden">
              <div className="px-4 py-3 border-b border-terminal-border flex justify-between items-center">
                <h3 className="text-sm font-semibold text-white">
                  {activeDetail.strategy_name} · 回测历史交割单（最近 {activeDetail.trades.length} 笔）
                </h3>
              </div>
              <div className="overflow-x-auto max-h-72 overflow-y-auto">
                <table className="w-full text-xs text-left tabular-nums">
                  <thead className="bg-terminal-card text-slate-400 sticky top-0">
                    <tr>
                      <th className="px-4 py-2">日期</th>
                      <th className="px-3 py-2">标的</th>
                      <th className="px-3 py-2">方向</th>
                      <th className="px-3 py-2">成交价</th>
                      <th className="px-3 py-2">数量</th>
                      <th className="px-3 py-2">税费</th>
                      <th className="px-3 py-2">盈亏</th>
                      <th className="px-3 py-2">触发原因</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-terminal-border/50">
                    {activeDetail.trades.map((t, i) => (
                      <tr key={i} className="hover:bg-slate-800/30">
                        <td className="px-4 py-2 font-mono text-slate-400">{t.date}</td>
                        <td className="px-3 py-2 text-white">
                          {t.name} <span className="text-slate-500 font-mono">{t.symbol}</span>
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`px-1.5 py-0.5 rounded font-semibold ${
                              t.side === "BUY"
                                ? "bg-red-500/20 text-ashare-up"
                                : "bg-green-500/20 text-ashare-down"
                            }`}
                          >
                            {t.side === "BUY" ? "买" : "卖"}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-mono">¥{t.price.toFixed(2)}</td>
                        <td className="px-3 py-2 font-mono">{t.quantity}</td>
                        <td className="px-3 py-2 font-mono text-slate-400">¥{t.fee.toFixed(2)}</td>
                        <td
                          className={`px-3 py-2 font-mono ${
                            t.side === "BUY"
                              ? "text-slate-500"
                              : t.pnl >= 0
                              ? "text-ashare-up"
                              : "text-ashare-down"
                          }`}
                        >
                          {t.side === "BUY"
                            ? "--"
                            : `${t.pnl >= 0 ? "+" : ""}¥${t.pnl.toFixed(2)} (${t.pnl_pct >= 0 ? "+" : ""}${t.pnl_pct}%)`}
                        </td>
                        <td className="px-3 py-2 text-slate-300">{t.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
