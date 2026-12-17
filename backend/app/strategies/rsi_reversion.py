from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class RSIReversionStrategy(BaseStrategy):
    """
    策略3：RSI 超跌均值回归策略 (RSI Oversold Mean Reversion)
    核心逻辑：在情绪恐慌急跌、RSI进入深度超卖且触及布林下轨后，捕捉止跌反抽的高赔率短线反弹。
    """

    meta = StrategyMeta(
        id="rsi_reversion",
        name="RSI超跌均值回归",
        style="逆势低吸 · 反弹",
        holding_period="1 ~ 4 个交易日",
        description="利用布林带下轨与RSI短周期超卖共振，在急跌缩量止跌时博弈超跌反抽，反弹至中轨迅速落袋。",
        entry_rules=[
            "短期超卖：RSI6 <= 28 或 RSI14 <= 34",
            "价格触及或跌破布林带下轨（最低价 <= BOLL下轨 * 1.015）",
            "出现止跌特征：当日收阳线，或收出较长下影线且跌幅收窄（>-4%）",
            "非放量崩盘（量比 < 2.2，避免利空踩踏飞刀）",
        ],
        exit_rules=[
            "反弹触及布林带中轨（MA20）或 RSI6 >= 70 迅速获利了结",
            "严格执行固定止损 -4.5%（防阴跌不止）",
        ],
        default_params={
            "rsi6_buy": 28.0,
            "rsi14_buy": 34.0,
            "rsi6_sell": 70.0,
            "boll_band": 1.015,
            "stop_loss_pct": 0.045,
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
        open_p = float(row["open"])
        low = float(row["low"])
        high = float(row["high"])
        rsi6 = float(row["rsi6"])
        rsi14 = float(row["rsi14"])
        boll_lower = float(row["boll_lower"])
        boll_mid = float(row["boll_mid"])
        vol_ratio = float(row["vol_ratio"])
        pct = float(row["pct_change"])

        is_oversold = rsi6 <= p["rsi6_buy"] or rsi14 <= p["rsi14_buy"]
        near_lower = low <= boll_lower * p["boll_band"]

        candle_range = max(high - low, 0.01)
        lower_shadow_ratio = (min(open_p, close) - low) / candle_range
        is_stabilizing = (close >= open_p or lower_shadow_ratio >= 0.35) and pct > -4.0
        not_panic_crash = vol_ratio < 2.2

        score = 25.0
        if is_oversold:
            score += 30.0
        if near_lower:
            score += 20.0
        if is_stabilizing:
            score += 15.0
        if not_panic_crash:
            score += 10.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "未处于超跌止跌共振区，继续观望"

        if is_oversold and near_lower and is_stabilizing and not_panic_crash:
            action = "BUY"
            reason = f"RSI超卖(RSI6={rsi6:.1f}/RSI14={rsi14:.1f})且触及布林下轨({boll_lower:.2f})止跌"
        elif rsi6 >= p["rsi6_sell"] or close >= boll_mid * 1.005:
            action = "SELL"
            reason = f"已反抽至布林中轨({boll_mid:.2f})或RSI6={rsi6:.1f}进入强势区，获利了结"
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
            take_profit=round(max(boll_mid, close * (1.0 + p["take_profit_pct"])), 2),
            suggested_pct=0.18,
            metrics={
                "rsi6": round(rsi6, 1),
                "rsi14": round(rsi14, 1),
                "boll_lower": round(boll_lower, 2),
                "boll_mid": round(boll_mid, 2),
            },
        )
