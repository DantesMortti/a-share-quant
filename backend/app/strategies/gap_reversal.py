from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class GapReversalStrategy(BaseStrategy):
    """
    策略（V3.5二轮晋级）：跳空强承接不补缺 / 恐慌低开大阳反包 (Gap-and-Go & Panic Wrap)
    核心逻辑：利用隔夜集合竞价情绪与日内承接的博弈，捕捉高赔率、极低回撤的狙击买点：
    1) 向上跳空不补缺：高开1.2%~4.2%且全天不回补昨收、放量收阳站稳MA20；
    2) 恐慌低开大阳反包：低开-1.2%~-4.8%后资金强力承接，收出实体大阳反包昨收（经典弱转强）。
    """

    meta = StrategyMeta(
        id="gap_reversal",
        name="跳空承接与低开反包",
        style="隔夜情绪 · 高赔率狙击",
        holding_period="2 ~ 5 个交易日",
        description="捕捉向上跳空全天不补缺的强抢筹信号，或恐慌低开后放量大阳反包昨收的弱转强狙击点（盈亏比超3:1）。",
        entry_rules=[
            "模式1(跳空不补缺)：高开 1.2%~4.2%，盘中最低不破昨收，放量(>=1.2)收阳且站稳MA20",
            "模式2(低开大阳反包)：低开 -1.2%~-4.8%，日内强势反包涨超开盘 >= 2.8% 且收复昨收",
        ],
        exit_rules=[
            "灵敏锁利轨：+3.2%保本(+0.8%) / +5.2%紧凑追踪止盈",
            "跌破 MA10 且收阴，或冲高 RSI6 >= 76 主动兑现",
        ],
        default_params={
            "rsi6_exit": 76.0,
            "stop_loss_pct": 0.045,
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
        low = float(row["low"])
        ma10 = float(row["ma10"])
        ma20 = float(row["ma20"])
        vol_r = float(row["vol_ratio"])
        rsi6 = float(row["rsi6"])
        prev_c = float(df.iloc[max(0, idx - 1)]["close"]) if idx >= 1 else open_p

        gap_pct = (open_p / prev_c - 1.0) * 100.0 if prev_c > 0 else 0.0
        body_pct = (close / open_p - 1.0) * 100.0 if open_p > 0 else 0.0

        gap_go = (
            1.2 <= gap_pct <= 4.2
            and low >= prev_c * 0.998
            and close > open_p
            and close > ma20
            and vol_r >= 1.2
        )
        panic_wrap = (
            -4.8 <= gap_pct <= -1.2
            and body_pct >= 2.8
            and close >= prev_c * 1.002
            and vol_r >= 1.1
        )

        score = 28.0
        action = "HOLD"
        reason = "未触发跳空不补缺或恐慌低开反包信号"

        if gap_go:
            action = "BUY"
            score = round(min(100.0, 82.0 + body_pct * 3.0 + vol_r * 3.0), 1)
            reason = f"跳空高开+{gap_pct:.1f}%全天不补缺口，放量(量比{vol_r:.2f})强承接收阳"
        elif panic_wrap:
            action = "BUY"
            score = round(min(100.0, 84.0 + body_pct * 3.0), 1)
            reason = f"恐慌低开{gap_pct:.1f}%后强力反包(日内+{body_pct:.1f}%)收复昨收，经典弱转强"
        elif (close < ma10 * 0.99 and close < open_p) or (rsi6 >= p["rsi6_exit"] and close < open_p):
            action = "SELL"
            reason = f"跌破MA10({ma10:.2f})转弱或短线超买(RSI6={rsi6:.1f})兑现"
            score = 80.0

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
            stop_loss=round(max(close * 0.945, min(prev_c * 0.99, close * (1.0 - p["stop_loss_pct"]))), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.23,
            metrics={
                "gap_pct": round(gap_pct, 2),
                "body_pct": round(body_pct, 2),
                "vol_ratio": round(vol_r, 2),
                "rsi6": round(rsi6, 1),
            },
        )
