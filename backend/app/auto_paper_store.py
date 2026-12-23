import json
import logging
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .backtest import calc_trade_fee, is_limit_down, is_limit_up
from .config import (
    APP_VERSION,
    COMMISSION_RATE,
    DEFAULT_STOP_LOSS_PCT,
    DEFAULT_TAKE_PROFIT_PCT,
    DEFAULT_WATCHLIST,
    GITHUB_BRANCH,
    GITHUB_REPO,
    INITIAL_CASH,
    LOT_SIZE,
    MIN_COMMISSION,
    STAMP_TAX_RATE,
    TRANSFER_FEE_RATE,
)
from .data_provider import market_data
from .daily_review import generate_daily_ai_review
from .meta_strategy import compute_adaptive_strategy_weights
from .risk_manager import (
    calc_atr_stop_loss,
    calc_risk_parity_quantity,
    evaluate_master_exit,
)
from .strategies.registry import (
    compute_market_sentiment,
    scan_resonance_opportunities,
    scan_signals,
)

logger = logging.getLogger(__name__)

# 持久化文件放在仓库根目录 data/paper_state.json，供 GitHub Actions 自动提交 & Streamlit Cloud 读取
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
STATE_FILE = REPO_ROOT / "data" / "paper_state.json"


def _standard_config(initial_cash: float = INITIAL_CASH) -> Dict[str, Any]:
    return {
        "app_version": APP_VERSION,
        "initial_cash": float(initial_cash),
        "commission_rate": COMMISSION_RATE,
        "min_commission": MIN_COMMISSION,
        "stamp_tax_rate": STAMP_TAX_RATE,
        "transfer_fee_rate": TRANSFER_FEE_RATE,
        "max_positions": 4,
        "position_pct": 0.24,
        "stop_loss_pct": DEFAULT_STOP_LOSS_PCT,
        "take_profit_pct": DEFAULT_TAKE_PROFIT_PCT,
        "strategy_mode": "multi_ensemble",
    }


def _default_state(initial_cash: float = INITIAL_CASH) -> Dict[str, Any]:
    return {
        "config": _standard_config(initial_cash),
        "account": {
            "initial_cash": float(initial_cash),
            "cash": float(initial_cash),
            "market_value": 0.0,
            "total_equity": float(initial_cash),
            "total_pnl": 0.0,
            "total_return_pct": 0.0,
            "position_ratio_pct": 0.0,
            "last_run_date": "",
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_mode": market_data.mode,
            "scanned_count": 0,
        },
        "positions": [],
        "trades": [],
        "equity_history": [],
        "run_logs": [],
        "latest_signals": [],
        "daily_reviews": [],
        "strategy_weights": {},
    }


def load_paper_state(state_file: Path = STATE_FILE) -> Dict[str, Any]:
    if state_file.exists():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            # 自动与最新 config.py 标准配置对齐，杜绝旧版本费率/版本号残留
            init_cash = float(state.get("account", {}).get("initial_cash", INITIAL_CASH))
            state["config"] = _standard_config(init_cash)
            state.setdefault("daily_reviews", [])
            state.setdefault("strategy_weights", {})
            return state
        except Exception as exc:
            logger.warning("Failed to parse %s: %s. Re-initializing.", state_file, exc)
    state = _default_state(INITIAL_CASH)
    save_paper_state(state, state_file)
    return state


