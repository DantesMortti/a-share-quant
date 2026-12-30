import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .config import (
    COMMISSION_RATE,
    DEFAULT_WATCHLIST,
    LOT_SIZE,
    MIN_COMMISSION,
    STAMP_TAX_RATE,
    TRANSFER_FEE_RATE,
    get_price_limit_pct,
)
from .data_provider import market_data
from .risk_manager import (
    calc_atr_stop_loss,
    calc_risk_parity_quantity,
    evaluate_master_exit,
)
from .strategies.registry import STRATEGIES, get_strategy


def calc_trade_fee(side: str, amount: float) -> float:
    """精确计算A股交易费用（佣金+过户费+卖出印花税）。"""
    commission = max(MIN_COMMISSION, amount * COMMISSION_RATE)
    transfer_fee = amount * TRANSFER_FEE_RATE
    stamp_tax = amount * STAMP_TAX_RATE if side == "SELL" else 0.0
    return round(commission + transfer_fee + stamp_tax, 2)


def is_limit_up(close: float, prev_close: float, symbol: str) -> bool:
    if prev_close <= 0:
        return False
    limit = get_price_limit_pct(symbol)
    return (close - prev_close) / prev_close >= (limit - 0.004)


def is_limit_down(close: float, prev_close: float, symbol: str) -> bool:
    if prev_close <= 0:
        return False
    limit = get_price_limit_pct(symbol)
    return (close - prev_close) / prev_close <= -(limit - 0.004)


