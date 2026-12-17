from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class DragonMomentumStrategy(BaseStrategy):
    """
    策略4：龙头强势二波 / 涨停基因策略 (Dragon Second-Wave Momentum)
    核心逻辑：游资短线高频战法——先锁定近10日具备大阳/涨停基因的辨识度龙头，
    等待其强势横盘/浅调不破5-10日线后，捕捉再次放量转阳的二波启动点。
    """

    meta = StrategyMeta(
        id="dragon_momentum",
        name="龙头强势二波",
        style="游资接力 · 强势基因",
        holding_period="1 ~ 4 个交易日",
        description="筛选近10日拥有大阳/涨停基因的人气强势股，在缩量浅调守住短期均线后捕捉放量转阳二波启动。",
        entry_rules=[
            "强势基因：近10个交易日内出现过单日涨幅 >= 6.5% 的标志性大阳或涨停",
            "强势结构：收盘站稳 MA5 与 MA10 上方，且 MA5 >= MA10",
            "二次启动：当日收阳线（涨幅 1.5% ~ 8.5%）且量比 >= 1.25（资金回流）",
            "上影线过滤：上影线不超过实体与振幅的 45%，防止冲高回落派发",
        ],
        exit_rules=[
            "次日不能续强且收盘跌破 MA5 生命线",
            "出现长上影放巨量滞涨（量比 > 2.3 且收阴）",
            "严格短线风控：止损 -4.5% / 止盈 +15%",
        ],
        default_params={
            "gene_pct": 6.5,
            "vol_ratio_min": 1.25,
            "min_pct": 1.5,
            "max_pct": 8.5,
            "stop_loss_pct": 0.045,
            "take_profit_pct": 0.15,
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
        ma5 = float(row["ma5"])
        ma10 = float(row["ma10"])
        vol_ratio = float(row["vol_ratio"])
        pct = float(row["pct_change"])
        max_pct_10d = float(row.get("max_pct_10d", 0.0))

        has_gene = max_pct_10d >= p["gene_pct"]
        strong_ma = close >= ma5 and ma5 >= ma10 * 0.995
        relaunch = p["min_pct"] <= pct <= p["max_pct"] and close > open_p and vol_ratio >= p["vol_ratio_min"]

        candle_span = max(high - low, 0.01)
        upper_shadow_ratio = (high - max(open_p, close)) / candle_span
        clean_candle = upper_shadow_ratio <= 0.45

        score = 26.0
        if has_gene:
            score += 26.0
        if strong_ma:
            score += 18.0
        if relaunch:
            score += 20.0
        if clean_candle:
            score += 10.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = "等待具备强势基因的标的放量二波启动"

        if has_gene and strong_ma and relaunch and clean_candle:
            action = "BUY"
            reason = f"近10日有+{max_pct_10d:.1f}%强势基因，今日放量(量比{vol_ratio:.2f})中阳(+{pct:.2f}%)启动二波"
        elif (close < ma5 * 0.992 and close < open_p) or (vol_ratio > 2.3 and pct < -1.5):
            action = "SELL"
            reason = f"跌破5日强势线({ma5:.2f})或放量派发转弱，短线果断止盈/止损"
            score = round(max(62.0, 100.0 - score), 1)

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
                "max_pct_10d": round(max_pct_10d, 2),
                "vol_ratio": round(vol_ratio, 2),
                "pct_change": round(pct, 2),
                "ma5": round(ma5, 2),
            },
        )
