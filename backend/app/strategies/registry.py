from typing import Any, Dict, List, Optional

from ..config import DEFAULT_WATCHLIST
from ..data_provider import market_data
from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy
from .boll_squeeze import BollSqueezeStrategy
from .dragon_momentum import DragonMomentumStrategy
from .ma_pullback import MAPullbackStrategy
from .macd_golden_cross import MACDGoldenCrossStrategy
from .rsi_reversion import RSIReversionStrategy
from .volume_breakout import VolumeBreakoutStrategy

STRATEGIES: Dict[str, BaseStrategy] = {
    "volume_breakout": VolumeBreakoutStrategy(),
    "ma_pullback": MAPullbackStrategy(),
    "rsi_reversion": RSIReversionStrategy(),
    "dragon_momentum": DragonMomentumStrategy(),
    "macd_golden_cross": MACDGoldenCrossStrategy(),
    "boll_squeeze": BollSqueezeStrategy(),
}


def list_strategies() -> List[StrategyMeta]:
    return [s.meta for s in STRATEGIES.values()]


def get_strategy(strategy_id: str) -> BaseStrategy:
    if strategy_id not in STRATEGIES:
        raise ValueError(f"未知策略 ID: {strategy_id}")
    return STRATEGIES[strategy_id]


def scan_signals(
    strategy_id: Optional[str] = None,
    symbols: Optional[List[str]] = None,
) -> List[StrategySignal]:
    """扫描股票池，输出按动作优先级与评分排序的交易信号。"""
    target_strategies = [get_strategy(strategy_id)] if strategy_id else list(STRATEGIES.values())
    target_symbols = symbols or [item["symbol"] for item in DEFAULT_WATCHLIST]

    results: List[StrategySignal] = []
    for symbol in target_symbols:
        meta = market_data.get_stock_meta(symbol)
        df, _ = market_data.get_daily_bars(symbol, days=120)
        if df.empty:
            continue
        for strat in target_strategies:
            sig = strat.evaluate_latest(symbol, meta["name"], df)
            results.append(sig)

    priority = {"BUY": 0, "SELL": 1, "HOLD": 2}
    results.sort(key=lambda s: (priority.get(s.action, 9), -s.score))
    return results


def compute_market_sentiment(symbols: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    智能市场情绪温度计 (0 ~ 100)：
    基于股票池上涨家数比例、站上20日均线比例、平均涨跌幅及强势股占比，
    自动给出当日市场温度与智能仓位风控建议。
    """
    target_symbols = symbols or [item["symbol"] for item in DEFAULT_WATCHLIST]
    up_cnt = 0
    above_ma20_cnt = 0
    strong_cnt = 0
    pcts: List[float] = []

    for sym in target_symbols:
        df, _ = market_data.get_daily_bars(sym, days=30)
        if df.empty:
            continue
        last = df.iloc[-1]
        pct = float(last["pct_change"])
        pcts.append(pct)
        if pct > 0:
            up_cnt += 1
        if float(last["close"]) >= float(last["ma20"]):
            above_ma20_cnt += 1
        if pct >= 3.0:
            strong_cnt += 1

    total = max(len(pcts), 1)
    up_ratio = up_cnt / total
    ma20_ratio = above_ma20_cnt / total
    strong_ratio = strong_cnt / total
    avg_pct = sum(pcts) / total

    # 综合温度 0 ~ 100
    score = up_ratio * 42.0 + ma20_ratio * 35.0 + strong_ratio * 15.0 + max(-2.0, min(2.0, avg_pct)) * 4.0 + 8.0
    temperature = round(max(0.0, min(100.0, score)), 1)

    if temperature >= 72:
        regime = "强势主升 · 积极进攻"
        suggested_max_pos = 5
        suggested_position_cap = 90
        advice = "赚钱效应强，优先关注【趋势量价突破 / 龙头强势二波 / 布林缩口突破】共振标的。"
    elif temperature >= 50:
        regime = "震荡轮动 · 均衡出击"
        suggested_max_pos = 4
        suggested_position_cap = 75
        advice = "结构性行情，重个股轻指数，优先低吸【均线动量回踩 / MACD水上金叉】标的，不盲目追高。"
    elif temperature >= 32:
        regime = "分化偏弱 · 精选防守"
        suggested_max_pos = 3
        suggested_position_cap = 50
        advice = "短线接力溢价下降，收缩仓位，优先关注【RSI超跌均值回归】与多策略共振的高胜率机会。"
    else:
        regime = "情绪冰点 · 严控回撤"
        suggested_max_pos = 2
        suggested_position_cap = 30
        advice = "市场普遍走弱，严守止损纪律，以现金为主，仅轻仓博弈深度超跌反抽。"

    return {
        "temperature": temperature,
        "regime": regime,
        "up_count": up_cnt,
        "total_count": total,
        "up_ratio_pct": round(up_ratio * 100.0, 1),
        "above_ma20_pct": round(ma20_ratio * 100.0, 1),
        "avg_pct": round(avg_pct, 2),
        "suggested_max_positions": suggested_max_pos,
        "suggested_position_cap_pct": suggested_position_cap,
        "advice": advice,
    }


def scan_resonance_opportunities(symbols: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """
    智能多策略共振融合选股：
    对同一只标的汇总 6 大短线策略的信号，若被 >=2 个策略同时触发 BUY 则标记为【多策略共振】并给予加权加分。
    """
    all_sigs = scan_signals(strategy_id=None, symbols=symbols)
    by_symbol: Dict[str, List[StrategySignal]] = {}
    for s in all_sigs:
        by_symbol.setdefault(s.symbol, []).append(s)

    ranked: List[Dict[str, Any]] = []
    for sym, sigs in by_symbol.items():
        buys = [s for s in sigs if s.action == "BUY"]
        sells = [s for s in sigs if s.action == "SELL"]
        if not buys:
            continue
        buys.sort(key=lambda x: -x.score)
        top = buys[0]
        resonance_count = len(buys)
        # 多策略共振加权评分（每多1个策略共振 +8 分，封顶 100）
        composite_score = round(min(100.0, top.score + (resonance_count - 1) * 8.0), 1)
        ranked.append(
            {
                "symbol": sym,
                "name": top.name,
                "price": top.price,
                "date": top.date,
                "resonance_count": resonance_count,
                "is_resonance": resonance_count >= 2,
                "composite_score": composite_score,
                "strategies": [b.strategy_name for b in buys],
                "primary_strategy_id": top.strategy_id,
                "primary_strategy_name": top.strategy_name,
                "reason": "；".join(f"[{b.strategy_name}]{b.reason}" for b in buys[:2]),
                "stop_loss": top.stop_loss,
                "take_profit": top.take_profit,
                "sell_warnings": len(sells),
            }
        )

    ranked.sort(key=lambda x: (-x["resonance_count"], -x["composite_score"]))
    return ranked
