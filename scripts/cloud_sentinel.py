"""
A股短线量化 · 云端极速盘中高频盯盘哨兵 (Zero-Dependency Cloud Sentinel V3.0)
专供 GitHub Actions + cron-job.org（盘中每 5 分钟）触发：
- 100% Python 标准库（无需 pip install 任何第三方包，GitHub Actions 启动即跑，全程 < 10 秒！）
- 双源真实实时盘口（腾讯财经 qt.gtimg.cn 主源 -> 新浪财经 hq.sinajs.cn 备源），严禁仿真假价下单
- 专治急涨急跌：
  1) 急跌闪崩硬止损：可卖持仓跌破 ATR 止损线，或日内急跌 <= -4.5% 立即市价止损
  2) 冲高回落锁利：浮盈 >= +6% 自动上移保本线；浮盈 >= +10% 或日内冲高 >= +6.5% 后回撤 >= 2.8% 立即止盈
  3) 主线龙头放量急拉突击：36 只主线龙头盘中涨幅 +3.2%~+6.8% + 量比 >= 1.8 + 强贴分时高点 -> ATR 风险平价建仓
  4) 当日止损股自动进入当日冷却名单，绝不反复追涨杀跌
- 成交后写回 data/paper_state.json（由 Actions 自动 push 同步 Streamlit）并立即推送手机通知
"""
import argparse
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

# 仅导入纯标准库模块（零 pandas / numpy / akshare 依赖）
from app.config import (  # noqa: E402
    APP_VERSION,
    COMMISSION_RATE,
    DEFAULT_WATCHLIST,
    INITIAL_CASH,
    LOT_SIZE,
    MIN_COMMISSION,
    STAMP_TAX_RATE,
    SYMBOL_MAP,
    TRANSFER_FEE_RATE,
    get_price_limit_pct,
)
from app.notifier import NotifierManager  # noqa: E402

STATE_FILE = ROOT / "data" / "paper_state.json"


def _bj_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def _tencent_code(symbol: str) -> str:
    if symbol.startswith(("5", "6", "9")):
        return f"sh{symbol}"
    if symbol.startswith(("8", "4")):
        return f"bj{symbol}"
    return f"sz{symbol}"


def _calc_fee(side: str, amount: float) -> float:
    comm = max(MIN_COMMISSION, amount * COMMISSION_RATE)
    transfer = amount * TRANSFER_FEE_RATE
    tax = amount * STAMP_TAX_RATE if side == "SELL" else 0.0
    return round(comm + transfer + tax, 2)


def _is_limit_up(price: float, prev_close: float, symbol: str) -> bool:
    if prev_close <= 0:
        return False
    return (price - prev_close) / prev_close >= (get_price_limit_pct(symbol) - 0.004)


def _is_limit_down(price: float, prev_close: float, symbol: str) -> bool:
    if prev_close <= 0:
        return False
    return (price - prev_close) / prev_close <= -(get_price_limit_pct(symbol) - 0.004)


