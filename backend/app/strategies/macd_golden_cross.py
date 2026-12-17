from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class MACDGoldenCrossStrategy(BaseStrategy):
    """
    策略5：MACD 水上金叉加速策略 (Above-Zero MACD Golden Cross)
    核心逻辑：捕捉 DIF/DEA 在零轴上方（强势多头区）形成金叉或红柱翻红加速的波段起爆点。
    """

    meta = StrategyMeta(
        id="macd_golden_cross",
        name="MACD水上金叉",
        style="动量加速 · 波段短线",
        holding_period="3 ~ 6 个交易日",
        description="聚焦零轴上方强势区的 MACD 金叉/红柱转正信号，配合成交量温和放大与均线多头，胜率高、回撤可控。",
        entry_rules=[
            "零轴上方强势区：MACD(DIF) >= -0.05 且当日 DIF 上穿 DEA（或红柱由负转正）",
            "价格站稳 MA5 与 MA20 上方，确认多头趋势有效",
            "当日收阳线且量比 >= 1.15（资金配合确认）",
            "RSI14 <= 72（未进入极端超买钝化区）",
        ],
        exit_rules=[
            "MACD 死叉（DIF 下穿 DEA）或绿柱放大",
            "有效跌破 MA10 均线",
            "固定风控：止损 -5% / 止盈 +13%",
        ],
        default_params={
            "vol_ratio_min": 1.15,
            "rsi_max": 72.0,
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.13,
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
        macd = float(row["macd"])
        signal = float(row["macd_signal"])
        macd_prev = float(row.get("macd_prev", macd))
        signal_prev = float(row.get("macd_signal_prev", signal))
        vol_ratio = float(row["vol_ratio"])
        rsi14 = float(row["rsi14"])

        golden_cross = macd_prev <= signal_prev and macd > signal
        above_zero = macd >= -0.05 and signal >= -0.10
        ma_ok = close > ma5 and close > ma20
        vol_ok = vol_ratio >= p["vol_ratio_min"] and close >= open_p and rsi14 <= p["rsi_max"]

        death_cross = macd_prev >= signal_prev and macd < signal

        score = 25.0
        if golden_cross:
            score += 32.0
        if above_zero:
            score += 18.0
        if ma_ok:
            score += 15.0
        if vol_ok:
            score += 10.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "等待 MACD 零轴上方金叉加速信号"

        if golden_cross and above_zero and ma_ok and vol_ok:
            action = "BUY"
            reason = f"MACD零轴上方金叉(DIF={macd:.3f}上穿DEA={signal:.3f})，量比{vol_ratio:.2f}，站稳MA20"
        elif death_cross or (close < ma10 and macd < signal):
            action = "SELL"
            reason = f"MACD死叉转弱或跌破MA10({ma10:.2f})，触发离场保护"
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
                "macd": round(macd, 3),
                "macd_signal": round(signal, 3),
                "vol_ratio": round(vol_ratio, 2),
                "rsi14": round(rsi14, 1),
            },
        )
