from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class MAPullbackStrategy(BaseStrategy):
    """
    策略2：均线动量回踩策略 (MA Trend Pullback)
    核心逻辑：在明确上升趋势中不追高，等待股价缩量回踩10日均线获得支撑并再次转阳时低吸介入。
    """

    meta = StrategyMeta(
        id="ma_pullback",
        name="均线动量回踩",
        style="趋势低吸 · 稳健",
        holding_period="3 ~ 7 个交易日",
        description="寻找中期趋势向上的强势股，在其回踩10日均线附近企稳转阳时低吸，兼顾胜率与盈亏比。",
        entry_rules=[
            "上升趋势确认：MA10 > MA20 且 MA20 较5日前抬升",
            "近3日最低价曾回踩至 MA10 附近（<= MA10 * 1.018）且收盘守住 MA20",
            "当日企稳转阳（收阳线或站回MA5上方）",
            "RSI14 位于 40 ~ 66 健康区间，避免高位钝化接盘",
        ],
        exit_rules=[
            "收盘有效跌破 MA20 趋势生命线",
            "短线拉升过急导致 RSI14 > 78 且收阴兑现",
            "固定风控止损 -5% / 止盈 +12%",
        ],
        default_params={
            "pullback_band": 1.018,
            "rsi_min": 40.0,
            "rsi_max": 66.0,
            "rsi_exit": 78.0,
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
        rsi14 = float(row["rsi14"])
        vol_ratio = float(row["vol_ratio"])
        pct = float(row["pct_change"])

        ma20_prev5 = float(df.iloc[max(0, idx - 5)]["ma20"])
        is_uptrend = ma10 > ma20 and ma20 >= ma20_prev5 * 0.998

        recent_low = float(df.iloc[max(0, idx - 2) : idx + 1]["low"].min())
        touched_ma10 = recent_low <= ma10 * p["pullback_band"] and close >= ma20 * 0.995
        is_stabilized = (close > open_p and pct > 0.3) or (close > ma5 and pct > 0.5)
        is_rsi_healthy = p["rsi_min"] <= rsi14 <= p["rsi_max"]

        score = 28.0
        if is_uptrend:
            score += 24.0
        if touched_ma10:
            score += 22.0
        if is_stabilized:
            score += 16.0
        if is_rsi_healthy:
            score += 10.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "等待回踩均线支撑企稳信号"

        if is_uptrend and touched_ma10 and is_stabilized and is_rsi_healthy:
            action = "BUY"
            reason = f"上升趋势回踩MA10({ma10:.2f})企稳转阳，RSI14={rsi14:.1f}，量比{vol_ratio:.2f}"
        elif close < ma20 * 0.992 or (rsi14 > p["rsi_exit"] and close < open_p):
            action = "SELL"
            reason = f"跌破20日趋势线({ma20:.2f})或RSI超买({rsi14:.1f})转弱，执行止盈/止损"
            score = round(max(62.0, 100.0 - score), 1)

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
            stop_loss=round(min(ma20 * 0.985, close * (1.0 - p["stop_loss_pct"])), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.22,
            metrics={
                "ma10": round(ma10, 2),
                "ma20": round(ma20, 2),
                "rsi14": round(rsi14, 1),
                "vol_ratio": round(vol_ratio, 2),
            },
        )
