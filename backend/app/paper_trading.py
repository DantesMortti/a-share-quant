from datetime import datetime
from typing import Any, Dict, List, Optional

from .backtest import calc_trade_fee, is_limit_down, is_limit_up
from .config import DEFAULT_STOP_LOSS_PCT, DEFAULT_TAKE_PROFIT_PCT, INITIAL_CASH, LOT_SIZE
from .data_provider import market_data
from .database import get_conn, init_db
from .strategies.registry import scan_signals


class PaperTradingEngine:
    """
    A股模拟盘交易引擎（SQLite持久化）：
    - 严格遵守 T+1（当日买入计入 frozen_qty，次日推进后解冻）
    - 严格遵守 100 股整数倍买入、涨跌停拦截、印花税与佣金规则
    - 支持手动模拟下单、策略一键自动调仓、推进下一交易日与账户重置
    """

    def __init__(self) -> None:
        init_db()

    def _sync_date_and_unfreeze(self, cur_market_date: str) -> None:
        with get_conn() as conn:
            acc = conn.execute("SELECT current_date FROM account WHERE id = 1").fetchone()
            stored_date = acc["current_date"] if acc else ""
            if stored_date != cur_market_date:
                # 跨交易日自动解冻所有 T+1 冻结股份
                if stored_date and cur_market_date > stored_date:
                    conn.execute("UPDATE positions SET frozen_qty = 0")
                conn.execute(
                    "UPDATE account SET current_date = ?, updated_at = ? WHERE id = 1",
                    (cur_market_date, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                )

    def get_account_summary(self) -> Dict[str, Any]:
        cur_date = market_data.get_current_market_date()
        self._sync_date_and_unfreeze(cur_date)

        with get_conn() as conn:
            acc = dict(conn.execute("SELECT * FROM account WHERE id = 1").fetchone())
            pos_rows = [dict(r) for r in conn.execute("SELECT * FROM positions ORDER BY symbol").fetchall()]
            trades = [
                dict(r)
                for r in conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100").fetchall()
            ]
            history = [
                dict(r)
                for r in conn.execute("SELECT * FROM equity_history ORDER BY date ASC").fetchall()
            ]

        enriched_positions: List[Dict[str, Any]] = []
        market_value = 0.0
        total_unrealized_pnl = 0.0

        for pos in pos_rows:
            last_price, prev_close, _ = market_data.get_latest_price(pos["symbol"])
            qty = int(pos["total_qty"])
            frozen = int(pos["frozen_qty"])
            avail = max(0, qty - frozen)
            mv = round(qty * last_price, 2)
            cost_val = qty * float(pos["avg_cost"])
            unrealized = round(mv - cost_val, 2)
            pnl_pct = round((unrealized / cost_val) * 100.0, 2) if cost_val > 0 else 0.0
            day_pct = round((last_price / prev_close - 1.0) * 100.0, 2) if prev_close > 0 else 0.0

            market_value += mv
            total_unrealized_pnl += unrealized
            enriched_positions.append(
                {
                    **pos,
                    "available_qty": avail,
                    "last_price": round(last_price, 2),
                    "day_pct": day_pct,
                    "market_value": mv,
                    "unrealized_pnl": unrealized,
                    "pnl_pct": pnl_pct,
                }
            )

        cash = round(float(acc["cash"]), 2)
        initial_cash = round(float(acc["initial_cash"]), 2)
        total_equity = round(cash + market_value, 2)
        total_pnl = round(total_equity - initial_cash, 2)
        total_return_pct = round((total_pnl / initial_cash) * 100.0, 2) if initial_cash > 0 else 0.0
        position_ratio_pct = round((market_value / total_equity) * 100.0, 1) if total_equity > 0 else 0.0

        # 记录当日净值快照
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO equity_history (date, total_equity, cash, market_value, return_pct)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    total_equity = excluded.total_equity,
                    cash = excluded.cash,
                    market_value = excluded.market_value,
                    return_pct = excluded.return_pct
                """,
                (cur_date, total_equity, cash, round(market_value, 2), total_return_pct),
            )
            history = [
                dict(r)
                for r in conn.execute("SELECT * FROM equity_history ORDER BY date ASC").fetchall()
            ]

        return {
            "current_date": cur_date,
            "data_mode": market_data.mode,
            "sim_step_count": market_data.sim_step_count,
            "initial_cash": initial_cash,
            "cash": cash,
            "market_value": round(market_value, 2),
            "total_equity": total_equity,
            "total_pnl": total_pnl,
            "total_return_pct": total_return_pct,
            "unrealized_pnl": round(total_unrealized_pnl, 2),
            "position_ratio_pct": position_ratio_pct,
            "positions": enriched_positions,
            "trades": trades,
            "equity_history": history,
        }

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: int,
        price: Optional[float] = None,
        strategy_id: str = "manual",
        reason: str = "手动下单",
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
    ) -> Dict[str, Any]:
        side = side.upper()
        if side not in ("BUY", "SELL"):
            raise ValueError("交易方向必须为 BUY 或 SELL")

        meta = market_data.get_stock_meta(symbol)
        last_price, prev_close, cur_date = market_data.get_latest_price(symbol)
        self._sync_date_and_unfreeze(cur_date)

        exec_price = round(float(price) if price is not None else last_price, 2)
        if exec_price <= 0:
            raise ValueError("成交价格必须大于0")

        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with get_conn() as conn:
            acc = dict(conn.execute("SELECT * FROM account WHERE id = 1").fetchone())
            pos_row = conn.execute("SELECT * FROM positions WHERE symbol = ?", (symbol,)).fetchone()
            pos = dict(pos_row) if pos_row else None

            if side == "BUY":
                if quantity % LOT_SIZE != 0:
                    raise ValueError(f"A股买入数量必须为 {LOT_SIZE} 股（1手）的整数倍")
                if is_limit_up(exec_price, prev_close, symbol):
                    raise ValueError(f"{meta['name']}({symbol}) 当前已涨停封板，无法买入")

                amount = round(quantity * exec_price, 2)
                fee = calc_trade_fee("BUY", amount)
                total_cost = round(amount + fee, 2)
                if acc["cash"] < total_cost:
                    raise ValueError(
                        f"可用资金不足：需要 ¥{total_cost:,.2f}，当前可用 ¥{acc['cash']:,.2f}"
                    )

                new_cash = round(acc["cash"] - total_cost, 2)
                conn.execute(
                    "UPDATE account SET cash = ?, updated_at = ? WHERE id = 1",
                    (new_cash, now_ts),
                )

                sl = stop_loss if stop_loss else round(exec_price * (1.0 - DEFAULT_STOP_LOSS_PCT), 2)
                tp = take_profit if take_profit else round(exec_price * (1.0 + DEFAULT_TAKE_PROFIT_PCT), 2)

                if pos:
                    old_qty = int(pos["total_qty"])
                    new_qty = old_qty + quantity
                    new_frozen = int(pos["frozen_qty"]) + quantity
                    new_avg = round((old_qty * float(pos["avg_cost"]) + total_cost) / new_qty, 4)
                    conn.execute(
                        """
                        UPDATE positions
                        SET total_qty = ?, frozen_qty = ?, avg_cost = ?, strategy_id = ?,
                            stop_loss = ?, take_profit = ?, last_buy_date = ?
                        WHERE symbol = ?
                        """,
                        (new_qty, new_frozen, new_avg, strategy_id, sl, tp, cur_date, symbol),
                    )
                else:
                    avg_cost = round(total_cost / quantity, 4)
                    conn.execute(
                        """
                        INSERT INTO positions
                        (symbol, name, total_qty, frozen_qty, avg_cost, strategy_id, stop_loss, take_profit, last_buy_date)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (symbol, meta["name"], quantity, quantity, avg_cost, strategy_id, sl, tp, cur_date),
                    )

                conn.execute(
                    """
                    INSERT INTO trades
                    (trade_date, timestamp, symbol, name, side, quantity, price, amount, fee, realized_pnl, strategy_id, reason)
                    VALUES (?, ?, ?, ?, 'BUY', ?, ?, ?, ?, 0.0, ?, ?)
                    """,
                    (cur_date, now_ts, symbol, meta["name"], quantity, exec_price, amount, fee, strategy_id, reason),
                )
                return {
                    "status": "filled",
                    "symbol": symbol,
                    "name": meta["name"],
                    "side": "BUY",
                    "quantity": quantity,
                    "price": exec_price,
                    "amount": amount,
                    "fee": fee,
                    "realized_pnl": 0.0,
                    "message": f"买入成功：{meta['name']} {quantity}股 @ ¥{exec_price:.2f}（T+1冻结，次日可卖）",
                }

            else:  # SELL
                if not pos or int(pos["total_qty"]) <= 0:
                    raise ValueError(f"当前未持有 {meta['name']}({symbol})")
                available = int(pos["total_qty"]) - int(pos["frozen_qty"])
                if available <= 0:
                    raise ValueError(
                        f"A股 T+1 限制：{meta['name']}({symbol}) 当日买入股份已冻结，请推进至下一交易日再卖出"
                    )
                if quantity > available:
                    raise ValueError(f"可卖数量不足：当前可卖 {available} 股（含今日冻结 {pos['frozen_qty']} 股）")
                if is_limit_down(exec_price, prev_close, symbol):
                    raise ValueError(f"{meta['name']}({symbol}) 当前跌停封板，无法卖出")

                amount = round(quantity * exec_price, 2)
                fee = calc_trade_fee("SELL", amount)
                proceeds = round(amount - fee, 2)
                realized_pnl = round(proceeds - quantity * float(pos["avg_cost"]), 2)

                new_cash = round(acc["cash"] + proceeds, 2)
                conn.execute(
                    "UPDATE account SET cash = ?, updated_at = ? WHERE id = 1",
                    (new_cash, now_ts),
                )

                remain = int(pos["total_qty"]) - quantity
                if remain == 0:
                    conn.execute("DELETE FROM positions WHERE symbol = ?", (symbol,))
                else:
                    conn.execute(
                        "UPDATE positions SET total_qty = ? WHERE symbol = ?",
                        (remain, symbol),
                    )

                conn.execute(
                    """
                    INSERT INTO trades
                    (trade_date, timestamp, symbol, name, side, quantity, price, amount, fee, realized_pnl, strategy_id, reason)
                    VALUES (?, ?, ?, ?, 'SELL', ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cur_date,
                        now_ts,
                        symbol,
                        meta["name"],
                        quantity,
                        exec_price,
                        amount,
                        fee,
                        realized_pnl,
                        strategy_id,
                        reason,
                    ),
                )
                return {
                    "status": "filled",
                    "symbol": symbol,
                    "name": meta["name"],
                    "side": "SELL",
                    "quantity": quantity,
                    "price": exec_price,
                    "amount": amount,
                    "fee": fee,
                    "realized_pnl": realized_pnl,
                    "message": f"卖出成功：{meta['name']} {quantity}股 @ ¥{exec_price:.2f}，实现盈亏 ¥{realized_pnl:+,.2f}",
                }

    def run_strategy_auto_trade(
        self,
        strategy_id: str,
        max_positions: int = 4,
        position_pct: float = 0.22,
    ) -> Dict[str, Any]:
        """按选定短线策略自动扫描信号并执行调仓（先止损/止盈/卖出，再按评分买入）。"""
        summary = self.get_account_summary()
        signals = scan_signals(strategy_id=strategy_id)
        signal_map = {s.symbol: s for s in signals}

        executed: List[Dict[str, Any]] = []
        skipped: List[str] = []

        # 1. 处理现有持仓卖出
        for pos in summary["positions"]:
            sym = pos["symbol"]
            avail = int(pos["available_qty"])
            if avail <= 0:
                continue
            price = float(pos["last_price"])
            sig = signal_map.get(sym)

            sell_reason = None
            if pos["stop_loss"] and price <= float(pos["stop_loss"]):
                sell_reason = f"[自动风控] 触发止损线 ¥{pos['stop_loss']:.2f}"
            elif pos["take_profit"] and price >= float(pos["take_profit"]):
                sell_reason = f"[自动风控] 触发止盈线 ¥{pos['take_profit']:.2f}"
            elif sig and sig.action == "SELL":
                sell_reason = f"[策略卖出] {sig.reason}"

            if sell_reason:
                try:
                    res = self.place_order(
                        symbol=sym,
                        side="SELL",
                        quantity=avail,
                        strategy_id=strategy_id,
                        reason=sell_reason,
                    )
                    executed.append(res)
                except ValueError as e:
                    skipped.append(str(e))

        # 2. 重新读取账户，按评分买入 BUY 信号
        summary = self.get_account_summary()
        held_symbols = {p["symbol"] for p in summary["positions"]}
        buy_signals = [s for s in signals if s.action == "BUY" and s.symbol not in held_symbols]
        slots = max(0, max_positions - len(held_symbols))

        target_budget = summary["total_equity"] * position_pct
        for sig in buy_signals[:slots]:
            summary = self.get_account_summary()
            budget = min(summary["cash"] * 0.98, target_budget)
            lots = int(budget // (sig.price * LOT_SIZE))
            qty = lots * LOT_SIZE
            if qty < LOT_SIZE:
                skipped.append(f"{sig.name}({sig.symbol}) 可用资金不足买入1手")
                continue
            try:
                res = self.place_order(
                    symbol=sig.symbol,
                    side="BUY",
                    quantity=qty,
                    strategy_id=strategy_id,
                    reason=f"[策略买入] {sig.reason}",
                    stop_loss=sig.stop_loss,
                    take_profit=sig.take_profit,
                )
                executed.append(res)
            except ValueError as e:
                skipped.append(str(e))

        return {
            "strategy_id": strategy_id,
            "executed_count": len(executed),
            "executed": executed,
            "skipped": skipped,
            "account": self.get_account_summary(),
        }

    def advance_day(self) -> Dict[str, Any]:
        """推进模拟盘至下一交易日：更新全市场仿真K线并解冻 T+1 持仓。"""
        new_date = market_data.advance_next_trading_day()
        self._sync_date_and_unfreeze(new_date)
        return self.get_account_summary()

    def reset_account(self, initial_cash: float = INITIAL_CASH) -> Dict[str, Any]:
        market_data.reset_simulation_steps()
        cur_date = market_data.get_current_market_date()
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with get_conn() as conn:
            conn.execute("DELETE FROM positions")
            conn.execute("DELETE FROM trades")
            conn.execute("DELETE FROM equity_history")
            conn.execute(
                "UPDATE account SET initial_cash = ?, cash = ?, current_date = ?, updated_at = ? WHERE id = 1",
                (initial_cash, initial_cash, cur_date, now_ts),
            )
        return self.get_account_summary()


paper_engine = PaperTradingEngine()
