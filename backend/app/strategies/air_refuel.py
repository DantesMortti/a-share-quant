from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class AirRefuelStrategy(BaseStrategy):
    """
    策略（V3.5晋级）：大阳后缩量悬停空中加油策略 (Air Refuel / High-Tight Consolidation)
    核心逻辑：前1~3日出现放量标志性大阳线（主力明牌进场），随后成交量骤缩至大阳日的62%以下，
    且收盘价稳守在大阳实体中上部不破，代表锁仓洗盘，尾盘潜伏博取二波爆发。
    """

    meta = StrategyMeta(
        id="air_refuel",
        name="大阳缩量悬停加油",
        style="锁仓洗盘 · 二波潜伏",
        holding_period="2 ~ 6 个交易日",
        description="主力放量大阳进场后极度缩量悬停于大阳实体上半部锁仓洗盘，回撤极小、二波爆发力强。",
        entry_rules=[
            "近1~3日出现标志性放量大阳线（涨幅 >= 3.6%，量比 >= 1.25）",
            "大阳次日至今日收盘价始终守住大阳实体上半部（>= 开盘 + 45%实体）",
            "今日极度缩量（成交量 <= 大阳日成交量的 62%）且振幅温和（-2.2%~+2.5%）",
            "站稳 MA10 且 MA10 >= MA20（短中期趋势健康）",
        ],
        exit_rules=[
            "波段奔跑轨：+6%保本 / +10%追踪止盈（给二波留足呼吸空间）",
            "有效跌破 MA10 支撑或短线冲高 RSI6 >= 75 转阴兑现",
        ],
        default_params={
            "pillar_pct": 3.6,
            "vol_shrink_max": 0.62,
            "rsi6_exit": 75.0,
            "stop_loss_pct": 0.048,
            "take_profit_pct": 0.14,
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
        vol = float(row["volume"])
        ma10 = float(row["ma10"])
        ma20 = float(row["ma20"])
        rsi6 = float(row["rsi6"])
        pct = float(row["pct_change"])

        found_pillar = False
        pillar_pct = 0.0
        vol_shrink = 1.0
        pillar_open = close * 0.95

        if idx >= 4:
            for k in (1, 2, 3):
                p_row = df.iloc[idx - k]
                p_pct = float(p_row["pct_change"])
                p_open = float(p_row["open"])
                p_close = float(p_row["close"])
                p_vol = float(p_row["volume"])
                p_vr = float(p_row["vol_ratio"])
                if p_pct >= p["pillar_pct"] and p_close > p_open and p_vr >= 1.25 and p_vol > 0:
                    mid_body = p_open + 0.45 * (p_close - p_open)
                    sub = df.iloc[idx - k + 1 : idx + 1]
                    if (
                        float(sub["close"].min()) >= mid_body
                        and vol <= p_vol * p["vol_shrink_max"]
                        and -2.2 <= pct <= 2.5
                        and close >= ma10
                        and ma10 >= ma20 * 0.99
                    ):
                        found_pillar = True
                        pillar_pct = p_pct
                        vol_shrink = vol / p_vol
                        pillar_open = p_open
                        break

        score = 30.0
        action = "HOLD"
        reason = "未出现大阳后缩量悬停锁仓形态"

        if found_pillar:
            action = "BUY"
            score = round(min(100.0, 82.0 + max(0.0, (0.65 - vol_shrink) * 40.0)), 1)
            reason = f"前大阳(+{pillar_pct:.1f}%)后极度缩量至{vol_shrink * 100:.0f}%悬停上半部锁仓，潜伏二波"
        elif close < ma10 * 0.99 or (rsi6 >= p["rsi6_exit"] and close < open_p):
            action = "SELL"
            reason = f"跌破10日均线({ma10:.2f})或冲高超买(RSI6={rsi6:.1f})转阴离场"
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
            stop_loss=round(max(close * 0.94, min(pillar_open * 0.995, close * (1.0 - p["stop_loss_pct"]))), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.23,
            metrics={
                "pillar_pct": round(pillar_pct, 2),
                "vol_shrink_pct": round(vol_shrink * 100.0, 1),
                "ma10": round(ma10, 2),
                "rsi6": round(rsi6, 1),
            },
        )