def sync_state_from_github(
    state_file: Path = STATE_FILE,
    repo: str = GITHUB_REPO,
    branch: str = GITHUB_BRANCH,
    force: bool = False,
) -> Tuple[bool, str]:
    """
    保障 Streamlit 与 GitHub 仓库的 data/paper_state.json 严格同步：
    拉取 GitHub main 分支最新状态，对比 updated_at 时间戳；
    若 GitHub 上有更新的 GitHub Actions 权威结算数据（或 force=True），则自动覆盖本地副本。
    """
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/data/paper_state.json"
    req = urllib.request.Request(
        url,
        headers={"Cache-Control": "no-cache", "User-Agent": f"a-share-quant-{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            remote_state = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return False, f"GitHub 同步暂不可用（使用本地缓存）：{exc}"

    local_state = load_paper_state(state_file)
    remote_ts = str(remote_state.get("account", {}).get("updated_at", ""))
    local_ts = str(local_state.get("account", {}).get("updated_at", ""))

    if force or (remote_ts and remote_ts > local_ts):
        init_cash = float(remote_state.get("account", {}).get("initial_cash", INITIAL_CASH))
        remote_state["config"] = _standard_config(init_cash)
        save_paper_state(remote_state, state_file)
        return True, f"已同步 GitHub 最新数据 ({remote_ts})"

    return False, f"当前已是最新（本地 {local_ts or '--'} / GitHub {remote_ts or '--'}）"


def save_paper_state(state: Dict[str, Any], state_file: Path = STATE_FILE) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def discover_full_market_candidates(limit: int = 24) -> List[Dict[str, str]]:
    """
    全盘活跃短线选股池发现：
    1. 优先尝试通过 AKShare 拉取沪深A股当日实时行情，过滤 ST / 退市 / 北交所 / 低流动性标的，
       选取成交额活跃（>= 3亿元）且波动健康（涨幅 -7% ~ +8.5%）的头部活跃股。
    2. 合并默认核心观察池，确保主流龙头始终被覆盖；网络受限时自动回退为默认观察池。
    """
    base_list = list(DEFAULT_WATCHLIST)
    seen = {item["symbol"] for item in base_list}

    if not market_data.prefer_live:
        return base_list

    try:
        import akshare as ak

        spot = ak.stock_zh_a_spot_em()
        if spot is None or spot.empty:
            return base_list

        # 过滤非ST、非退市、沪深主板/创业板/科创板、成交额 >= 3亿、未涨跌停封板
        df = spot.copy()
        df["代码"] = df["代码"].astype(str)
        df["名称"] = df["名称"].astype(str)
        df = df[
            df["代码"].str.startswith(("00", "30", "60", "68"))
            & (~df["名称"].str.contains("ST|退", na=False))
        ]
        df["成交额"] = df["成交额"].astype(float)
        df["涨跌幅"] = df["涨跌幅"].astype(float)
        df = df[(df["成交额"] >= 3e8) & (df["涨跌幅"] > -7.5) & (df["涨跌幅"] < 8.8)]
        df = df.sort_values(by="成交额", ascending=False).head(limit)

        for _, row in df.iterrows():
            sym = str(row["代码"])
            if sym in seen:
                continue
            seen.add(sym)
            board = "创业板" if sym.startswith(("300", "301")) else ("科创板" if sym.startswith("688") else "主板")
            base_list.append(
                {
                    "symbol": sym,
                    "name": str(row["名称"]),
                    "sector": "全盘活跃",
                    "board": board,
                }
            )
    except Exception as exc:
        logger.warning("Full market discovery via AKShare failed: %s. Using default watchlist.", exc)

    return base_list


def run_daily_auto_session(
    state_file: Path = STATE_FILE,
    strategy_id: Optional[str] = None,
    use_full_market: bool = True,
    advance_if_same_day: bool = False,
    strict_live: bool = False,
    settle_only: bool = False,
) -> Dict[str, Any]:
    """
    执行一次完整的每日全盘自动模拟盘调仓：
    - strict_live=True 时启用【真实行情硬熔断锁】：若无法获取真实A股行情，直接中止交易，绝不用仿真假数据下单！
    - settle_only=True 时启用【15:00闭市仅结算锁】：只刷新收盘净值、策略权重与AI复盘战报，严禁闭市后下单！
    """
    state = load_paper_state(state_file)
    cfg = state["config"]
    acc = state["account"]

    # 真实行情硬熔断校验：正式自动模拟盘严禁使用系统生成的假行情下单
    if strict_live:
        _, probe_src = market_data.get_daily_bars(DEFAULT_WATCHLIST[0]["symbol"], days=35)
        if not probe_src.startswith(("tencent", "akshare")):
            raise RuntimeError(
                f"[真实行情保护熔断] 当前行情源为 {probe_src}（非真实A股行情），已中止本次自动交易，保护真实账本不被仿真数据污染。"
            )

    cur_date = market_data.get_current_market_date()
    if advance_if_same_day and acc.get("last_run_date") == cur_date:
        cur_date = market_data.advance_next_trading_day()

    # 跨交易日解冻 T+1 并递增持有交易日数
    is_new_day = bool(acc.get("last_run_date") and cur_date > acc["last_run_date"])
    if is_new_day:
        for pos in state["positions"]:
            pos["frozen_qty"] = 0
            pos["holding_days"] = int(pos.get("holding_days", 0)) + 1

    # 发现全盘候选标的
    candidates = discover_full_market_candidates(limit=20) if use_full_market else list(DEFAULT_WATCHLIST)
    cand_symbols = [c["symbol"] for c in candidates]
    # 确保当前已有持仓也在扫描范围内
    for pos in state["positions"]:
        if pos["symbol"] not in cand_symbols:
            cand_symbols.append(pos["symbol"])

    # 计算智能市场情绪温度计 + 策略自适应权重与连亏熔断
    sentiment = compute_market_sentiment(cand_symbols)
    strategy_weights = compute_adaptive_strategy_weights(paper_trades=state.get("trades", []))
    resonance_ops = scan_resonance_opportunities(cand_symbols) if strategy_id is None else []
    resonance_map = {r["symbol"]: r for r in resonance_ops}

    # 扫描信号（自动过滤已触发连亏熔断休眠的策略新开仓信号）
    all_signals = scan_signals(strategy_id=strategy_id, symbols=cand_symbols)

    # 每只股票取最高加权分 BUY 信号；SELL 信号按 (symbol, strategy_id) 精确隔离，严禁跨策略错杀！
    best_buy_map: Dict[str, Any] = {}
    best_buy_weighted_score: Dict[str, float] = {}
    sell_by_strat: Dict[tuple, Any] = {}
    for sig in all_signals:
        w_info = strategy_weights.get(sig.strategy_id, {"weight": 1.0, "is_fused": False})
        if sig.action == "BUY":
            if strategy_id is None and w_info.get("is_fused"):
                continue  # 触发连亏熔断休眠的策略自动暂停新开仓
            w_score = sig.score * float(w_info.get("weight", 1.0))
            if sig.symbol not in best_buy_map or w_score > best_buy_weighted_score.get(sig.symbol, -1.0):
                best_buy_map[sig.symbol] = sig
                best_buy_weighted_score[sig.symbol] = w_score
        elif sig.action == "SELL":
            sell_by_strat[(sig.symbol, sig.strategy_id)] = sig

    # 当日卖出冷却名单：当天已卖出的标的当天严禁再次买回，防止左右手互搏白交手续费
    sold_today: set = {
        t["symbol"]
        for t in state.get("trades", [])
        if t.get("trade_date") == cur_date and t.get("side") == "SELL"
    }

    cash = float(acc["cash"])
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    actions_log: List[str] = []

    # 1. 处理现有持仓卖出（严格遵循“谁买谁负责卖”原则 + 大师级四维动态出场；闭市仅结算模式跳过下单）
    remaining_positions: List[Dict[str, Any]] = []
    for pos in state["positions"]:
        sym = pos["symbol"]
        pos_strat = pos.get("strategy_id", "")
        df_pos, _ = market_data.get_daily_bars(sym, days=30)
        last_row = df_pos.iloc[-1]
        prev_row = df_pos.iloc[-2] if len(df_pos) >= 2 else last_row
        last_price = float(last_row["close"])
        prev_close = float(prev_row["close"])
        ma5 = float(last_row.get("ma5", last_price))

        qty = int(pos["total_qty"])
        frozen = int(pos.get("frozen_qty", 0))
        avail = max(0, qty - frozen)

        sell_reason = None
        if (not settle_only) and avail > 0 and not is_limit_down(last_price, prev_close, sym):
            sell_reason, risk_updates = evaluate_master_exit(pos, close=last_price, ma5=ma5)
            pos.update(risk_updates)
            if not sell_reason:
                # 仅认原买入策略自身的 SELL 信号（盘中急拉突击单仅认趋势突破/龙头二波的离场信号，绝不被逆势RSI策略错杀）
                if pos_strat in ("intraday_surge", "cloud_sentinel_surge"):
                    owner_sig = sell_by_strat.get((sym, "dragon_momentum")) or sell_by_strat.get((sym, "volume_breakout"))
                else:
                    owner_sig = sell_by_strat.get((sym, pos_strat))
                if owner_sig:
                    sell_reason = f"[{owner_sig.strategy_name}] {owner_sig.reason}"
        else:
            # 闭市仅结算或今日 T+1 冻结时，仍按收盘价更新最高价与风控阶段状态
            _, risk_updates = evaluate_master_exit(pos, close=last_price, ma5=ma5)
            pos.update(risk_updates)

        if sell_reason and avail > 0:
            sold_today.add(sym)
            amount = round(avail * last_price, 2)
            fee = calc_trade_fee("SELL", amount)
            proceeds = round(amount - fee, 2)
            realized_pnl = round(proceeds - avail * float(pos["avg_cost"]), 2)
            cash = round(cash + proceeds, 2)

            state["trades"].insert(
                0,
                {
                    "trade_date": cur_date,
                    "timestamp": now_ts,
                    "symbol": sym,
                    "name": pos["name"],
                    "side": "SELL",
                    "quantity": avail,
                    "price": round(last_price, 2),
                    "amount": amount,
                    "fee": fee,
                    "realized_pnl": realized_pnl,
                    "strategy_id": strategy_id or "multi_ensemble",
                    "reason": sell_reason,
                },
            )
            actions_log.append(
                f"卖出 {pos['name']}({sym}) {avail}股 @¥{last_price:.2f}，盈亏 ¥{realized_pnl:+,.2f}（费¥{fee:.2f}）"
            )
            remain_qty = qty - avail
            if remain_qty > 0:
                pos["total_qty"] = remain_qty
                remaining_positions.append(pos)
        else:
            remaining_positions.append(pos)

    state["positions"] = remaining_positions

    # 2. 按智能情绪仓位上限 + 多策略共振评分买入新标的（闭市仅结算模式跳过买入）
    held_symbols = {p["symbol"] for p in state["positions"]}
    base_max_pos = int(cfg.get("max_positions", 4))
    smart_max_pos = min(base_max_pos, int(sentiment.get("suggested_max_positions", base_max_pos)))
    position_pct = float(cfg.get("position_pct", 0.24))
    slots = 0 if settle_only else max(0, smart_max_pos - len(state["positions"]))

    # 估算当前总权益用于仓位分配
    est_mv = sum(
        int(p["total_qty"]) * market_data.get_latest_price(p["symbol"])[0]
        for p in state["positions"]
    )
    est_equity = cash + est_mv
    target_budget = est_equity * position_pct

    def _rank_key(sig_obj: Any) -> tuple:
        res_info = resonance_map.get(sig_obj.symbol)
        res_cnt = res_info["resonance_count"] if res_info else 1
        comp_score = res_info["composite_score"] if res_info else sig_obj.score
        return (-res_cnt, -comp_score)

    buy_candidates = sorted(
        [s for sym, s in best_buy_map.items() if sym not in held_symbols and sym not in sold_today],
        key=_rank_key,
    )

    for sig in buy_candidates[:slots]:
        df_b, _ = market_data.get_daily_bars(sig.symbol, days=30)
        last_b = df_b.iloc[-1]
        prev_b = df_b.iloc[-2] if len(df_b) >= 2 else last_b
        last_price = float(last_b["close"])
        prev_close = float(prev_b["close"])
        atr14 = float(last_b.get("atr14", last_price * 0.025))
        if is_limit_up(last_price, prev_close, sig.symbol):
            continue

        smart_sl = calc_atr_stop_loss(last_price, atr14, fallback_pct=float(cfg["stop_loss_pct"]))
        qty = calc_risk_parity_quantity(
            total_equity=est_equity,
            available_cash=cash,
            entry_price=last_price,
            stop_loss=smart_sl,
            max_position_pct=position_pct,
        )
        if qty < LOT_SIZE:
            continue

        amount = round(qty * last_price, 2)
        fee = calc_trade_fee("BUY", amount)
        total_cost = round(amount + fee, 2)
        if cash < total_cost:
            qty = max(0, qty - LOT_SIZE)
            if qty < LOT_SIZE:
                continue
            amount = round(qty * last_price, 2)
            fee = calc_trade_fee("BUY", amount)
            total_cost = round(amount + fee, 2)

        cash = round(cash - total_cost, 2)
        avg_cost = round(total_cost / qty, 4)
        tp = sig.take_profit or round(last_price * (1.0 + float(cfg["take_profit_pct"])), 2)

        state["positions"].append(
            {
                "symbol": sig.symbol,
                "name": sig.name,
                "total_qty": qty,
                "frozen_qty": qty,  # A股 T+1 当日买入冻结
                "available_qty": 0,
                "avg_cost": avg_cost,
                "last_price": round(last_price, 2),
                "highest_price": round(last_price, 2),
                "holding_days": 0,
                "risk_stage": "正常风控",
                "market_value": amount,
                "unrealized_pnl": round(amount - total_cost, 2),
                "pnl_pct": round(((amount - total_cost) / total_cost) * 100.0, 2),
                "strategy_id": sig.strategy_id,
                "strategy_name": sig.strategy_name,
                "stop_loss": smart_sl,
                "take_profit": tp,
                "buy_date": cur_date,
            }
        )
        state["trades"].insert(
            0,
            {
                "trade_date": cur_date,
                "timestamp": now_ts,
                "symbol": sig.symbol,
                "name": sig.name,
                "side": "BUY",
                "quantity": qty,
                "price": round(last_price, 2),
                "amount": amount,
                "fee": fee,
                "realized_pnl": 0.0,
                "strategy_id": sig.strategy_id,
                "reason": f"[{sig.strategy_name}] {sig.reason}",
            },
        )
        actions_log.append(
            f"买入 {sig.name}({sig.symbol}) {qty}股 @¥{last_price:.2f}（费¥{fee:.2f}，{sig.strategy_name} 评分{sig.score}）"
        )

    # 3. 刷新全部持仓最新市值与浮盈
    total_mv = 0.0
    for pos in state["positions"]:
        last_price, prev_close, _ = market_data.get_latest_price(pos["symbol"])
        qty = int(pos["total_qty"])
        frozen = int(pos.get("frozen_qty", 0))
        mv = round(qty * last_price, 2)
        cost_val = qty * float(pos["avg_cost"])
        unrealized = round(mv - cost_val, 2)
        pos["last_price"] = round(last_price, 2)
        pos["day_pct"] = round((last_price / prev_close - 1.0) * 100.0, 2) if prev_close > 0 else 0.0
        pos["available_qty"] = max(0, qty - frozen)
        pos["market_value"] = mv
        pos["unrealized_pnl"] = unrealized
        pos["pnl_pct"] = round((unrealized / cost_val) * 100.0, 2) if cost_val > 0 else 0.0
        total_mv += mv

    initial_cash = float(acc["initial_cash"])
    total_equity = round(cash + total_mv, 2)
    total_pnl = round(total_equity - initial_cash, 2)
    total_return_pct = round((total_pnl / initial_cash) * 100.0, 2) if initial_cash > 0 else 0.0

    acc.update(
        {
            "cash": round(cash, 2),
            "market_value": round(total_mv, 2),
            "total_equity": total_equity,
            "total_pnl": total_pnl,
            "total_return_pct": total_return_pct,
            "position_ratio_pct": round((total_mv / total_equity) * 100.0, 1) if total_equity > 0 else 0.0,
            "last_run_date": cur_date,
            "updated_at": now_ts,
            "data_mode": market_data.mode,
            "scanned_count": len(cand_symbols),
        }
    )

    # 更新净值历史（同一天覆盖，不同天追加）
    eq_entry = {
        "date": cur_date,
        "total_equity": total_equity,
        "cash": round(cash, 2),
        "market_value": round(total_mv, 2),
        "return_pct": total_return_pct,
        "positions_count": len(state["positions"]),
    }
    history = state["equity_history"]
    if history and history[-1]["date"] == cur_date:
        history[-1] = eq_entry
    else:
        history.append(eq_entry)

    # 保留最近 200 条交易与 60 条运行日志
    state["trades"] = state["trades"][:200]
    default_no_action = (
        "盘后收盘结算完成（15:00已闭市，仅更新收盘净值/策略权重与AI复盘战报，不执行下单）"
        if settle_only
        else "今日全盘扫描完成，无新增调仓成交"
    )
    state["run_logs"].insert(
        0,
        {
            "date": cur_date,
            "timestamp": now_ts,
            "data_mode": market_data.mode,
            "scanned_stocks": len(cand_symbols),
            "actions": actions_log if actions_log else [default_no_action],
            "total_equity": total_equity,
            "return_pct": total_return_pct,
        },
    )
    state["run_logs"] = state["run_logs"][:60]
    state["latest_signals"] = [s.model_dump() for s in all_signals[:60]]
    state["sentiment"] = sentiment
    state["resonance_opportunities"] = resonance_ops[:15]
    state["strategy_weights"] = strategy_weights

    # 生成每日盘后 AI 复盘战报（同日覆盖，保留最近 30 天）
    today_trades = [t for t in state["trades"] if t.get("trade_date") == cur_date]
    review = generate_daily_ai_review(
        cur_date=cur_date,
        account=acc,
        sentiment=sentiment,
        positions=state["positions"],
        today_actions=actions_log,
        today_trades=today_trades,
        strategy_weights=strategy_weights,
        resonance_opportunities=resonance_ops,
    )
    reviews = state.setdefault("daily_reviews", [])
    if reviews and reviews[0].get("date") == cur_date:
        reviews[0] = review
    else:
        reviews.insert(0, review)
    state["daily_reviews"] = reviews[:30]

    save_paper_state(state, state_file)
    return state


def reset_auto_paper_state(
    initial_cash: float = INITIAL_CASH,
    state_file: Path = STATE_FILE,
) -> Dict[str, Any]:
    state = _default_state(initial_cash)
    save_paper_state(state, state_file)
    return state
