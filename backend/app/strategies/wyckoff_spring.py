from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class WyckoffSpringStrategy(BaseStrategy):
    """
    策略（V3.5晋级）：威科夫弹簧假跌破策略 (Wyckoff Spring / Bear Trap)
    核心逻辑：专门反做假跌破——盘中最低价刺破近15日箱体低点（猎杀散户与传统量化止损盘），
    但收盘强势拉回支撑位上方收出探底阳线/长下影，配合灵敏锁利止盈，胜率与盈亏比极高。
    """

    meta = StrategyMeta(
        id="wyckoff_spring",
        name="威科夫弹簧假跌破",
        style="猎杀止损 · 反做假破",
        holding_period="2 ~ 5 个交易日",
        description="反做假跌破洗盘：盘中刺破15日支撑低点扫掉止损盘后，当日收盘强势拉回支撑上方，胜率近60%。",
        entry_rules=[
            "盘中最低价跌破近15日箱体支撑低点（low < low15_prev * 0.998）",
            "当日收盘强势拉回15日前低上方（close > low15_prev * 1.001）",
            "出现强烈承接拒绝形态（收阳线或日内收盘强度 IBS >= 0.55）",
            "非恐慌巨量出逃（量比 < 1.9）",
        ],
        exit_rules=[
            "灵敏锁利轨：+3.2%上移保本(+0.8%) / +5.2%启动2.2%紧凑追踪止盈",
            "反抽进入超买区（RSI6 >= 72 或触及布林上轨）主动兑现",
            "紧凑止损：跌破弹簧下影线或 ATR 动态止损",
        ],
        default_params={
            "ibs_min": 0.55,
            "vol_ratio_max": 1.9,
            "rsi6_exit": 72.0,
            "stop_loss_pct": 0.045,
            "take_profit_pct": 0.10,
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
        high = float(row["high"])
        low = float(row["low"])
        boll_upper = float(row["boll_upper"])
        rsi6 = float(row["rsi6"])
        vol_r = float(row["vol_ratio"])
        low15 = row.get("low15_prev")
        low15_v = float(low15) if pd.notna(low15) else low * 0.95

        pierced = low < low15_v * 0.998
        recovered = close > low15_v * 1.001
        span = max(high - low, 0.01)
        ibs = (close - low) / span
        strong_rejection = (close >= open_p or ibs >= p["ibs_min"]) and vol_r < p["vol_ratio_max"]

        score = 26.0
        if pierced:
            score += 24.0
        if recovered:
            score += 24.0
        if strong_rejection:
            score += min(26.0, 12.0 + ibs * 16.0)
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "未出现弹簧假跌破洗盘信号"

        if pierced and recovered and strong_rejection:
            action = "BUY"
            reason = f"盘中刺破15日前低({low15_v:.2f})扫止损后强势拉回(IBS={ibs:.2f})，威科夫弹簧洗盘确认"
        elif rsi6 >= p["rsi6_exit"] or close >= boll_upper * 0.995:
            action = "SELL"
            reason = f"弹簧反抽进入短线强势超买区(RSI6={rsi6:.1f})，主动锁利兑现"
            score = round(max(65.0, 100.0 - score), 1)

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
            stop_loss=round(max(close * 0.94, low * 0.992), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.23,
            metrics={
                "low15_prev": round(low15_v, 2),
                "ibs": round(ibs, 2),
                "vol_ratio": round(vol_r, 2),
                "rsi6": round(rsi6, 1),
            },
        )
