from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class QuantDumpExhaustStrategy(BaseStrategy):
    """
    原创策略 3（V5.0反共识）：量化砸盘衰竭 · 深度负乖离缩量止跌 (Quant-Dump Exhaustion)
    核心原理：
    - 专克现代 A 股量化私募连砸 2~3 天制造散户恐慌踩踏后的“空头子弹打光”瞬间；
    - 当股价远离 5 日线形成深度负乖离（Bias5 <= -3.0% 或前日 <= -3.6%），次日成交量较昨日骤缩 >= 15%
      且跌幅大幅收窄/收出止跌小K线，说明砸盘盘与恐慌割肉盘双双枯竭，极易迎来 2~4 天强势修复！
    """

    meta = StrategyMeta(
        id="quant_dump_exhaust",
        name="量化砸盘衰竭抄底",
        style="原创反共识 · 空头衰竭",
        holding_period="1 ~ 4 个交易日",
        description="捕捉连续急杀形成深度5日负乖离后，次日成交量骤缩且跌幅收窄的“空头子弹打光”瞬间，专吃暴力反抽。",
        entry_rules=[
            "深度负乖离：当日 Bias5 <= -3.0% 或昨日 Bias5 <= -3.6%（严重偏离短期均价）",
            "砸盘动能衰竭：当日成交量较昨日萎缩 >= 15%（vol <= vol_prev * 0.85）",
            "止跌确认：跌幅大幅收窄或转阳（-1.8% <= 涨幅 <= +2.5%），非继续放量下杀",
        ],
        exit_rules=[
            "快速反抽修复：Bias5 >= +1.5% 或 RSI6 >= 68 迅速落袋",
            "灵敏锁利轨：+3.2%保本 / +5.2%紧凑追踪止盈",
        ],
        default_params={
            "bias5_now": -3.0,
            "bias5_prev": -3.6,
            "vol_drop_max": 0.85,
            "rsi6_exit": 68.0,
            "stop_loss_pct": 0.045,
            "take_profit_pct": 0.085,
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
        vol = float(row["volume"])
        vol_prev = float(row.get("vol_prev", vol))
        pct = float(row["pct_change"])
        rsi6 = float(row["rsi6"])
        bias5 = float(row.get("bias5", 0.0))
        bias5_prev = float(row.get("bias5_prev", 0.0))

        deep_stretch = bias5 <= p["bias5_now"] or bias5_prev <= p["bias5_prev"]
        vol_exhausted = vol_prev > 0 and vol <= vol_prev * p["vol_drop_max"]
        stabilizing = -1.8 <= pct <= 2.5

        score = 26.0
        if deep_stretch:
            score += min(34.0, 18.0 + abs(min(bias5, bias5_prev)) * 4.0)
        if vol_exhausted:
            score += 22.0
        if stabilizing:
            score += 18.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = f"砸盘衰竭监控中（Bias5={bias5:.1f}%）"

        if deep_stretch and vol_exhausted and stabilizing:
            action = "BUY"
            drop_pct = (1.0 - vol / max(vol_prev, 1.0)) * 100.0
            reason = f"深度负乖离(Bias5={min(bias5, bias5_prev):.1f}%)后缩量-{drop_pct:.0f}%止跌({pct:+.2f}%)，空头衰竭低吸"
        elif bias5 >= 1.5 or rsi6 >= p["rsi6_exit"]:
            action = "SELL"
            reason = f"负乖离已修复转正(Bias5={bias5:+.1f}% / RSI6={rsi6:.1f})，超短反抽落袋"
            score = 84.0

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
            suggested_pct=0.12,
            metrics={
                "bias5": round(bias5, 2),
                "bias5_prev": round(bias5_prev, 2),
                "pct_change": round(pct, 2),
                "rsi6": round(rsi6, 1),
            },
        )
