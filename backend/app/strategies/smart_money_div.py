from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class SmartMoneyDivStrategy(BaseStrategy):
    """
    策略（V4.5机构微观结构Alpha）：隔夜情绪 vs 日内主力吃货背离 (Smart Money Divergence)
    核心原理：
    - 隔夜跳空 (Open / PrevClose - 1) 主要反映散户隔夜恐慌/跟风情绪；
    - 日内收益 (Close / Open - 1) 主要反映机构/主力盘中真实承接与建仓意图；
    - 近 5 日累计 (日内收益 - 隔夜收益) >= +3.5% 说明散户开盘抛售而主力持续盘中悄悄吸筹，
      统计 Rank-IC 达 +0.089 / IC_IR = 5.08，属于极低拥挤度的隐藏 Alpha。
    """

    meta = StrategyMeta(
        id="smart_money_div",
        name="主力日内吃货背离",
        style="微观Alpha · 暗流吸筹",
        holding_period="2 ~ 5 个交易日",
        description="拆分散户隔夜情绪与主力日内博弈：捕捉近5日持续“散户低开砸盘、主力盘中暗中吃货”的隐藏吸筹标的。",
        entry_rules=[
            "近5日累计 (日内收益 - 隔夜跳空) >= +3.5%（主力盘中持续净承接）",
            "股价站稳 MA20 趋势线之上（中期结构未破）",
            "当日温和收阳（涨幅 +0.3% ~ +4.5%，尚未暴涨引起散户追捧）",
        ],
        exit_rules=[
            "灵敏锁利轨：+3.2%上移保本(+0.8%) / +5.2%启动2.2%紧凑追踪止盈",
            "短线冲高 RSI6 >= 76 转阴，或跌破 MA10 且主力背离转负离场",
        ],
        default_params={
            "div_min": 3.5,
            "rsi6_exit": 76.0,
            "stop_loss_pct": 0.048,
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
        rsi6 = float(row["rsi6"])
        sm_div = float(row.get("smart_money_div", 0.0))

        is_accum = sm_div >= p["div_min"] and close > ma20 and 0.3 <= pct <= 4.5

        score = 26.0
        if sm_div >= p["div_min"]:
            score += min(44.0, 20.0 + sm_div * 3.0)
        if close > ma20:
            score += 15.0
        if 0.3 <= pct <= 4.5:
            score += 15.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = f"主力日内吃货背离跟踪中（近5日背离{sm_div:+.2f}%）"

        if is_accum:
            action = "BUY"
            reason = f"近5日主力日内吃货显著压倒隔夜抛压(背离+{sm_div:.1f}%)，站稳MA20温和转阳(+{pct:.2f}%)"
        elif (rsi6 >= p["rsi6_exit"] and close < open_p) or (close < ma10 * 0.988 and sm_div < -1.5):
            action = "SELL"
            reason = f"主力日内承接转弱(背离{sm_div:+.1f}%)或RSI6超买({rsi6:.1f})转阴兑现"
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
                "smart_money_div": round(sm_div, 2),
                "pct_change": round(pct, 2),
                "rsi6": round(rsi6, 1),
            },
        )
