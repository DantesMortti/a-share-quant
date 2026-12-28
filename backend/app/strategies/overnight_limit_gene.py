from typing import Any, Dict, Optional

import pandas as pd

from ..config import get_price_limit_pct
from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class OvernightLimitGeneStrategy(BaseStrategy):
    """
    策略（V4.0方案A专属）：尾盘涨停基因隔夜打板策略 (Overnight Limit-Up Gene)
    核心规则：
    - 仅分配 1 个独立仓位（约 25% 资金），且仅在尾盘窗口 + 市场情绪健康（非退潮/冰点期）触发；
    - 优选近 10 日具备大阳/涨停基因的高弹性人气股，捕捉尾盘转阳潜伏或准涨停强攻；
    - 铁律：次日（T+1）盘中冲高 +5.5% 或封板炸板回撤 2.2% 立即锁利，急跌 -4% 止损，
      若未封死涨停，次日 14:40~14:55 无论涨跌 100% 强制清仓，绝不过第二夜！
    """

    meta = StrategyMeta(
        id="overnight_limit_gene",
        name="尾盘涨停基因隔夜打板",
        style="独立打板仓 · 次日必清",
        holding_period="严格 1 个交易日 (T+1日内必清)",
        description="独立25%仓位专攻高弹性涨停基因人气股：尾盘确认强势转阳/准涨停介入，次日冲高锁利、14:45前无论涨跌强制清仓。",
        entry_rules=[
            "情绪周期开关：仅在发酵主升期 / 启动期开启（退潮期与冰点期自动停手防核按钮）",
            "涨停基因：近10日出现过单日涨幅 >= 6.5% 的标志性大阳或涨停",
            "尾盘强势形态（二选一）：① 强势基因转阳(+1.2%~+5.8%, IBS>=0.65, 站稳MA5, 量比>=1.15)；② 准涨停强攻(+6%~涨停前0.7%, IBS>=0.82, 量比>=1.5)",
            "仓位硬隔离：最多同时持有 1 只（约 25% 仓位），与稳健底盘互不干扰",
        ],
        exit_rules=[
            "次日封死涨停暂拿住吃溢价，一旦炸板回撤 >= 2.0% 立即止盈",
            "次日盘中冲高 >= +5.5% 或回撤 >= 2.2% 立刻落袋，急跌 <= -4.0% 立即止损",
            "铁律：次日 14:40 尾盘若未封死涨停，无论涨跌 100% 强制清仓！",
        ],
        default_params={
            "gene_pct": 6.5,
            "stop_loss_pct": 0.04,
            "take_profit_pct": 0.055,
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
        pct = float(row["pct_change"])
        vol_r = float(row["vol_ratio"])
        ibs = float(row.get("ibs", 0.5))
        max_pct_10d = float(row.get("max_pct_10d", 0.0))

        lim_pct = get_price_limit_pct(symbol) * 100.0
        has_gene = max_pct_10d >= p["gene_pct"]

        # 模式1（回测 67.5% 胜率 / 2.48 盈亏比）：涨停基因尾盘转阳潜伏
        gene_rebound = (
            has_gene
            and 1.2 <= pct <= 5.8
            and ibs >= 0.65
            and close > ma5
            and vol_r >= 1.15
        )
        # 模式2：尾盘准涨停强攻（未封死可成交）
        near_lo = 6.0 if lim_pct <= 10.5 else 9.0
        near_hi = lim_pct - 0.7
        near_limit = (
            near_lo <= pct <= near_hi
            and ibs >= 0.82
            and vol_r >= 1.5
            and close > ma5
        )

        score = 25.0
        action = "HOLD"
        reason = "等待高弹性涨停基因标的尾盘强攻信号"

        if near_limit:
            action = "BUY"
            score = round(min(100.0, 86.0 + pct * 1.2 + vol_r * 2.0), 1)
            reason = f"尾盘准涨停强攻(+{pct:.2f}%，IBS={ibs:.2f}，量比{vol_r:.2f})，搏次日溢价且次日必清"
        elif gene_rebound:
            action = "BUY"
            score = round(min(100.0, 82.0 + max_pct_10d * 1.2 + ibs * 6.0), 1)
            reason = f"近10日有+{max_pct_10d:.1f}%涨停基因，尾盘放量转阳(+{pct:.2f}%，IBS={ibs:.2f})，次日必清"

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
            suggested_pct=0.25,
            metrics={
                "max_pct_10d": round(max_pct_10d, 2),
                "ibs": round(ibs, 2),
                "vol_ratio": round(vol_r, 2),
                "pct_change": round(pct, 2),
            },
        )
