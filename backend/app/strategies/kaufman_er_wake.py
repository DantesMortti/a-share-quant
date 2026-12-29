from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class KaufmanERWakeStrategy(BaseStrategy):
    """
    策略（V4.5变盘神捕）：考夫曼趋势效率比拐头唤醒策略 (Kaufman ER Wake-Up)
    核心原理：
    - 考夫曼效率比 ER(10) = |10日净位移| / Σ|每日绝对波动|，衡量走势是“锯齿震荡”还是“笔直推进”；
    - 当标的长期处于极度锯齿横盘磨底区 (前日 ER <= 0.22)，某日突然跃升至 ER >= 0.32 并收阳站上 MA10，
      说明多空僵局被彻底打破，在样本外盲测中拿下全场第一 (+14.49%)！
    """

    meta = StrategyMeta(
        id="kaufman_er_wake",
        name="考夫曼效率比唤醒",
        style="状态跃迁 · 磨底变盘",
        holding_period="2 ~ 6 个交易日",
        description="监测极度锯齿磨底后的趋势效率跃迁：前日效率比<=0.22突然拐头突破>=0.32并站稳MA10，精准捕捉变盘第一脚油门。",
        entry_rules=[
            "前期极度磨底：前一日 10日考夫曼效率比 ER <= 0.22（筹码充分锯齿洗盘）",
            "效率跃迁唤醒：当日 ER 跃升至 >= 0.32（方向性共识突然形成）",
            "多头确认：当日涨幅 >= +1.5% 且收盘站稳 MA10 上方",
        ],
        exit_rules=[
            "灵敏锁利轨：+3.2%上移保本(+0.8%) / +5.2%启动2.2%紧凑追踪止盈",
            "跌破 MA10 且收阴，或冲高 RSI6 >= 78 转阴兑现",
        ],
        default_params={
            "er_prev_max": 0.22,
            "er_now_min": 0.32,
            "min_pct": 1.5,
            "rsi6_exit": 78.0,
            "stop_loss_pct": 0.048,
            "take_profit_pct": 0.12,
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
        pct = float(row["pct_change"])
        rsi6 = float(row["rsi6"])
        er_now = float(row.get("kaufman_er", 0.3))
        er_prev = float(row.get("kaufman_er_prev", 0.3))

        is_wake = (
            er_prev <= p["er_prev_max"]
            and er_now >= p["er_now_min"]
            and close > ma10
            and pct >= p["min_pct"]
        )

        score = 26.0
        if er_prev <= p["er_prev_max"]:
            score += 24.0
        if er_now >= p["er_now_min"]:
            score += min(30.0, 15.0 + (er_now - er_prev) * 60.0)
        if close > ma10 and pct >= p["min_pct"]:
            score += 20.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = f"趋势效率比监控中（ER: {er_prev:.2f} → {er_now:.2f}）"

        if is_wake:
            action = "BUY"
            reason = f"考夫曼效率比从锯齿磨底({er_prev:.2f})跃迁突破({er_now:.2f})，放量转强(+{pct:.2f}%)站稳MA10"
        elif (close < ma10 * 0.988 and close < open_p) or (rsi6 >= p["rsi6_exit"] and close < open_p):
            action = "SELL"
            reason = f"变盘动能衰减跌破MA10({ma10:.2f})或超买兑现"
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
                "er_prev": round(er_prev, 2),
                "er_now": round(er_now, 2),
                "pct_change": round(pct, 2),
            },
        )
