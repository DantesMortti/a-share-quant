from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class BetaMispricingStrategy(BaseStrategy):
    """
    原创策略 1（V5.0反共识）：强股弱市“贝塔错杀”套利 (Index-Drag Beta Mispricing)
    核心原理：
    - 区别于盲目抄底弱势阴跌股：先锁定中期趋势完好（站稳 MA60 附近且 MA20 >= MA60*0.98）的强势核心股；
    - 平时绝不追涨阳线，专等大盘普跌把强股无辜拖下水、缩量急跌（-5.8%~-1.8%，Bias5 <= -2.0%）时尾盘精准低吸；
    - 大盘一旦企稳，被贝塔无辜错杀的强势龙头修复速度远超普通股，反抽过 MA5/MA10 即落袋。
    """

    meta = StrategyMeta(
        id="beta_mispricing",
        name="强股弱市贝塔错杀",
        style="原创反共识 · 强股低吸",
        holding_period="2 ~ 5 个交易日",
        description="只抄中期强势核心股的底：绝不追涨，专等大盘情绪拖累导致的缩量急跌错杀时分批低吸，反抽迅速落袋。",
        entry_rules=[
            "中期强势结构：股价未破大趋势（close >= MA60 * 0.96 且 MA20 >= MA60 * 0.98）",
            "无辜急跌错杀：当日下跌 -5.8% ~ -1.8% 且相对 MA5 形成明显负乖离（Bias5 <= -2.0%）",
            "非利空放量出逃：量比 <= 1.35（确认是流动性/大盘拖累而非主力恐慌砸盘）",
            "左侧双段建仓：首仓先打 12% 试探，若次日再缩量回调 2.5%~5.5% 自动补 12% 摊薄成本",
        ],
        exit_rules=[
            "灵敏锁利轨：+3.2%保本(+0.8%) / +5.2%紧凑追踪止盈",
            "反抽修复至 MA5 上方且 RSI6 >= 68，或触发逆向过热派发信号立即落袋",
        ],
        default_params={
            "bias5_max": -2.0,
            "vol_ratio_max": 1.35,
            "rsi6_exit": 68.0,
            "stop_loss_pct": 0.048,
            "take_profit_pct": 0.09,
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
        ma5 = float(row["ma5"])
        ma20 = float(row["ma20"])
        ma60 = float(row["ma60"])
        pct = float(row["pct_change"])
        vol_r = float(row["vol_ratio"])
        rsi6 = float(row["rsi6"])
        bias5 = float(row.get("bias5", 0.0))

        strong_mid = close >= ma60 * 0.96 and ma20 >= ma60 * 0.98
        mispriced_dip = (-5.8 <= pct <= -1.8) and bias5 <= p["bias5_max"] and vol_r <= p["vol_ratio_max"]

        score = 25.0
        if strong_mid:
            score += 25.0
        if mispriced_dip:
            score += min(50.0, 26.0 + abs(bias5) * 6.0)
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "等待中期强势股被市场错杀缩量急跌买点"

        if strong_mid and mispriced_dip:
            action = "BUY"
            reason = f"中期强势结构(MA20>=MA60)遭遇缩量错杀({pct:.2f}%，Bias5={bias5:.1f}%，量比{vol_r:.2f})，左侧低吸"
        elif (close > ma5 * 1.012 and rsi6 >= p["rsi6_exit"]) or rsi6 >= 74.0:
            action = "SELL"
            reason = f"错杀已充分修复(RSI6={rsi6:.1f}站上MA5)，果断兑现落袋"
            score = 82.0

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
                "pct_change": round(pct, 2),
                "vol_ratio": round(vol_r, 2),
                "rsi6": round(rsi6, 1),
            },
        )
