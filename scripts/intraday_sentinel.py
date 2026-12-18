"""
A股短线量化 · 本机 30 秒级盘中高频盯盘哨兵 (Intraday Sentinel V3.0)
特点：
1. 极轻量（内存 < 25MB，每 30 秒调一次腾讯财经批量盘口仅耗时 ~0.2s）。
2. 零延迟响应急涨急跌：
   - 急跌闪崩硬止损：可卖持仓跌破 ATR 止损线，或日内急跌 <= -4.5% 立即市价止损；
   - 冲高回落锁利：浮盈 >= +6% 自动上移保本线；浮盈 >= +10% 或日内冲高 >= +6.5% 后回撤 >= 2.8% 立即止盈；
   - 龙头急拉突击：仓位有空余时，捕捉 36 只主线龙头盘中放量急拉 (+3.2%~+6.8% & 量比>=1.8) 闪电跟进；
   - 严格防造假：仅认真实实时盘口 (tencent_realtime / sina_realtime)，严禁仿真假数据下单；
   - 当日冷静期：当日止损卖出的标的自动锁定，绝不反复追涨杀跌。
3. 有成交自动 git commit + pull --rebase + push 到 GitHub，实时同步 share.streamlit.io 并推手机。
4. 智能时段控制：仅工作日交易时段运行，15:02 收盘后自动安全退出。

用法：
    python scripts/intraday_sentinel.py --once                # 单次盘口巡检测试
    python scripts/intraday_sentinel.py --daemon --interval 30 # 盘中30秒常驻盯盘
"""
import argparse
import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.auto_paper_store import load_paper_state, save_paper_state  # noqa: E402
from app.backtest import calc_trade_fee, is_limit_down, is_limit_up  # noqa: E402
from app.config import DEFAULT_WATCHLIST, LOT_SIZE  # noqa: E402
from app.data_provider import market_data  # noqa: E402
from app.notifier import NotifierManager  # noqa: E402
from app.risk_manager import calc_risk_parity_quantity  # noqa: E402

LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)


def _bj_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def _setup_logger() -> logging.Logger:
    today = _bj_now().strftime("%Y-%m-%d")
    log_file = LOG_DIR / f"sentinel_{today}.log"
    logger = logging.getLogger("intraday_sentinel")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.addHandler(sh)
    return logger


def _run_git(args: List[str], logger: logging.Logger) -> bool:
    try:
        res = subprocess.run(
            ["git", *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=25,
        )
        if res.returncode != 0:
            logger.warning("git %s failed: %s", " ".join(args), res.stderr.strip()[:200])
            return False
        return True
    except Exception as exc:
        logger.warning("git %s error: %s", " ".join(args), exc)
        return False


def _sync_pull_before_open(logger: logging.Logger) -> None:
    logger.info("启动同步：拉取 GitHub 最新 paper_state.json ...")
    _run_git(["pull", "--ff-only", "origin", "main"], logger)


def _commit_and_push(summary_msg: str, logger: logging.Logger) -> None:
    _run_git(["add", "data/paper_state.json"], logger)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=str(ROOT))
    if diff.returncode == 0:
        return
    if _run_git(["commit", "-m", f"chore(sentinel): {summary_msg}"], logger):
        _run_git(["pull", "--rebase", "-X", "ours", "origin", "main"], logger)
        if _run_git(["push", "origin", "main"], logger):
            logger.info("已自动推送至 GitHub，share.streamlit.io 将实时同步！")


def _load_optional_env_file() -> Dict[str, str]:
    """支持从 scripts/notify_secrets.env 读取本机推送密钥（不提交到 Git）。"""
    env_file = ROOT / "scripts" / "notify_secrets.env"
    overrides: Dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            overrides[k.strip()] = v.strip().strip('"').strip("'")
    return overrides


