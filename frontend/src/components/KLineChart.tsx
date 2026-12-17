import React, { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type CandlestickData,
  type HistogramData,
  type LineData,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { KLineResponse, StrategyMeta } from "../types";

interface Props {
  data: KLineResponse | null;
  loading: boolean;
  strategies: StrategyMeta[];
  activeStrategyId: string;
  onStrategyChange: (id: string) => void;
}

export const KLineChart: React.FC<Props> = ({
  data,
  loading,
  strategies,
  activeStrategyId,
  onStrategyChange,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !data || data.bars.length === 0) return;

    const chart = createChart(el, {
      layout: {
        background: { type: ColorType.Solid, color: "#111827" },
        textColor: "#94a3b8",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#1e293b" },
        horzLines: { color: "#1e293b" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
      },
      rightPriceScale: {
        borderColor: "#223047",
      },
      timeScale: {
        borderColor: "#223047",
        timeVisible: false,
      },
      width: el.clientWidth,
      height: 360,
    });

    // A股惯例：红涨绿跌
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#ef4444",
      downColor: "#22c55e",
      borderUpColor: "#ef4444",
      borderDownColor: "#22c55e",
      wickUpColor: "#ef4444",
      wickDownColor: "#22c55e",
    });

    const candles: CandlestickData<Time>[] = data.bars.map((b) => ({
      time: b.date as Time,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }));
    candleSeries.setData(candles);

    // 均线 MA5 / MA10 / MA20
    const ma5Series = chart.addLineSeries({
      color: "#f59e0b",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const ma10Series = chart.addLineSeries({
      color: "#38bdf8",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const ma20Series = chart.addLineSeries({
      color: "#c084fc",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });

    ma5Series.setData(
      data.bars
        .filter((b) => b.ma5 !== null)
        .map((b) => ({ time: b.date as Time, value: b.ma5! })) as LineData<Time>[]
    );
    ma10Series.setData(
      data.bars
        .filter((b) => b.ma10 !== null)
        .map((b) => ({ time: b.date as Time, value: b.ma10! })) as LineData<Time>[]
    );
    ma20Series.setData(
      data.bars
        .filter((b) => b.ma20 !== null)
        .map((b) => ({ time: b.date as Time, value: b.ma20! })) as LineData<Time>[]
    );

    // 成交量柱状图（底部 20% 区域）
    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });
    const volData: HistogramData<Time>[] = data.bars.map((b) => ({
      time: b.date as Time,
      value: b.volume,
      color: b.close >= b.open ? "rgba(239, 68, 68, 0.35)" : "rgba(34, 197, 94, 0.35)",
    }));
    volumeSeries.setData(volData);

    // 策略买卖点标记
    if (data.markers && data.markers.length > 0) {
      const markers: SeriesMarker<Time>[] = data.markers.map((m) => ({
        time: m.date as Time,
        position: m.action === "BUY" ? "belowBar" : "aboveBar",
        color: m.action === "BUY" ? "#ef4444" : "#22c55e",
        shape: m.action === "BUY" ? "arrowUp" : "arrowDown",
        text: m.action === "BUY" ? "B" : "S",
      }));
      candleSeries.setMarkers(markers);
    }

    chart.timeScale().fitContent();

    const observer = new ResizeObserver((entries) => {
      if (entries.length > 0) {
        chart.applyOptions({ width: entries[0].contentRect.width });
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [data]);

  const latest = data?.bars[data.bars.length - 1];
  const isUp = (latest?.pct_change ?? 0) >= 0;

  return (
    <div className="bg-terminal-panel border border-terminal-border rounded-xl overflow-hidden">
      <div className="px-4 py-3 border-b border-terminal-border flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-bold text-white">
                {data?.name ?? "加载中..."}
              </span>
              <span className="text-xs font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                {data?.symbol}
              </span>
              <span className="text-xs px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300">
                {data?.board} · 涨跌停 ±{Math.round((data?.price_limit_pct ?? 0.1) * 100)}%
              </span>
            </div>
            {latest && (
              <div className="flex items-center gap-3 mt-1 text-xs tabular-nums">
                <span className={`text-lg font-bold ${isUp ? "text-ashare-up" : "text-ashare-down"}`}>
                  ¥{latest.close.toFixed(2)}
                </span>
                <span className={isUp ? "text-ashare-up" : "text-ashare-down"}>
                  {isUp ? "+" : ""}
                  {latest.pct_change.toFixed(2)}%
                </span>
                <span className="text-amber-400">MA5 {latest.ma5?.toFixed(2)}</span>
                <span className="text-sky-400">MA10 {latest.ma10?.toFixed(2)}</span>
                <span className="text-purple-400">MA20 {latest.ma20?.toFixed(2)}</span>
                <span className="text-slate-400">RSI14 {latest.rsi14?.toFixed(1)}</span>
                <span className="text-slate-400">量比 {latest.vol_ratio?.toFixed(2)}</span>
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs text-slate-400">叠加买卖点策略:</span>
          <select
            value={activeStrategyId}
            onChange={(e) => onStrategyChange(e.target.value)}
            className="bg-terminal-card border border-terminal-border rounded-lg px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-blue-500"
          >
            {strategies.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="relative">
        {loading && (
          <div className="absolute inset-0 z-10 bg-terminal-panel/70 flex items-center justify-center text-sm text-slate-300">
            正在加载K线与技术指标...
          </div>
        )}
        <div ref={containerRef} className="w-full h-[360px]" />
      </div>
    </div>
  );
};
