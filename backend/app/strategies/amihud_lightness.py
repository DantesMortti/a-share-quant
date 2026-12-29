from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class AmihudLightnessStrategy(BaseStrategy):
    """
    策略（V4.5反常识Alpha）：Amihud 无量轻盈控盘策略 (Amihud Illiquidity Lightness)
    核心原理：
    - 市场散户迷信“放巨量突破”，但 Amihud 流动性冲击因子 (|Ret|/Amount) 揭示了反向金矿：
    - 当标的用显著小于平时平均水平的成交额就能轻松拉升 +1.2%~+4.5% (amihud_lightness >= 1.55)，
      说明上方套牢抛压已枯竭、筹码高度锁死在强主力手中，轻盈起飞且回撤极小！
    """

    meta = StrategyMeta(
        id="amihud_lightness",
        name="Amihud轻盈控盘",
        style="反常识 · 锁仓轻盈起飞",
        holding_period="2 ~ 5 个交易日",
        description="反常识量价因子：寻找无需巨量、用极小资金就能轻松推涨的“无抛压锁仓控盘股”，回撤极小、夏普极高。",
        entry_rules=[
            "轻盈控盘确认：上涨日 Amihud 推涨效率 >= 近20日均值的 1.55 倍（上方无抛压）",
            "温和起飞：当日涨幅 +1.2% ~ +4.5% 且收阳线",
            "趋势健康：收盘站稳 MA20 上方",
        ],
        exit_rules=[
            "灵敏锁利轨：+3.2%上移保本(+0.8%) / +5.2%启动2.2%紧凑追踪止盈",
            "出现放巨量滞涨(量比>2.4且收阴)或有效跌破 MA10 离场",
        ],
        default_params={
            "lightness_min": 1.55,
            "rsi6_exit": 76.0,
            "stop_loss_pct": 0.045,
            "take_profit_pct": 0.11,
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
        ma10 = float(row["ma10"])
        ma20 = float(row["ma20"])
        pct = float(row["pct_change"])
        vol_r = float(row["vol_ratio"])
        rsi6 = float(row["rsi6"])
        lightness = float(row.get("amihud_lightness", 0.0))

        is_light_lift = (
            lightness >= p["lightness_min"]
            and close > ma20
            and close > open_p
            and 1.2 <= pct <= 4.5
        )

        score = 26.0
        if lightness >= p["lightness_min"]:
            score += min(44.0, 20.0 + lightness * 10.0)
        if close > ma20:
            score += 15.0
        if 1.2 <= pct <= 4.5:
            score += 15.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = f"筹码轻盈度监控中（Amihud比值{lightness:.2f}）"

        if is_light_lift:
            action = "BUY"
            reason = f"Amihud轻盈控盘(推涨效率达均值{lightness:.2f}倍)，无抛压轻松拉升+{pct:.2f}%，站稳MA20"
        elif (vol_r > 2.4 and close < open_p) or (rsi6 >= p["rsi6_exit"] and close < open_p) or close < ma10 * 0.985:
            action = "SELL"
            reason = f"筹码松动放量滞涨或跌破MA10({ma10:.2f})，锁定利润离场"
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
            stop_loss=round(close * (1.0 - p["stop_loss_pct"]), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.24,
            metrics={
                "amihud_lightness": round(lightness, 2),
                "pct_change": round(pct, 2),
                "vol_ratio": round(vol_r, 2),
            },
        )
