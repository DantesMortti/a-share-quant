import React, { useMemo, useState } from "react";
import { ArrowDownCircle, ArrowUpCircle, ShieldAlert } from "lucide-react";
import type { AccountSummary, StockInfo } from "../types";

interface Props {
  stock: StockInfo | null;
  account: AccountSummary | null;
  onOrder: (payload: {
    symbol: string;
    side: "BUY" | "SELL";
    quantity: number;
    reason?: string;
  }) => Promise<void>;
}

export const TradePanel: React.FC<Props> = ({ stock, account, onOrder }) => {
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState<number>(500);
  const [submitting, setSubmitting] = useState(false);

  const currentPos = useMemo(
    () => account?.positions.find((p) => p.symbol === stock?.symbol) ?? null,
    [account, stock]
  );

  const price = stock?.last_close ?? 0;
  const maxBuyQty = useMemo(() => {
    if (!account || price <= 0) return 0;
    const lots = Math.floor((account.cash * 0.998) / (price * 100));
    return Math.max(0, lots * 100);
  }, [account, price]);

  const maxSellQty = currentPos?.available_qty ?? 0;

  const estAmount = quantity * price;
  const estFee = useMemo(() => {
    if (estAmount <= 0) return 0;
    const comm = estAmount * 0.0000854;
    const transfer = estAmount * 0.00001;
    const tax = side === "SELL" ? estAmount * 0.0005 : 0;
    return comm + transfer + tax;
  }, [estAmount, side]);

  const applyFraction = (ratio: number) => {
    if (side === "BUY") {
      const raw = Math.floor((maxBuyQty * ratio) / 100) * 100;
      setQuantity(Math.max(100, raw));
    } else {
      const raw = ratio >= 1 ? maxSellQty : Math.floor((maxSellQty * ratio) / 100) * 100;
      setQuantity(Math.max(0, raw));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!stock || quantity <= 0) return;
    setSubmitting(true);
    try {
      await onOrder({
        symbol: stock.symbol,
        side,
        quantity,
        reason: side === "BUY" ? "模拟盘手动买入" : "模拟盘手动卖出",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="bg-terminal-panel border border-terminal-border rounded-xl p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-white">模拟盘快捷下单</h3>
        <span className="text-xs text-slate-400">
          {stock ? `${stock.name} (${stock.symbol})` : "--"}
        </span>
      </div>

      {/* 买入 / 卖出切换 */}
      <div className="grid grid-cols-2 gap-2 mb-4">
        <button
          type="button"
          onClick={() => setSide("BUY")}
          className={`py-2 rounded-lg text-sm font-semibold flex items-center justify-center gap-1.5 transition ${
            side === "BUY"
              ? "bg-ashare-up text-white shadow-lg shadow-red-500/20"
              : "bg-terminal-card text-slate-400 hover:text-white"
          }`}
        >
          <ArrowUpCircle className="w-4 h-4" />
          买入 (做多)
        </button>
        <button
          type="button"
          onClick={() => setSide("SELL")}
          className={`py-2 rounded-lg text-sm font-semibold flex items-center justify-center gap-1.5 transition ${
            side === "SELL"
              ? "bg-ashare-down text-slate-950 shadow-lg shadow-green-500/20"
              : "bg-terminal-card text-slate-400 hover:text-white"
          }`}
        >
          <ArrowDownCircle className="w-4 h-4" />
          卖出 (平仓)
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="flex justify-between text-xs text-slate-400">
          <span>当前市价</span>
          <span className="font-mono text-slate-200 font-semibold">
            ¥{price.toFixed(2)}
          </span>
        </div>

        <div>
          <label className="block text-xs text-slate-400 mb-1">
            委托数量（股，1手=100股）
          </label>
          <input
            type="number"
            step={100}
            min={100}
            value={quantity}
            onChange={(e) => setQuantity(Math.max(0, Number(e.target.value)))}
            className="w-full bg-terminal-card border border-terminal-border rounded-lg px-3 py-2 text-sm font-mono text-white focus:outline-none focus:border-blue-500"
          />
          <div className="grid grid-cols-4 gap-1.5 mt-2">
            {[
              { label: "1/4仓", r: 0.25 },
              { label: "1/2仓", r: 0.5 },
              { label: "3/4仓", r: 0.75 },
              { label: "全仓", r: 1.0 },
            ].map((b) => (
              <button
                key={b.label}
                type="button"
                onClick={() => applyFraction(b.r)}
                className="py-1 text-xs rounded bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
              >
                {b.label}
              </button>
            ))}
          </div>
        </div>

        <div className="bg-terminal-card/70 rounded-lg p-2.5 space-y-1.5 text-xs tabular-nums">
          <div className="flex justify-between">
            <span className="text-slate-400">
              {side === "BUY" ? "最大可买" : "当前可卖 (T+1)"}
            </span>
            <span className="text-slate-200 font-mono">
              {side === "BUY"
                ? `${maxBuyQty.toLocaleString()} 股`
                : `${maxSellQty.toLocaleString()} 股`}
            </span>
          </div>
          {side === "SELL" && currentPos && currentPos.frozen_qty > 0 && (
            <div className="flex justify-between text-amber-400">
              <span>今日买入冻结</span>
              <span className="font-mono">{currentPos.frozen_qty.toLocaleString()} 股</span>
            </div>
          )}
          <div className="flex justify-between">
            <span className="text-slate-400">预估成交额</span>
            <span className="text-slate-200 font-mono">
              ¥{estAmount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-400">
              预估税费 ({side === "SELL" ? "佣金+印花税" : "佣金+过户费"})
            </span>
            <span className="text-slate-300 font-mono">¥{estFee.toFixed(2)}</span>
          </div>
        </div>

        <button
          type="submit"
          disabled={submitting || !stock || quantity <= 0}
          className={`w-full py-2.5 rounded-lg text-sm font-semibold transition disabled:opacity-40 ${
            side === "BUY"
              ? "bg-ashare-up hover:bg-red-600 text-white"
              : "bg-ashare-down hover:bg-green-600 text-slate-950"
          }`}
        >
          {submitting
            ? "委托提交中..."
            : side === "BUY"
            ? `确认模拟买入 ${stock?.name ?? ""}`
            : `确认模拟卖出 ${stock?.name ?? ""}`}
        </button>

        <div className="flex items-start gap-1.5 text-[11px] text-slate-400 leading-relaxed pt-1">
          <ShieldAlert className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
          <span>
            严格模拟A股规则：T+1交收、100股一手、涨跌停拦截、万0.854佣金（免5）+过户费万0.1+卖出万5印花税。点击顶部“推进下一交易日”可解冻当日买入股份。
          </span>
        </div>
      </form>
    </div>
  );
};
