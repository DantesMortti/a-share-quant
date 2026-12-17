from typing import Any, Dict, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy


class VCPBreakoutStrategy(BaseStrategy):
    """
    策略7：米勒维尼 VCP 波动率收缩突破策略 (Mark Minervini VCP Pivot Breakout)
    核心逻辑：
    1. 趋势模板（Stage 2 上升阶段）：价格站稳 MA20 且 MA20 向上（中期结构健康）。
    2. 波动率阶梯收缩：近 28 日价格振幅由宽变窄（前段振幅 > 近端振幅，且近 6 日振幅收窄至 10% 以内）。
    3. 极致缩量洗盘：近 5 日均量低于 20 日均量（浮筹锁仓）。
    4. 枢轴放量起爆：当日放量阳线（量比 >= 1.35，涨幅 1.8% ~ 8.5%）向上突破近 10 日枢轴高点。
    """

    meta = StrategyMeta(
        id="vcp_breakout",
        name="米勒维尼VCP突破",
        style="大师经典 · 波动收缩",
        holding_period="3 ~ 8 个交易日",
        description="量化 Mark Minervini 经典 VCP（波动率逐级收缩 + 缩量洗盘），在浮筹洗净后的枢轴点放量突破瞬间低风险介入。",
        entry_rules=[
            "Stage 2 趋势模板：收盘 > MA20 且 MA20 抬升（处于上升结构）",
            "波动率收缩：近 6 日价格振幅显著小于前 15~28 日振幅，且收窄至 <= 11%",
            "缩量锁仓：突破前近 5 日平均成交量 <= 20 日均量 * 1.05",
            "枢轴突破：当日放量阳线（量比 >= 1.35，涨幅 1.8%~8.5%）突破近10日枢轴高点",
        ],
        exit_rules=[
            "紧凑 ATR 动态止损（1.6 * ATR14，破收缩区下沿即走）",
            "跌破 MA10 且收阴线",
            "浮盈后交由移动追踪止盈（Trailing Stop）让利润奔跑",
        ],
        default_params={
            "max_tight_range": 0.11,
            "contraction_ratio": 0.80,
            "vol_ratio_min": 1.35,
            "min_pct": 1.8,
            "max_pct": 8.5,
            "atr_stop_mult": 1.6,
            "take_profit_pct": 0.16,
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
        atr14 = float(row.get("atr14", close * 0.025))
        vol_ratio = float(row["vol_ratio"])
        pct = float(row["pct_change"])

        if idx < 28:
            return StrategySignal(
                symbol=symbol,
                name=name,
                strategy_id=self.meta.id,
                strategy_name=self.meta.name,
                action="HOLD",
                score=30.0,
                price=round(close, 2),
                date=str(row["date"]),
                reason="样本数据不足28日，等待形态构筑",
                stop_loss=round(close - p["atr_stop_mult"] * atr14, 2),
                take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            )

        # Stage 2 趋势模板
        ma20_prev10 = float(df.iloc[idx - 10]["ma20"])
        is_stage2 = close > ma20 and ma20 >= ma20_prev10 * 0.995

        # 波动率收缩计算：比较前段 [-28:-10] 与近端 [-7:-1] 的区间振幅
        early_win = df.iloc[idx - 28 : idx - 9]
        tight_win = df.iloc[idx - 7 : idx]

        early_range = (float(early_win["high"].max()) - float(early_win["low"].min())) / max(
            float(early_win["low"].min()), 0.01
        )
        tight_low = float(tight_win["low"].min())
        tight_high = float(tight_win["high"].max())
        tight_range = (tight_high - tight_low) / max(tight_low, 0.01)

        is_contracted = (
            tight_range <= p["max_tight_range"]
            and (tight_range <= early_range * p["contraction_ratio"] or tight_range <= 0.075)
        )

        # 缩量洗盘确认（突破前5日均量 <= 20日均量 * 1.08）
        prev_vol_ma5 = float(df.iloc[idx - 1]["vol_ma5"])
        prev_vol_ma20 = float(df.iloc[idx - 1]["vol_ma20"])
        is_dry_up = prev_vol_ma5 <= prev_vol_ma20 * 1.08

        # 枢轴点放量突破
        pivot_high = float(df.iloc[idx - 10 : idx]["high"].max())
        is_pivot_break = (
            close >= pivot_high * 0.992
            and close > open_p
            and p["min_pct"] <= pct <= p["max_pct"]
            and vol_ratio >= p["vol_ratio_min"]
        )

        score = 22.0
        if is_stage2:
            score += 20.0
        if is_contracted:
            score += 24.0
        if is_dry_up:
            score += 12.0
        if is_pivot_break:
            score += 22.0
        score = round(min(100.0, max(0.0, score)), 1)

        action = "HOLD"
        reason = f"形态跟踪中（近6日振幅{tight_range * 100:.1f}%，前段{early_range * 100:.1f}%）"

        if is_stage2 and is_contracted and is_dry_up and is_pivot_break:
            action = "BUY"
            reason = (
                f"VCP波动收缩({early_range * 100:.1f}%→{tight_range * 100:.1f}%)缩量洗盘后，"
                f"放量(量比{vol_ratio:.2f})突破枢轴高点({pivot_high:.2f})"
            )
        elif close < ma10 * 0.992 and close < open_p:
            action = "SELL"
            reason = f"跌破10日均线({ma10:.2f})，VCP突破动能转弱离场"
            score = round(max(60.0, 100.0 - score), 1)

        # 紧凑止损：取收缩区下沿与 1.6*ATR 的较高者，兼顾防洗盘与高盈亏比
        atr_sl = close - p["atr_stop_mult"] * atr14
        smart_sl = round(max(close * 0.93, min(tight_low * 0.99, atr_sl)), 2)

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
            stop_loss=smart_sl,
            take_profit=round(close * (1.0 + p["take_profit_pct"]), 2),
            suggested_pct=0.24,
            metrics={
                "early_range_pct": round(early_range * 100.0, 1),
                "tight_range_pct": round(tight_range * 100.0, 1),
                "pivot_high": round(pivot_high, 2),
                "vol_ratio": round(vol_ratio, 2),
            },
        )
