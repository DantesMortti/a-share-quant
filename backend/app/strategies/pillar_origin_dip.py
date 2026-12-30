from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class PillarOriginDipStrategy(BaseStrategy):
    """
    原创策略 2（V5.0反共识）：大阳起涨点“主力成本底”深蹲低吸 (Pillar-Origin Institutional Cost Support)
    核心原理：
    - 现代 A 股主力拉出放量大阳后，极少在高位直接连板让散户上车，而是故意连砸 3~12 天，
      把股价砸回那根放量大阳线的“起涨开盘价（主力真实建仓成本线）”附近把追高盘全洗哭；
    - 本策略故意放过高位追涨，专等深蹲回踩大阳起涨价 ±2.5% 且成交量萎缩至大阳日 60% 以下止跌时低吸！
    """

    meta = StrategyMeta(
        id="pillar_origin_dip",
        name="大阳起涨点主力成本底",
        style="原创反共识 · 成本底低吸",
        holding_period="2 ~ 6 个交易日",
        description="反做高位追涨：标记近4~14日放量大阳线，耐心等股价深蹲砸回大阳起涨成本价附近极度缩量止跌时低吸。",
        entry_rules=[
            "历史主力印记：过去 4~14 个交易日内出现过放量大阳线（涨幅 >= 4.5%，量比 >= 1.35）",
            "深蹲回踩成本底：当前收盘价回落至该大阳线开盘价附近（open * 0.980 ~ open * 1.028）",
            "浮筹洗净缩量：当日成交量萎缩至大阳日成交量的 62% 以下",
            "企稳特征：未出现大阴崩盘（涨幅 > -3.2%），且左侧双段分批建仓控制风险",
        ],
        exit_rules=[
            "反抽至大阳线收盘价附近或 RSI6 >= 70 迅速获利了结",
            "灵敏锁利轨：+3.2%保本 / +5.2%紧凑追踪止盈",
        ],
        default_params={
            "pillar_pct": 4.5,
            "vol_shrink_max": 0.62,
            "rsi6_exit": 70.0,
            "stop_loss_pct": 0.048,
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
        vol = float(row["volume"])
        pct = float(row["pct_change"])
        rsi6 = float(row["rsi6"])
        boll_mid = float(row["boll_mid"])

        matched = False
        pillar_open = 0.0
        pillar_close = 0.0
        pillar_pct = 0.0
        shrink_ratio = 1.0

        if idx >= 15:
            for k in range(4, 15):
                pr = df.iloc[idx - k]
                p_pct = float(pr["pct_change"])
                p_open = float(pr["open"])
                p_close = float(pr["close"])
                p_vol = float(pr["volume"])
                p_vr = float(pr["vol_ratio"])
                if p_pct >= p["pillar_pct"] and p_close > p_open and p_vr >= 1.35 and p_vol > 0:
                    near_origin = (p_open * 0.980 <= close <= p_open * 1.028)
                    dry_vol = vol <= p_vol * p["vol_shrink_max"]
                    stabilized = (-3.2 <= pct <= 2.8)
                    if near_origin and dry_vol and stabilized:
                        matched = True
                        pillar_open = p_open
                        pillar_close = p_close
                        pillar_pct = p_pct
                        shrink_ratio = vol / p_vol
                        break

        score = 26.0
        action = "HOLD"
        reason = "等待放量大阳标的深蹲回踩起涨成本底"

        if matched:
            action = "BUY"
            score = round(min(100.0, 82.0 + max(0.0, (0.65 - shrink_ratio) * 35.0)), 1)
            reason = (
                f"前放量大阳(+{pillar_pct:.1f}%)深蹲回踩起涨成本底({pillar_open:.2f})，"
                f"缩量至{shrink_ratio * 100:.0f}%浮筹洗净低吸"
            )
        elif rsi6 >= p["rsi6_exit"] or (close >= boll_mid * 1.015 and pct > 1.5):
            action = "SELL"
            reason = f"成本底反弹已修复至布林中轨/强势区(RSI6={rsi6:.1f})，主动落袋"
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
            stop_loss=round(max(close * 0.945, pillar_open * 0.965) if matched else close * 0.952, 2),
            take_profit=round(max(pillar_close, close * 1.08) if matched else close * 1.10, 2),
            suggested_pct=0.12,
            metrics={
                "pillar_open": round(pillar_open, 2),
                "shrink_pct": round(shrink_ratio * 100.0, 1),
                "rsi6": round(rsi6, 1),
            },
        )
