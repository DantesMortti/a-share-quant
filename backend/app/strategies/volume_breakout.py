from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class VolumeBreakoutStrategy(BaseStrategy):
    """
    策略1：趋势量价突破策略 (Volume-Price Breakout)
    核心逻辑：在多头趋势下捕捉放量突破近20日箱体高点的主升浪起点，过滤过度追高与无量假突破。
    """

    meta = StrategyMeta(
        id="volume_breakout",
        name="趋势量价突破",
        style="动量突破 · 追强",
        holding_period="2 ~ 5 个交易日",
        description="捕捉均线多头排列下的放量突破形态，顺势博取主升浪与次日溢价，严格过滤一字板与缩量假突破。",
        entry_rules=[
            "收盘价突破前20日高点（或距前高1%以内且收中阳线）",
            "量比 >= 1.5（成交量较近5日均量显著放大）",
            "MA5 > MA10 且收盘站稳 MA20（短中期多头结构）",
            "当日涨幅介于 2.0% ~ 8.5%（动能充足且未封死涨停）",
            "MACD 柱状线 > 0（多头动能占优）",
        ],
        exit_rules=[
            "收盘有效跌破 MA10 且收阴线",
            "放巨量滞涨（量比 > 2.2 且收阴）",
            "固定风控止损 -5% / 止盈 +12%",
        ],
        default_params={
            "vol_ratio_min": 1.5,
            "min_pct": 2.0,
            "max_pct": 8.5,
            "breakout_tolerance": 0.99,
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.12,
        },
    )

    def evaluate_bar(
        self,
        symbol: str,
        name: str,
        df: pd.DataFrame,
        idx: int,
        params: Optional[Dict[str, Any]] = None,
    ) -> StrategySignal:
        p = self.merge_params(params)
        row = df.iloc[idx]
        close = float(row["close"])
        open_p = float(row["open"])
        ma5 = float(row["ma5"])
        ma10 = float(row["ma10"])
        ma20 = float(row["ma20"])
        vol_ratio = float(row["vol_ratio"])
        pct = float(row["pct_change"])
        macd_hist = float(row["macd_hist"])
        high20_prev = row.get("high20_prev")
        high20 = float(high20_prev) if pd.notna(high20_prev) else close * 1.05

        is_breakout = close >= high20 * p["breakout_tolerance"]
        is_bull_ma = ma5 >= ma10 and close > ma20
        is_vol_expand = vol_ratio >= p["vol_ratio_min"]
        is_healthy_gain = p["min_pct"] <= pct <= p["max_pct"] and close > open_p
        is_macd_ok = macd_hist > 0

        # 计算信号综合评分 (0-100)
        score = 30.0
        if is_breakout:
            score += 25.0
        if is_vol_expand:
            score += min(20.0, (vol_ratio - 1.0) * 12.0)
        if is_bull_ma:
            score += 12.0
        if is_healthy_gain:
            score += 8.0
        if is_macd_ok:
            score += 5.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "未满足放量突破条件，观望等待"

        if is_breakout and is_vol_expand and is_bull_ma and is_healthy_gain and is_macd_ok:
            action = "BUY"
            reason = f"放量突破20日高点({high20:.2f})，量比{vol_ratio:.2f}，涨幅+{pct:.2f}%，MACD多头"
        elif (close < ma10 and close < open_p) or (vol_ratio > 2.2 and pct < -1.0):
            action = "SELL"
            reason = f"短线跌破10日均线({ma10:.2f})或放量滞涨，触发离场信号"
            score = round(max(60.0, 100.0 - score), 1)

        return StrategySignal(
            symbol=symbol,
            name=name,
            strategy_id=self.meta.id,
            strategy_name=self.meta.name,
            action=action,
            score=score,
            price=round(close, 2),
            date=str(row["date"]),
            reason=reason,
            stop_loss=round(close * (1.0 - p["stop_loss_pct"]), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.22,
            metrics={
                "vol_ratio": round(vol_ratio, 2),
                "pct_change": round(pct, 2),
                "high20_prev": round(high20, 2),
                "ma10": round(ma10, 2),
            },
        )