def _calc_risk_qty(
    total_equity: float,
    available_cash: float,
    entry_price: float,
    stop_loss: float,
    max_pos_pct: float = 0.24,
    risk_pct: float = 0.018,
) -> int:
    if entry_price <= 0 or available_cash < entry_price * LOT_SIZE:
        return 0
    per_share_risk = max(entry_price - stop_loss, entry_price * 0.025)
    risk_qty = int((total_equity * risk_pct) // per_share_risk)
    cap_qty = int(min(available_cash * 0.985, total_equity * max_pos_pct) // entry_price)
    lots = min(risk_qty, cap_qty) // LOT_SIZE
    return max(0, lots * LOT_SIZE)


def _fetch_realtime_quotes(symbols: List[str]) -> Dict[str, Any]:
    """零依赖批量拉取实时盘口（腾讯财经主源 -> 新浪财经备源）。"""
    # 1. 腾讯财经批量盘口
    try:
        codes = ",".join(_tencent_code(s) for s in symbols)
        url = f"https://qt.gtimg.cn/q={codes}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            txt = resp.read().decode("gbk", errors="ignore")
        quotes: List[Dict[str, Any]] = []
        for line in txt.strip().splitlines():
            if "~" not in line:
                continue
            parts = line.split("~")
            if len(parts) < 50:
                continue
            sym = parts[2].strip()
            if sym not in symbols:
                continue
            price = float(parts[3] or 0)
            if price <= 0:
                continue
            prev_c = float(parts[4] or 0)
            high_p = float(parts[33] or price)
            pct = float(parts[32] or 0)
            vol_r = float(parts[49] or 1.0) if parts[49] else 1.0
            meta = SYMBOL_MAP.get(sym, {"name": f"A股{sym}", "sector": "自选"})
            quotes.append(
                {
                    "symbol": sym,
                    "name": parts[1].strip() or meta["name"],
                    "sector": meta["sector"],
                    "price": round(price, 2),
                    "prev_close": round(prev_c, 2),
                    "high": round(high_p, 2),
                    "pct_change": round(pct, 2),
                    "vol_ratio": round(vol_r, 2),
                }
            )
        if quotes:
            return {"source": "tencent_realtime", "quotes": quotes}
    except Exception as exc:
        print(f"[WARN] Tencent quote failed: {exc}")

    # 2. 新浪财经备源
    try:
        codes = ",".join(_tencent_code(s) for s in symbols)
        url = f"https://hq.sinajs.cn/list={codes}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            txt = resp.read().decode("gbk", errors="ignore")
        quotes_sina: List[Dict[str, Any]] = []
        for line in txt.strip().splitlines():
            if '="' not in line:
                continue
            left, right = line.split('="', 1)
            sym = left.strip()[-6:]
            if sym not in symbols:
                continue
            fields = right.rstrip('";').split(",")
            if len(fields) < 10:
                continue
            price = float(fields[3] or 0)
            prev_c = float(fields[2] or 0)
            if price <= 0:
                continue
            high_p = float(fields[4] or price)
            pct = round((price / prev_c - 1.0) * 100.0, 2) if prev_c > 0 else 0.0
            meta = SYMBOL_MAP.get(sym, {"name": f"A股{sym}", "sector": "自选"})
            quotes_sina.append(
                {
                    "symbol": sym,
                    "name": fields[0].strip() or meta["name"],
                    "sector": meta["sector"],
                    "price": round(price, 2),
                    "prev_close": round(prev_c, 2),
                    "high": round(high_p, 2),
                    "pct_change": pct,
                    "vol_ratio": 1.0,
                }
            )
        if quotes_sina:
            return {"source": "sina_realtime", "quotes": quotes_sina}
    except Exception as exc:
        print(f"[WARN] Sina quote failed: {exc}")

    return {"source": "unavailable", "quotes": []}


def main() -> None:
    parser = argparse.ArgumentParser(description="零依赖云端盘中高频哨兵")
    parser.add_argument("--force", action="store_true", help="忽略交易时段检查强制执行一次（用于手动测试）")
    parser.add_argument("--no-buy", action="store_true", help="仅做持仓止损/止盈，不做盘中急拉买入")
    parser.add_argument("--notify", action="store_true", help="有成交时推送手机通知")
    args = parser.parse_args()

    now = _bj_now()
    hm = now.hour * 100 + now.minute
    today_str = now.strftime("%Y-%m-%d")
    now_ts = now.strftime("%Y-%m-%d %H:%M:%S")

    # 非交易时段快速退出（仅允许工作日 09:28~11:32 及 12:58~15:02）
    if not args.force:
        if now.weekday() >= 5:
            print(f"[{now_ts}] 周末休市，哨兵跳过。")
            return
        if not ((928 <= hm <= 1132) or (1258 <= hm <= 1502)):
            print(f"[{now_ts}] 当前非A股连续竞价时段，哨兵跳过。")
            return

    if not STATE_FILE.exists():
        print(f"[ERROR] 未找到 {STATE_FILE}，退出。")
        return

    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    acc = state["account"]
    cfg = state.setdefault("config", {})
    cfg["app_version"] = APP_VERSION
    cfg["commission_rate"] = COMMISSION_RATE
    cfg["min_commission"] = MIN_COMMISSION
    cfg["stamp_tax_rate"] = STAMP_TAX_RATE
    cfg["transfer_fee_rate"] = TRANSFER_FEE_RATE

    watch_syms = [w["symbol"] for w in DEFAULT_WATCHLIST]
    for p in state.get("positions", []):
        if p["symbol"] not in watch_syms:
            watch_syms.append(p["symbol"])

    snap = _fetch_realtime_quotes(watch_syms)
    if snap["source"] not in ("tencent_realtime", "sina_realtime"):
        print(f"[{now_ts}] 实时盘口不可用 ({snap['source']})，严格保护真实账本跳过。")
        return

    quote_map = {q["symbol"]: q for q in snap["quotes"]}
    state_changed = False

    # 跨交易日自动解冻 T+1
    if acc.get("last_run_date") and today_str > acc["last_run_date"]:
        for p in state["positions"]:
            if int(p.get("frozen_qty", 0)) > 0:
                p["frozen_qty"] = 0
                p["available_qty"] = int(p["total_qty"])
            p["holding_days"] = int(p.get("holding_days", 0)) + 1
        acc["last_run_date"] = today_str
        state_changed = True
        print(f"[{now_ts}] 跨交易日 ({today_str}) 自动解冻昨日 T+1 持仓。")

    # 从今日交割单构建当日已止损冷却名单（防止同一天反复打脸）
    cooldown_syms: Set[str] = {
        t["symbol"]
        for t in state.get("trades", [])
        if t.get("trade_date") == today_str and t.get("side") == "SELL"
    }

    cash = float(acc["cash"])
    actions: List[str] = []

    # ==================== 1. 持仓急跌硬止损 & 冲高回落追踪止盈 ====================
    remaining_positions: List[Dict[str, Any]] = []
    for pos in state.get("positions", []):
        sym = pos["symbol"]
        q = quote_map.get(sym)
        if not q:
            remaining_positions.append(pos)
            continue

        price = float(q["price"])
        prev_c = float(q["prev_close"]) if float(q["prev_close"]) > 0 else float(pos["last_price"])
        day_pct = float(q["pct_change"])
        day_high = max(float(q["high"]), price)
        avg_cost = float(pos["avg_cost"])

        # ±35% 异常脏价熔断保护
        if float(pos["last_price"]) > 0 and abs(price / float(pos["last_price"]) - 1.0) > 0.35:
            remaining_positions.append(pos)
            continue

        highest = max(float(pos.get("highest_price", avg_cost)), day_high, price)
        peak_gain_pct = (highest / avg_cost - 1.0) if avg_cost > 0 else 0.0
        cur_gain_pct = (price / avg_cost - 1.0) if avg_cost > 0 else 0.0
        cur_sl = float(pos.get("stop_loss") or avg_cost * 0.95)
        risk_stage = pos.get("risk_stage", "正常风控")

        # V3.5 双轨定制盘中锁利：二波奔跑轨 vs 灵敏锁利轨
        is_run_track = pos.get("strategy_id") in ("air_refuel", "dragon_momentum", "ma_pullback")
        be_trig, be_lock = (0.060, 1.005) if is_run_track else (0.032, 1.008)
        tr_trig, tr_dd = (0.100, 0.032) if is_run_track else (0.052, 0.022)

        if peak_gain_pct >= be_trig:
            be_sl = round(avg_cost * be_lock, 2)
            if be_sl > cur_sl:
                cur_sl = be_sl
                state_changed = True
            risk_stage = "🛡️已保本"

        if peak_gain_pct >= tr_trig or (day_pct >= 6.0 and cur_gain_pct >= 0.035):
            trail_sl = round(highest * (1.0 - tr_dd), 2)
            if trail_sl > cur_sl:
                cur_sl = trail_sl
                state_changed = True
            risk_stage = "🚀追踪止盈中"

        pos["highest_price"] = round(highest, 2)
        pos["stop_loss"] = round(cur_sl, 2)
        pos["risk_stage"] = risk_stage
        pos["last_price"] = round(price, 2)
        pos["day_pct"] = round(day_pct, 2)

        qty = int(pos["total_qty"])
        frozen = int(pos.get("frozen_qty", 0))
        avail = max(0, qty - frozen)
        pos["available_qty"] = avail

        sell_reason = None
        if avail > 0 and not _is_limit_down(price, prev_c, sym):
            # V4.0 独立尾盘隔夜打板仓（T+1 次日日内必清仓专属规则）：
            if pos.get("strategy_id") == "overnight_limit_gene":
                if _is_limit_up(price, prev_c, sym):
                    # 次日真的封死涨停！暂拿住吃封板溢价，不急卖
                    pos["risk_stage"] = "🔥封涨停锁仓中"
                    state_changed = True
                elif peak_gain_pct >= 0.055 and price <= round(highest * (1.0 - 0.022), 2):
                    sell_reason = f"[打板仓次日冲高锁利] 自高点¥{highest:.2f}回撤2.2%锁定大肉 ({cur_gain_pct * 100:+.2f}%)"
                elif cur_gain_pct <= -0.040 or day_pct <= -4.0 or price <= cur_sl:
                    sell_reason = f"[打板仓次日急跌止损] 实时价¥{price:.2f}触发止损 ({cur_gain_pct * 100:+.2f}%)"
                elif hm >= 1440:
                    sell_reason = f"[打板仓14:40次日必清] 未封板严格执行次日无论涨跌强制清仓 ({cur_gain_pct * 100:+.2f}%)"
            else:
                if price <= cur_sl:
                    if risk_stage == "🚀追踪止盈中":
                        sell_reason = f"[盘中冲高回落锁利] 自高点¥{highest:.2f}回撤破¥{cur_sl:.2f} ({cur_gain_pct * 100:+.2f}%)"
                    elif risk_stage == "🛡️已保本":
                        sell_reason = f"[盘中保本离场] 回落破保本线¥{cur_sl:.2f} ({cur_gain_pct * 100:+.2f}%)"
                    else:
                        sell_reason = f"[盘中急跌ATR止损] 实时价¥{price:.2f}跌破止损线¥{cur_sl:.2f} ({cur_gain_pct * 100:+.2f}%)"
                elif day_pct <= -4.5 and cur_gain_pct < 0.02:
                    sell_reason = f"[盘中闪崩急杀保护] 日内急跌{day_pct:.2f}%触发紧急止损"

        if sell_reason and avail > 0:
            amount = round(avail * price, 2)
            fee = _calc_fee("SELL", amount)
            proceeds = round(amount - fee, 2)
            realized_pnl = round(proceeds - avail * avg_cost, 2)
            cash = round(cash + proceeds, 2)
            cooldown_syms.add(sym)

            state["trades"].insert(
                0,
                {
                    "trade_date": today_str,
                    "timestamp": now_ts,
                    "symbol": sym,
                    "name": pos["name"],
                    "side": "SELL",
                    "quantity": avail,
                    "price": round(price, 2),
                    "amount": amount,
                    "fee": fee,
                    "realized_pnl": realized_pnl,
                    "strategy_id": "cloud_sentinel",
                    "reason": sell_reason,
                },
            )
            actions.append(
                f"⚡ 卖出 {pos['name']}({sym}) {avail}股 @¥{price:.2f}，盈亏 ¥{realized_pnl:+,.2f}（{sell_reason}）"
            )
            state_changed = True
            remain = qty - avail
            if remain > 0:
                pos["total_qty"] = remain
                remaining_positions.append(pos)
        else:
            remaining_positions.append(pos)

    state["positions"] = remaining_positions

    # ==================== 2. 尾盘趋势确认窗口放量急拉突击（彻底封死 09:40 早盘骗炮陷阱！） ====================
    # 上午与午后早段专职做急跌止损 + 冲高回落锁利；仅 14:00~14:52 尾盘且情绪健康、未超建议仓位上限时允许开仓
    sentiment = state.get("sentiment", {})
    phase_id = sentiment.get("phase_id", "ignition")
    sentiment_max_pos = int(sentiment.get("suggested_max_positions", cfg.get("max_positions", 4)))
    max_pos = min(int(cfg.get("max_positions", 4)), sentiment_max_pos)
    held_syms = {p["symbol"] for p in state["positions"]}
    in_tail_buy_window = (1400 <= hm <= 1452) and (phase_id in ("main_wave", "ignition"))
    if (not args.no_buy) and (in_tail_buy_window or args.force) and len(state["positions"]) < max_pos:
        surge_candidates = []
        for q in snap["quotes"]:
            sym = q["symbol"]
            if sym in held_syms or sym in cooldown_syms:
                continue
            price = float(q["price"])
            prev_c = float(q["prev_close"])
            high_p = float(q["high"])
            pct = float(q["pct_change"])
            vol_r = float(q["vol_ratio"])
            if price <= 0 or _is_limit_up(price, prev_c, sym):
                continue
            near_high = high_p > 0 and (high_p - price) / high_p <= 0.012
            if 3.2 <= pct <= 6.8 and vol_r >= 1.8 and near_high:
                surge_candidates.append((vol_r * 10 + pct * 5, q))

        surge_candidates.sort(key=lambda x: -x[0])
        slots = max_pos - len(state["positions"])
        est_mv = sum(int(p["total_qty"]) * float(p["last_price"]) for p in state["positions"])
        est_equity = cash + est_mv

        for _, q in surge_candidates[:slots]:
            sym = q["symbol"]
            price = float(q["price"])
            sl = round(price * 0.955, 2)
            qty = _calc_risk_qty(
                total_equity=est_equity,
                available_cash=cash,
                entry_price=price,
                stop_loss=sl,
                max_pos_pct=float(cfg.get("position_pct", 0.24)),
            )
            if qty < LOT_SIZE:
                continue
            amount = round(qty * price, 2)
            fee = _calc_fee("BUY", amount)
            total_cost = round(amount + fee, 2)
            if cash < total_cost:
                continue

            cash = round(cash - total_cost, 2)
            avg_cost = round(total_cost / qty, 4)
            reason = f"[云端哨兵放量急拉] 涨幅+{q['pct_change']:.2f}%，量比{q['vol_ratio']:.2f}，贴近分时高点"
            state["positions"].append(
                {
                    "symbol": sym,
                    "name": q["name"],
                    "total_qty": qty,
                    "frozen_qty": qty,
                    "available_qty": 0,
                    "avg_cost": avg_cost,
                    "last_price": round(price, 2),
                    "highest_price": round(price, 2),
                    "holding_days": 0,
                    "risk_stage": "正常风控",
                    "market_value": amount,
                    "unrealized_pnl": round(amount - total_cost, 2),
                    "pnl_pct": round(((amount - total_cost) / total_cost) * 100.0, 2),
                    "strategy_id": "cloud_sentinel_surge",
                    "strategy_name": "盘中放量急拉",
                    "stop_loss": sl,
                    "take_profit": round(price * 1.12, 2),
                    "buy_date": today_str,
                    "day_pct": float(q["pct_change"]),
                }
            )
            state["trades"].insert(
                0,
                {
                    "trade_date": today_str,
                    "timestamp": now_ts,
                    "symbol": sym,
                    "name": q["name"],
                    "side": "BUY",
                    "quantity": qty,
                    "price": round(price, 2),
                    "amount": amount,
                    "fee": fee,
                    "realized_pnl": 0.0,
                    "strategy_id": "cloud_sentinel_surge",
                    "reason": reason,
                },
            )
            actions.append(f"⚡ 买入 {q['name']}({sym}) {qty}股 @¥{price:.2f}（费¥{fee:.2f}，{reason}）")
            state_changed = True

    # ==================== 3. 刷新总资产 & 仅在有实质变化时写回 JSON（避免无意义刷屏 commit） ====================
    total_mv = 0.0
    for pos in state["positions"]:
        qty = int(pos["total_qty"])
        lp = float(pos["last_price"])
        mv = round(qty * lp, 2)
        cost_val = qty * float(pos["avg_cost"])
        pos["market_value"] = mv
        pos["unrealized_pnl"] = round(mv - cost_val, 2)
        pos["pnl_pct"] = round(((mv - cost_val) / cost_val) * 100.0, 2) if cost_val > 0 else 0.0
        total_mv += mv

    init_cash = float(acc.get("initial_cash", INITIAL_CASH))
    total_equity = round(cash + total_mv, 2)
    total_pnl = round(total_equity - init_cash, 2)
    ret_pct = round((total_pnl / init_cash) * 100.0, 2) if init_cash > 0 else 0.0

    print(
        f"[{now_ts}] 云端哨兵巡检完成 | 源={snap['source']} | 总资产=¥{total_equity:,.2f} ({ret_pct:+.2f}%) | "
        f"持仓={len(state['positions'])}只 | 成交={len(actions)}笔"
    )
    for a in actions:
        print(f"  - {a}")

    if actions or state_changed:
        acc.update(
            {
                "cash": round(cash, 2),
                "market_value": round(total_mv, 2),
                "total_equity": total_equity,
                "total_pnl": total_pnl,
                "total_return_pct": ret_pct,
                "position_ratio_pct": round((total_mv / total_equity) * 100.0, 1) if total_equity > 0 else 0.0,
                "last_run_date": today_str,
                "updated_at": now_ts,
                "data_mode": snap["source"],
            }
        )
        state["trades"] = state["trades"][:200]
        if actions:
            state["run_logs"].insert(
                0,
                {
                    "date": today_str,
                    "timestamp": now_ts,
                    "data_mode": snap["source"],
                    "scanned_stocks": len(snap["quotes"]),
                    "actions": actions,
                    "total_equity": total_equity,
                    "return_pct": ret_pct,
                },
            )
            state["run_logs"] = state["run_logs"][:60]

        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

        if actions and args.notify:
            nm = NotifierManager()
            if nm.configured_channels():
                body = (
                    f"**云端盘中哨兵即时成交 ({now_ts})**\n\n"
                    + "\n".join(f"- {a}" for a in actions)
                    + f"\n\n**最新总资产**：`¥{total_equity:,.2f}`（累计 `{ret_pct:+.2f}%`）"
                )
                res = nm.send_markdown(f"⚡ 盘中急涨急跌即时成交 ({len(actions)}笔)", body)
                print(f"[手机推送] 成功 {res['success_count']}/{res['sent_count']}")


if __name__ == "__main__":
    main()