def run_sentinel_tick(
    logger: logging.Logger,
    allow_intraday_buy: bool = True,
    cooldown_symbols: Set[str] = None,
    auto_push: bool = True,
) -> Dict[str, Any]:
    """
    执行一次 30 秒级实时盘口巡检：
    - 仅接受真实实时行情 (tencent_realtime / sina_realtime / akshare_realtime)，严禁仿真价下单。
    """
    if cooldown_symbols is None:
        cooldown_symbols = set()

    state = load_paper_state()
    acc = state["account"]
    cfg = state["config"]

    watch_syms = [w["symbol"] for w in DEFAULT_WATCHLIST]
    for p in state["positions"]:
        if p["symbol"] not in watch_syms:
            watch_syms.append(p["symbol"])

    snap = market_data.get_intraday_quotes(watch_syms)
    if snap["source"] not in ("tencent_realtime", "sina_realtime", "akshare_realtime"):
        logger.warning("当前实时盘口源异常 (%s)，严格跳过本次交易保护真实账本。", snap["source"])
        return {"traded": False, "source": snap["source"], "actions": []}

    quote_map = {q["symbol"]: q for q in snap["quotes"]}
    now_bj = _bj_now()
    today_str = now_bj.strftime("%Y-%m-%d")
    now_ts = now_bj.strftime("%Y-%m-%d %H:%M:%S")

    # 跨交易日自动解冻 T+1 并递增持有天数
    state_changed = False
    if acc.get("last_run_date") and today_str > acc["last_run_date"]:
        for p in state["positions"]:
            if int(p.get("frozen_qty", 0)) > 0:
                p["frozen_qty"] = 0
                p["available_qty"] = int(p["total_qty"])
            p["holding_days"] = int(p.get("holding_days", 0)) + 1
        acc["last_run_date"] = today_str
        state_changed = True
        logger.info("跨交易日 (%s) 已自动解冻昨日 T+1 持仓！", today_str)

    cash = float(acc["cash"])
    actions: List[str] = []

    # ==================== 1. 持仓急跌硬止损 & 冲高回落移动止盈 ====================
    remaining_positions: List[Dict[str, Any]] = []
    for pos in state["positions"]:
        sym = pos["symbol"]
        q = quote_map.get(sym)
        if not q or float(q["price"]) <= 0:
            remaining_positions.append(pos)
            continue

        price = float(q["price"])
        prev_c = float(q["prev_close"]) if float(q["prev_close"]) > 0 else float(pos["last_price"])
        day_pct = float(q["pct_change"])
        day_high = max(float(q["high"]), price)
        avg_cost = float(pos["avg_cost"])

        # 异常脏数据物理保护（单日偏离超过 ±35% 直接跳过）
        if float(pos["last_price"]) > 0 and abs(price / float(pos["last_price"]) - 1.0) > 0.35:
            remaining_positions.append(pos)
            continue

        # 实时更新最高价与动态保本/追踪止盈线
        highest = max(float(pos.get("highest_price", avg_cost)), day_high, price)
        peak_gain_pct = (highest / avg_cost - 1.0) if avg_cost > 0 else 0.0
        cur_gain_pct = (price / avg_cost - 1.0) if avg_cost > 0 else 0.0
        cur_sl = float(pos.get("stop_loss") or avg_cost * 0.95)
        risk_stage = pos.get("risk_stage", "正常风控")

        if peak_gain_pct >= 0.06:
            be_sl = round(avg_cost * 1.005, 2)
            if be_sl > cur_sl:
                cur_sl = be_sl
                state_changed = True
            risk_stage = "🛡️已保本"

        if peak_gain_pct >= 0.10 or (day_pct >= 6.5 and cur_gain_pct >= 0.04):
            trail_sl = round(highest * (1.0 - 0.028), 2)  # 盘中急涨防炸板：回撤 2.8% 即锁利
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
        if avail > 0 and not is_limit_down(price, prev_c, sym):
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
            fee = calc_trade_fee("SELL", amount)
            proceeds = round(amount - fee, 2)
            realized_pnl = round(proceeds - avail * avg_cost, 2)
            cash = round(cash + proceeds, 2)
            cooldown_symbols.add(sym)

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
                    "strategy_id": "intraday_sentinel",
                    "reason": sell_reason,
                },
            )
            msg = f"⚡ 卖出 {pos['name']}({sym}) {avail}股 @¥{price:.2f}，盈亏 ¥{realized_pnl:+,.2f}（{sell_reason}）"
            actions.append(msg)
            logger.info(msg)
            state_changed = True
            remain = qty - avail
            if remain > 0:
                pos["total_qty"] = remain
                remaining_positions.append(pos)
        else:
            remaining_positions.append(pos)

    state["positions"] = remaining_positions

    # ==================== 2. 盘中主线龙头突发放量急拉突击 ====================
    max_pos = int(cfg.get("max_positions", 4))
    held_syms = {p["symbol"] for p in state["positions"]}
    if allow_intraday_buy and len(state["positions"]) < max_pos:
        # 仅在连续竞价核心活跃时段（09:40~11:25, 13:05~14:52）执行盘中突击买入
        hm = now_bj.hour * 100 + now_bj.minute
        in_buy_window = (940 <= hm <= 1125) or (1305 <= hm <= 1452)
        if in_buy_window:
            surge_candidates = []
            for q in snap["quotes"]:
                sym = q["symbol"]
                if sym in held_syms or sym in cooldown_symbols:
                    continue
                price = float(q["price"])
                prev_c = float(q["prev_close"])
                high_p = float(q["high"])
                pct = float(q["pct_change"])
                vol_r = float(q["vol_ratio"])
                if price <= 0 or is_limit_up(price, prev_c, sym):
                    continue
                # 盘中放量急拉条件：涨幅 3.2%~6.8% + 量比 >= 1.8 + 强贴日内高点（回撤 < 1.2%）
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
                sl = round(price * 0.955, 2)  # 盘中突击紧凑止损 -4.5%
                qty = calc_risk_parity_quantity(
                    total_equity=est_equity,
                    available_cash=cash,
                    entry_price=price,
                    stop_loss=sl,
                    max_position_pct=float(cfg.get("position_pct", 0.24)),
                )
                if qty < LOT_SIZE:
                    continue
                amount = round(qty * price, 2)
                fee = calc_trade_fee("BUY", amount)
                total_cost = round(amount + fee, 2)
                if cash < total_cost:
                    continue

                cash = round(cash - total_cost, 2)
                avg_cost = round(total_cost / qty, 4)
                reason = f"[盘中放量急拉突击] 涨幅+{q['pct_change']:.2f}%，量比{q['vol_ratio']:.2f}，贴近分时高点"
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
                        "strategy_id": "intraday_surge",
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
                        "strategy_id": "intraday_surge",
                        "reason": reason,
                    },
                )
                msg = f"⚡ 买入 {q['name']}({sym}) {qty}股 @¥{price:.2f}（费¥{fee:.2f}，{reason}）"
                actions.append(msg)
                logger.info(msg)
                state_changed = True

    # ==================== 3. 刷新总资产、写回 JSON、推送 GitHub & 手机 ====================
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

    init_cash = float(acc["initial_cash"])
    total_equity = round(cash + total_mv, 2)
    total_pnl = round(total_equity - init_cash, 2)
    ret_pct = round((total_pnl / init_cash) * 100.0, 2) if init_cash > 0 else 0.0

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

        save_paper_state(state)

        if actions:
            if auto_push:
                _commit_and_push(f"{today_str} 盘中即时成交 {len(actions)}笔", logger)
            nm = NotifierManager(overrides=_load_optional_env_file())
            if nm.configured_channels():
                body = (
                    f"**盘中哨兵即时成交 ({now_ts})**\n\n"
                    + "\n".join(f"- {a}" for a in actions)
                    + f"\n\n**最新总资产**：`¥{total_equity:,.2f}`（累计 `{ret_pct:+.2f}%`）"
                )
                nm.send_markdown(f"⚡ 盘中急涨急跌即时成交 ({len(actions)}笔)", body)

    return {
        "traded": bool(actions),
        "source": snap["source"],
        "total_equity": total_equity,
        "return_pct": ret_pct,
        "positions_count": len(state["positions"]),
        "actions": actions,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="A股30秒级盘中高频盯盘哨兵")
    parser.add_argument("--once", action="store_true", help="仅执行一次实时盘口巡检并退出")
    parser.add_argument("--daemon", action="store_true", help="交易时段常驻后台每 interval 秒循环盯盘")
    parser.add_argument("--interval", type=int, default=30, help="盘中轮询间隔秒数（默认 30 秒）")
    parser.add_argument("--no-buy", action="store_true", help="仅执行持仓止损/止盈保护，不做盘中急拉买入")
    parser.add_argument("--no-push", action="store_true", help="成交后不自动 git push")
    args = parser.parse_args()

    logger = _setup_logger()

    if args.once or not args.daemon:
        res = run_sentinel_tick(
            logger=logger,
            allow_intraday_buy=not args.no_buy,
            auto_push=not args.no_push,
        )
        logger.info(
            "单次巡检完成 | 数据源=%s | 总资产=¥%s (%+.2f%%) | 持仓=%d只 | 成交=%d笔",
            res["source"],
            f"{res.get('total_equity', 0):,.2f}",
            res.get("return_pct", 0.0),
            res.get("positions_count", 0),
            len(res["actions"]),
        )
        return

    # 常驻模式：周末或收盘后直接安静退出，零后台占用
    now = _bj_now()
    if now.weekday() >= 5:
        logger.info("今日为周末休市日，哨兵自动退出。")
        return
    if now.hour > 15 or (now.hour == 15 and now.minute >= 3):
        logger.info("当前已收盘 (%s)，哨兵自动退出。", now.strftime("%H:%M"))
        return

    _sync_pull_before_open(logger)
    logger.info("🚀 30秒盘中高频盯盘哨兵已启动（间隔 %ds，15:02 自动退出）...", args.interval)
    cooldown: Set[str] = set()
    tick_count = 0

    while True:
        now = _bj_now()
        hm = now.hour * 100 + now.minute

        # 15:02 收盘后自动退出
        if hm >= 1502:
            logger.info("A股已收盘 (%s)，今日盘中哨兵圆满完成任务并退出。", now.strftime("%H:%M"))
            break

        # 盘前等待（09:00 ~ 09:25）或午休静默（11:32 ~ 12:58）
        if hm < 925 or (1132 < hm < 1258):
            if tick_count % 10 == 0:
                logger.info("当前非连续竞价时段 (%s)，静默待机中...", now.strftime("%H:%M"))
            tick_count += 1
            time.sleep(30)
            continue

        try:
            res = run_sentinel_tick(
                logger=logger,
                allow_intraday_buy=not args.no_buy,
                cooldown_symbols=cooldown,
                auto_push=not args.no_push,
            )
            tick_count += 1
            if tick_count % 10 == 1 or res["traded"]:
                logger.info(
                    "盘中巡检 #%d | 源=%s | 总资产=¥%s (%+.2f%%) | 持仓=%d只",
                    tick_count,
                    res["source"],
                    f"{res.get('total_equity', 0):,.2f}",
                    res.get("return_pct", 0.0),
                    res.get("positions_count", 0),
                )
        except Exception as exc:
            logger.error("盘中巡检异常（不影响下次循环）: %s", exc)

        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    main()
