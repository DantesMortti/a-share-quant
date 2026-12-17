from typing import Any, Dict, Optional, Tuple

from .config import LOT_SIZE


def calc_atr_stop_loss(
    entry_price: float,
    atr14: float,
    fallback_pct: float = 0.05,
    atr_mult: float = 1.8,
) -> float:
    """
    ATR 动态止损计算：
    - 兼顾不同板块波动率（创业板20% vs 主板大盘股），防止被正常洗盘扫出
    - 限制在 [-8%, -2.8%] 合理短线风控区间内
    """
    if atr14 <= 0 or entry_price <= 0:
        return round(entry_price * (1.0 - fallback_pct), 2)
    raw_sl = entry_price - atr_mult * atr14
    min_sl = entry_price * 0.92   # 单笔最大止损不超过 -8%
    max_sl = entry_price * 0.972  # 至少保留 2.8% 正常日内呼吸空间
    return round(min(max_sl, max(min_sl, raw_sl)), 2)


def calc_risk_parity_quantity(
    total_equity: float,
    available_cash: float,
    entry_price: float,
    stop_loss: float,
    max_position_pct: float = 0.24,
    risk_per_trade_pct: float = 0.018,
) -> int:
    """
    大师级风险平价仓位管理（Risk Parity Sizing）：
    - 单笔交易最大止损风险严格控制在总资产的 1.8% 以内
    - 同时受单票仓位上限（24%）与可用现金约束，自动按 A 股 100 股一手取整
    """
    if entry_price <= 0 or available_cash < entry_price * LOT_SIZE:
        return 0

    per_share_risk = max(entry_price - stop_loss, entry_price * 0.025)
    risk_budget = total_equity * risk_per_trade_pct
    risk_qty = int(risk_budget // per_share_risk)

    cap_budget = min(available_cash * 0.985, total_equity * max_position_pct)
    cap_qty = int(cap_budget // entry_price)

    raw_qty = min(risk_qty, cap_qty)
    lots = raw_qty // LOT_SIZE
    return max(0, lots * LOT_SIZE)


def evaluate_master_exit(
    pos: Dict[str, Any],
    close: float,
    ma5: float,
    time_stop_days: int = 3,
    breakeven_trigger_pct: float = 0.06,
    trailing_trigger_pct: float = 0.10,
    trailing_drawdown_pct: float = 0.038,
) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    大师级四维动态出场引擎（直接更新 pos 的 highest_price / stop_loss / risk_stage）：
    1. 移动追踪止盈（Trailing Stop）：
       - 浮盈 >= +6%：止损自动上移至保本线（avg_cost * 1.005），立于不败之地
       - 浮盈 >= +10%：启动最高价回撤 3.8% 追踪止盈，彻底解决固定止盈卖飞主升浪大牛股的问题
    2. ATR 动态止损：跌破当前有效止损线立即截断亏损
    3. 时间止损（Time Stop）：持有满 3 个交易日且收益在 [-1.5%, +2.0%] 横盘滞涨，果断换股释放资金
    """
    avg_cost = float(pos["avg_cost"])
    highest = max(float(pos.get("highest_price", avg_cost)), close)
    holding_days = int(pos.get("holding_days", 0))
    cur_sl = float(pos.get("stop_loss") or avg_cost * 0.95)

    peak_gain_pct = (highest / avg_cost - 1.0) if avg_cost > 0 else 0.0
    cur_gain_pct = (close / avg_cost - 1.0) if avg_cost > 0 else 0.0

    risk_stage = "正常风控"
    updated_sl = cur_sl

    # 阶段1：盈利达 +6%，上移止损至保本线
    if peak_gain_pct >= breakeven_trigger_pct:
        be_sl = round(avg_cost * 1.005, 2)
        if be_sl > updated_sl:
            updated_sl = be_sl
        risk_stage = "🛡️已保本"

    # 阶段2：盈利达 +10%，启动最高价回撤追踪止盈
    if peak_gain_pct >= trailing_trigger_pct:
        trail_sl = round(highest * (1.0 - trailing_drawdown_pct), 2)
        if trail_sl > updated_sl:
            updated_sl = trail_sl
        risk_stage = "🚀追踪止盈中"

    updates = {
        "highest_price": round(highest, 2),
        "stop_loss": round(updated_sl, 2),
        "risk_stage": risk_stage,
    }

    # 检查出场触发
    if close <= updated_sl:
        if risk_stage == "🚀追踪止盈中":
            return (
                f"[移动追踪止盈] 自高点¥{highest:.2f}回撤触发止盈线¥{updated_sl:.2f} (收益{cur_gain_pct * 100:+.2f}%)",
                updates,
            )
        if risk_stage == "🛡️已保本":
            return (
                f"[保本保护离场] 回落触及保本线¥{updated_sl:.2f} (收益{cur_gain_pct * 100:+.2f}%)",
                updates,
            )
        return (
            f"[ATR动态止损] 跌破止损线¥{updated_sl:.2f} (收益{cur_gain_pct * 100:+.2f}%)",
            updates,
        )

    # 浮盈超 12% 且跌破 MA5 动能线，锁定主升浪利润
    if peak_gain_pct >= 0.12 and ma5 > 0 and close < ma5 * 0.992:
        return (
            f"[5日线移动止盈] 主升浪后跌破MA5(¥{ma5:.2f})锁定利润 ({cur_gain_pct * 100:+.2f}%)",
            updates,
        )

    # 时间止损：持满 3 个交易日仍横盘不涨，果断腾笼换鸟
    if holding_days >= time_stop_days and -0.015 <= cur_gain_pct <= 0.020:
        return (
            f"[时间止损换股] 持有{holding_days}日横盘滞涨({cur_gain_pct * 100:+.2f}%)，释放资金切主线",
            updates,
        )

    return None, updates
