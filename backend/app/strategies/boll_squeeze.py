from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class BollSqueezeStrategy(BaseStrategy):
    """
    策略6：布林带极窄缩口变盘突破策略 (Bollinger Band Squeeze Breakout)
    核心逻辑：波动率极度收敛（布林带宽处于近25日低位分位）后往往迎来剧烈变盘，
    捕捉向上放量阳线开口突破的第一根变盘阳线。
    """

    meta = StrategyMeta(
        id="boll_squeeze",
        name="布林缩口变盘突破",
        style="蓄势变盘 · 先手突破",
        holding_period="2 ~ 5 个交易日",
        description="监测筹码高度收敛后的布林带极窄缩口形态，在向上放量突破上轨/强压位的第一时间介入。",
        entry_rules=[
            "筹码收敛：布林带宽处于近25日低位区间（<= 30%分位或绝对宽度 < 14%）",
            "向上变盘：收盘价强势突破布林上轨（或距上轨1%以内且站稳中轨）",
            "量能确认：当日收阳线（涨幅 1.8% ~ 8.5%）且量比 >= 1.35",
            "趋势配合：MA5 >= MA10",
        ],
        exit_rules=[
            "跌回布林中轨(MA20)下方，说明假突破立即止损",
            "远离上轨后出现放量长阴线",
            "固定风控：止损 -4.5% / 止盈 +13%",
        ],
        default_params={
            "max_width_abs": 0.14,
            "vol_ratio_min": 1.35,
            "min_pct": 1.8,
            "max_pct": 8.5,
            "stop_loss_pct": 0.045,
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
        boll_upper = float(row["boll_upper"])
        boll_mid = float(row["boll_mid"])
        boll_width = float(row.get("boll_width", 0.20))
        q25 = row.get("boll_width_q25")
        width_thresh = float(q25) if pd.notna(q25) else p["max_width_abs"]
        vol_ratio = float(row["vol_ratio"])
        pct = float(row["pct_change"])

        # 检查前一日或当日处于缩口蓄势区
        prev_width = float(df.iloc[max(0, idx - 1)].get("boll_width", boll_width))
        is_squeezed = min(boll_width, prev_width) <= max(width_thresh, p["max_width_abs"])
        is_breakout = close >= boll_upper * 0.99 and close > boll_mid
        is_vol_price_ok = (
            p["min_pct"] <= pct <= p["max_pct"]
            and close > open_p
            and vol_ratio >= p["vol_ratio_min"]
            and ma5 >= ma10 * 0.995
        )

        score = 26.0
        if is_squeezed:
            score += 24.0
        if is_breakout:
            score += 26.0
        if is_vol_price_ok:
            score += 24.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "未触发布林缩口向上变盘信号"

        if is_squeezed and is_breakout and is_vol_price_ok:
            action = "BUY"
            reason = f"布林缩口(带宽{prev_width * 100:.1f}%)放量开口突破上轨({boll_upper:.2f})，量比{vol_ratio:.2f}"
        elif close < boll_mid * 0.995 and close < open_p:
            action = "SELL"
            reason = f"回落跌破布林中轨({boll_mid:.2f})，变盘动能衰竭离场"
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
            stop_loss=round(min(boll_mid * 0.99, close * (1.0 - p["stop_loss_pct"])), 2),
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.22,
            metrics={
                "boll_width_pct": round(boll_width * 100.0, 2),
                "boll_upper": round(boll_upper, 2),
                "vol_ratio": round(vol_ratio, 2),
                "pct_change": round(pct, 2),
            },
        )