def run_backtest(
    strategy_id: str,
    symbols: Optional[List[str]] = None,
    days: int = 180,
    initial_cash: float = 300_000.0,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.12,
    max_positions: int = 4,
    slippage_pct: float = 0.0015,
    params: Optional[Dict[str, Any]] = None,
    start_offset: Optional[int] = None,
    end_offset: Optional[int] = None,
) -> Dict[str, Any]:
    """
    严格遵守 A 股交易规则的组合回测引擎（V2.5）：
    - T+1：当日买入次日才允许卖出
    - 涨跌停拦截：封涨停无法买入，封跌停无法卖出
    - 100股一手整数倍 + ATR动态止损 + 风险平价仓位 + 移动追踪止盈 + 3日时间止损
    - 真实双边滑点（默认 0.15%）+ 万0.854免5佣金 + 0印花税
    """
    strategy = get_strategy(strategy_id)
    target_symbols = symbols or [item["symbol"] for item in DEFAULT_WATCHLIST]

    # 拉取所有标的历史数据并对齐日期轴
    data_map: Dict[str, pd.DataFrame] = {}
    name_map: Dict[str, str] = {}
    all_dates_set = set()

    for sym in target_symbols:
        df, _ = market_data.get_daily_bars(sym, days=days + 50)
        if len(df) < 35:
            continue
        data_map[sym] = df.reset_index(drop=True)
        name_map[sym] = market_data.get_stock_meta(sym)["name"]
        all_dates_set.update(df["date"].tolist())

    if not data_map:
        raise ValueError("没有可用的历史行情数据进行回测")

    all_dates = sorted(all_dates_set)
    # 预留前 28 个交易日作为指标预热期（满足 VCP 28日窗口）
    sim_dates = all_dates[min(28, len(all_dates) - 10) :]
    if len(sim_dates) > days:
        sim_dates = sim_dates[-days:]

    if start_offset is not None or end_offset is not None:
        s_i = start_offset or 0
        e_i = end_offset if end_offset is not None else len(sim_dates)
        sim_dates = sim_dates[s_i:e_i]
        if len(sim_dates) < 10:
            raise ValueError("切分后的回测区间交易日不足10天")

    # 为快速索引构建 date -> row_idx 映射
    date_idx_map: Dict[str, Dict[str, int]] = {
        sym: {str(d): idx for idx, d in enumerate(df["date"].tolist())}
        for sym, df in data_map.items()
    }

    cash = float(initial_cash)
    # positions[sym] = {qty, avg_cost, buy_date, stop_loss, take_profit}
    positions: Dict[str, Dict[str, Any]] = {}
    trades: List[Dict[str, Any]] = []
    equity_curve: List[Dict[str, Any]] = []

    # 等权股票池基准
    benchmark_base: Dict[str, float] = {}

    for cur_date in sim_dates:
        # 1. 先检查已有持仓的卖出（T+1: buy_date < cur_date）
        for sym in list(positions.keys()):
            pos = positions[sym]
            idx = date_idx_map[sym].get(cur_date)
            if idx is None or idx < 1:
                continue
            df = data_map[sym]
            row = df.iloc[idx]
            prev_row = df.iloc[idx - 1]
            close = float(row["close"])
            prev_close = float(prev_row["close"])

            # T+1 限制：当日买入不可卖
            if pos["buy_date"] >= cur_date:
                continue
            pos["holding_days"] = int(pos.get("holding_days", 0)) + 1

            # 跌停无法卖出
            if is_limit_down(close, prev_close, sym):
                continue

            ma5 = float(row.get("ma5", close))
            rsi6 = float(row.get("rsi6", 50.0))
            bias5 = float(row.get("bias5", 0.0))
            vol_ratio = float(row.get("vol_ratio", 1.0))
            sell_reason, risk_updates = evaluate_master_exit(
                pos,
                close=close,
                ma5=ma5,
                rsi6=rsi6,
                bias5=bias5,
                vol_ratio=vol_ratio,
            )
            pos.update(risk_updates)

            if not sell_reason:
                sig = strategy.evaluate_bar(sym, name_map[sym], df, idx, params=params)
                if sig.action == "SELL":
                    sell_reason = sig.reason

            if sell_reason:
                qty = int(pos["qty"])
                exec_price = round(close * (1.0 - slippage_pct), 2)
                amount = round(qty * exec_price, 2)
                fee = calc_trade_fee("SELL", amount)
                cost_basis = qty * pos["avg_cost"]
                pnl = round(amount - fee - cost_basis, 2)
                pnl_pct = round((pnl / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
                cash += amount - fee
                trades.append(
                    {
                        "date": cur_date,
                        "symbol": sym,
                        "name": name_map[sym],
                        "side": "SELL",
                        "quantity": qty,
                        "price": exec_price,
                        "amount": amount,
                        "fee": fee,
                        "pnl": pnl,
                        "pnl_pct": pnl_pct,
                        "reason": sell_reason,
                    }
                )
                del positions[sym]

        # 2. 扫描买入机会
        if len(positions) < max_positions:
            candidates = []
            for sym, df in data_map.items():
                if sym in positions:
                    continue
                idx = date_idx_map[sym].get(cur_date)
                if idx is None or idx < 22:
                    continue
                row = df.iloc[idx]
                prev_row = df.iloc[idx - 1]
                close = float(row["close"])
                prev_close = float(prev_row["close"])
                if is_limit_up(close, prev_close, sym):
                    continue
                sig = strategy.evaluate_bar(sym, name_map[sym], df, idx, params=params)
                if sig.action == "BUY":
                    candidates.append((sig.score, sym, close, sig))

            candidates.sort(key=lambda x: -x[0])
            slots = max_positions - len(positions)

            # 计算当前总权益以确定目标单票金额
            mv_now = sum(
                positions[s]["qty"] * float(data_map[s].iloc[date_idx_map[s][cur_date]]["close"])
                for s in positions
                if cur_date in date_idx_map[s]
            )
            total_equity_now = cash + mv_now
            target_alloc = total_equity_now / max_positions

            for _, sym, close, sig in candidates[:slots]:
                idx_buy = date_idx_map[sym][cur_date]
                atr14 = float(data_map[sym].iloc[idx_buy].get("atr14", close * 0.025))
                exec_price = round(close * (1.0 + slippage_pct), 2)
                smart_sl = calc_atr_stop_loss(exec_price, atr14, fallback_pct=stop_loss_pct)
                qty = calc_risk_parity_quantity(
                    total_equity=total_equity_now,
                    available_cash=cash,
                    entry_price=exec_price,
                    stop_loss=smart_sl,
                    max_position_pct=min(0.28, 1.0 / max_positions),
                )
                if qty < LOT_SIZE:
                    continue
                amount = round(qty * exec_price, 2)
                fee = calc_trade_fee("BUY", amount)
                if cash < amount + fee:
                    qty = max(0, qty - LOT_SIZE)
                    if qty < LOT_SIZE:
                        continue
                    amount = round(qty * exec_price, 2)
                    fee = calc_trade_fee("BUY", amount)

                cash -= amount + fee
                positions[sym] = {
                    "qty": qty,
                    "avg_cost": (amount + fee) / qty,
                    "buy_date": cur_date,
                    "holding_days": 0,
                    "highest_price": exec_price,
                    "stop_loss": smart_sl,
                    "take_profit": round(exec_price * (1.0 + take_profit_pct), 2),
                    "risk_stage": "正常风控",
                    "strategy_id": strategy.meta.id,
                }
                trades.append(
                    {
                        "date": cur_date,
                        "symbol": sym,
                        "name": name_map[sym],
                        "side": "BUY",
                        "quantity": qty,
                        "price": exec_price,
                        "amount": amount,
                        "fee": fee,
                        "pnl": 0.0,
                        "pnl_pct": 0.0,
                        "reason": sig.reason,
                    }
                )

        # 3. 计算当日收盘净值与基准净值
        market_value = 0.0
        for sym, pos in positions.items():
            idx = date_idx_map[sym].get(cur_date)
            if idx is not None:
                price = float(data_map[sym].iloc[idx]["close"])
            else:
                price = pos["avg_cost"]
            market_value += pos["qty"] * price

        total_equity = round(cash + market_value, 2)

        bench_rets = []
        for sym, df in data_map.items():
            idx = date_idx_map[sym].get(cur_date)
            if idx is not None:
                c = float(df.iloc[idx]["close"])
                if sym not in benchmark_base:
                    benchmark_base[sym] = c
                bench_rets.append(c / benchmark_base[sym] - 1.0)
        bench_pct = round(float(np.mean(bench_rets)) * 100.0, 2) if bench_rets else 0.0
        strat_pct = round((total_equity / initial_cash - 1.0) * 100.0, 2)

        equity_curve.append(
            {
                "date": cur_date,
                "equity": total_equity,
                "return_pct": strat_pct,
                "benchmark_pct": bench_pct,
                "positions_count": len(positions),
            }
        )

    # 汇总绩效指标
    equities = np.array([e["equity"] for e in equity_curve], dtype=float)
    final_equity = float(equities[-1]) if len(equities) else initial_cash
    total_return_pct = (final_equity / initial_cash - 1.0) * 100.0
    n_days = max(len(equities), 1)
    annual_return_pct = ((final_equity / initial_cash) ** (250.0 / n_days) - 1.0) * 100.0

    # 最大回撤
    running_max = np.maximum.accumulate(equities)
    drawdowns = (equities - running_max) / np.where(running_max == 0, 1, running_max)
    max_drawdown_pct = abs(float(drawdowns.min())) * 100.0 if len(drawdowns) else 0.0

    # 日收益率与夏普比率（无风险利率按2%）
    daily_rets = np.diff(equities) / equities[:-1] if len(equities) > 1 else np.array([0.0])
    std_ret = float(np.std(daily_rets, ddof=1)) if len(daily_rets) > 1 else 0.0
    rf_daily = 0.02 / 250.0
    sharpe = (
        ((float(np.mean(daily_rets)) - rf_daily) / std_ret) * math.sqrt(250.0)
        if std_ret > 1e-9
        else 0.0
    )

    sell_trades = [t for t in trades if t["side"] == "SELL"]
    wins = [t for t in sell_trades if t["pnl"] > 0]
    losses = [t for t in sell_trades if t["pnl"] <= 0]
    win_rate = (len(wins) / len(sell_trades) * 100.0) if sell_trades else 0.0
    avg_win = float(np.mean([t["pnl"] for t in wins])) if wins else 0.0
    avg_loss = abs(float(np.mean([t["pnl"] for t in losses]))) if losses else 0.0
    profit_factor = (
        sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses))
        if losses and sum(t["pnl"] for t in losses) != 0
        else (9.99 if wins else 0.0)
    )
    benchmark_return_pct = equity_curve[-1]["benchmark_pct"] if equity_curve else 0.0

    # 计算最大连续亏损笔数 & 当前尾部连亏笔数（供连亏熔断引擎使用）
    max_consec_losses = 0
    cur_consec = 0
    for t in sell_trades:
        if t["pnl"] <= 0:
            cur_consec += 1
            max_consec_losses = max(max_consec_losses, cur_consec)
        else:
            cur_consec = 0
    tail_consec_losses = cur_consec

    return {
        "strategy_id": strategy.meta.id,
        "strategy_name": strategy.meta.name,
        "period": f"{sim_dates[0]} ~ {sim_dates[-1]}",
        "trading_days": len(sim_dates),
        "slippage_pct": round(slippage_pct * 100.0, 3),
        "metrics": {
            "initial_cash": round(initial_cash, 2),
            "final_equity": round(final_equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "benchmark_return_pct": round(benchmark_return_pct, 2),
            "excess_return_pct": round(total_return_pct - benchmark_return_pct, 2),
            "annual_return_pct": round(annual_return_pct, 2),
            "max_drawdown_pct": round(max_drawdown_pct, 2),
            "sharpe_ratio": round(sharpe, 2),
            "total_trades": len(trades),
            "closed_trades": len(sell_trades),
            "win_rate_pct": round(win_rate, 1),
            "avg_win": round(avg_win, 2),
            "avg_loss": round(avg_loss, 2),
            "profit_factor": round(min(profit_factor, 99.9), 2),
            "max_consec_losses": max_consec_losses,
            "tail_consec_losses": tail_consec_losses,
        },
        "equity_curve": equity_curve,
        "trades": trades[-80:],  # 返回最近80笔明细避免过大
    }


def compare_all_strategies(
    symbols: Optional[List[str]] = None,
    days: int = 180,
    initial_cash: float = 300_000.0,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.12,
    max_positions: int = 4,
    slippage_pct: float = 0.0015,
) -> Dict[str, Any]:
    """一键对比所有内置短线策略在相同区间、真实滑点与风控参数下的表现。"""
    results = []
    for strat_id in STRATEGIES:
        res = run_backtest(
            strategy_id=strat_id,
            symbols=symbols,
            days=days,
            initial_cash=initial_cash,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            max_positions=max_positions,
            slippage_pct=slippage_pct,
        )
        results.append(res)

    results.sort(key=lambda r: -r["metrics"]["total_return_pct"])
    return {
        "best_strategy_id": results[0]["strategy_id"] if results else None,
        "slippage_pct": round(slippage_pct * 100.0, 3),
        "results": results,
    }


def run_walk_forward_audit(
    symbols: Optional[List[str]] = None,
    days: int = 180,
    initial_cash: float = 300_000.0,
    stop_loss_pct: float = 0.05,
    take_profit_pct: float = 0.12,
    max_positions: int = 4,
    slippage_pct: float = 0.0015,
) -> List[Dict[str, Any]]:
    """
    V2.5 样本外 Walk-Forward 防过拟合体检：
    - 将回测区间按时间严格切分为【样本内 In-Sample (前60%)】与【样本外 Out-of-Sample (后40%)】
    - 在真实双边滑点下分别独立评估，识别“纸面富贵”的过拟合策略，输出 A/B/C 稳健性评级。
    """
    split_idx = int(days * 0.60)
    audits: List[Dict[str, Any]] = []

    for strat_id, strat in STRATEGIES.items():
        is_res = run_backtest(
            strategy_id=strat_id,
            symbols=symbols,
            days=days,
            initial_cash=initial_cash,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            max_positions=max_positions,
            slippage_pct=slippage_pct,
            start_offset=0,
            end_offset=split_idx,
        )
        oos_res = run_backtest(
            strategy_id=strat_id,
            symbols=symbols,
            days=days,
            initial_cash=initial_cash,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            max_positions=max_positions,
            slippage_pct=slippage_pct,
            start_offset=split_idx,
            end_offset=None,
        )

        is_m = is_res["metrics"]
        oos_m = oos_res["metrics"]
        oos_ret = oos_m["total_return_pct"]
        oos_excess = oos_m["excess_return_pct"]
        oos_dd = oos_m["max_drawdown_pct"]

        if oos_ret > 0 and oos_excess >= 0 and oos_dd <= 15.0:
            grade = "A 级 · 高度稳健"
        elif oos_ret >= -2.0 and (oos_excess >= -2.0 or oos_m["win_rate_pct"] >= 48.0):
            grade = "B 级 · 表现良好"
        else:
            grade = "C 级 · 风格偏弱/防过拟合"

        audits.append(
            {
                "strategy_id": strat_id,
                "strategy_name": strat.meta.name,
                "is_period": is_res["period"],
                "oos_period": oos_res["period"],
                "is_return_pct": is_m["total_return_pct"],
                "oos_return_pct": oos_ret,
                "oos_excess_pct": oos_excess,
                "oos_win_rate_pct": oos_m["win_rate_pct"],
                "oos_max_dd_pct": oos_dd,
                "oos_sharpe": oos_m["sharpe_ratio"],
                "max_consec_losses": max(is_m["max_consec_losses"], oos_m["max_consec_losses"]),
                "grade": grade,
            }
        )

    audits.sort(key=lambda x: (-x["oos_return_pct"], -x["oos_sharpe"]))
    return audits
