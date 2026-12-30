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


# 需要给足二波呼吸空间的「波段奔跑轨」策略；其余反抽/假跌破/突破策略采用「灵敏锁利轨」
RUN_TRACK_STRATEGIES = {"air_refuel", "dragon_momentum", "ma_pullback"}


def evaluate_master_exit(
    pos: Dict[str, Any],
    close: float,
    ma5: float,
    time_stop_days: int = 4,
    rsi6: float = 50.0,
    bias5: float = 0.0,
    vol_ratio: float = 1.0,
) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    V5.0 逆向微结构五维动态出场引擎（直接更新 pos 的 highest_price / stop_loss / risk_stage）：
    1. 灵敏锁利轨（贝塔错杀 / 大阳起涨底 / 量化砸盘衰竭 / RSI超跌 / 威科夫弹簧）：
       - 浮盈 >= +3.2%：立即上移止损至 +0.8% 净利保本线（覆盖双边滑点）
       - 浮盈 >= +5.2%：启动最高价回撤 2.2% 紧凑移动止盈，专治白马股涨 5% 又坐过山车！
    2. 波段奔跑轨（历史波段持仓兼容）：
       - 浮盈 >= +6.0%：上移止损至 +0.5% 保本线
       - 浮盈 >= +10.0%：启动最高价回撤 3.5% 移动追踪止盈
    3. ATR 动态止损：跌破当前有效止损线立即截断亏损
    4. 【V5.0 原创】逆向拥挤派发止盈：浮盈 >= +2.2% 且 5日乖离 >= +4.5% / RSI6 >= 74 / 量比 >= 1.5x 时，趁追涨盘扎堆直接派发锁利！
    5. 时间止损：持有满 4 个交易日仍在 [-1.5%, +1.5%] 横盘滞涨，果断换股释放资金
    """
    avg_cost = float(pos["avg_cost"])
    highest = max(float(pos.get("highest_price", avg_cost)), close)
    holding_days = int(pos.get("holding_days", 0))
    cur_sl = float(pos.get("stop_loss") or avg_cost * 0.95)
    strat_id = str(pos.get("strategy_id", ""))

    if strat_id in RUN_TRACK_STRATEGIES:
        breakeven_trigger_pct, breakeven_lock = 0.060, 1.005
        trailing_trigger_pct, trailing_drawdown_pct = 0.100, 0.035
    else:
        breakeven_trigger_pct, breakeven_lock = 0.032, 1.008
        trailing_trigger_pct, trailing_drawdown_pct = 0.052, 0.022

    peak_gain_pct = (highest / avg_cost - 1.0) if avg_cost > 0 else 0.0
    cur_gain_pct = (close / avg_cost - 1.0) if avg_cost > 0 else 0.0

    risk_stage = "正常风控"
    updated_sl = cur_sl

    # 阶段1：上移止损至保本锁利线
    if peak_gain_pct >= breakeven_trigger_pct:
        be_sl = round(avg_cost * breakeven_lock, 2)
        if be_sl > updated_sl:
            updated_sl = be_sl
        risk_stage = "🛡️已保本"

    # 阶段2：启动最高价回撤移动追踪止盈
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

    # 方案A 独立尾盘隔夜打板仓铁律：次日（holding_days >= 1）无论涨跌 100% 强制清仓，绝不过第二夜！
    if strat_id == "overnight_limit_gene" and holding_days >= 1:
        updates["risk_stage"] = "⚡次日必清执行"
        return (
            f"[尾盘打板次日必清] 严格执行T+1日内清仓铁律 (收益{cur_gain_pct * 100:+.2f}%)",
            updates,
        )

    # 检查出场触发
    if close <= updated_sl:
        if risk_stage == "🚀追踪止盈中":
            return (
                f"[移动追踪止盈] 自高点¥{highest:.2f}回撤触发止盈线¥{updated_sl:.2f} (收益{cur_gain_pct * 100:+.2f}%)",
                updates,
            )
        if risk_stage == "🛡️已保本":
            return (
                f"[保本锁利离场] 回落触及保本线¥{updated_sl:.2f} (收益{cur_gain_pct * 100:+.2f}%)",
                updates,
            )
        return (
            f"[ATR动态止损] 跌破止损线¥{updated_sl:.2f} (收益{cur_gain_pct * 100:+.2f}%)",
            updates,
        )

    # V5.0 原创机制4 · 逆向拥挤派发止盈：
    # A股急拉偏离MA5>=4.5%、RSI6>=74且放量>=1.5倍时，散户与追涨量化扎堆接盘 -> 直接趁放量把筹码派发给追高盘！
    if cur_gain_pct >= 0.022 and bias5 >= 4.5 and rsi6 >= 74.0 and vol_ratio >= 1.5:
        updates["risk_stage"] = "🎯逆向派发止盈"
        return (
            f"[逆向派发给追高盘] 5日乖离+{bias5:.1f}%/RSI6={rsi6:.0f}/量比{vol_ratio:.1f}x，趁情绪过热锁定利润({cur_gain_pct * 100:+.2f}%)",
            updates,
        )

    # 浮盈超 9.5% 且跌破 MA5 动能线，锁定主升浪利润
    if peak_gain_pct >= 0.095 and ma5 > 0 and close < ma5 * 0.993:
        return (
            f"[5日线移动止盈] 主升浪后跌破MA5(¥{ma5:.2f})锁定利润 ({cur_gain_pct * 100:+.2f}%)",
            updates,
        )

    # 时间止损：持满 4 个交易日仍横盘不涨，果断腾笼换鸟
    if holding_days >= time_stop_days and -0.015 <= cur_gain_pct <= 0.015:
        return (
            f"[时间止损换股] 持有{holding_days}日横盘滞涨({cur_gain_pct * 100:+.2f}%)，释放资金切主线",
            updates,
        )

    return None, updates
