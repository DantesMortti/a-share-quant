from typing import Dict, List, Optional

from ..config import DEFAULT_WATCHLIST
from ..data_provider import market_data
from ..models import StrategyMeta, StrategySignal
from .base import BaseStrategy
from .ma_pullback import MAPullbackStrategy
from .rsi_reversion import RSIReversionStrategy
from .volume_breakout import VolumeBreakoutStrategy

STRATEGIES: Dict[str, BaseStrategy] = {
    "volume_breakout": VolumeBreakoutStrategy(),
    "ma_pullback": MAPullbackStrategy(),
    "rsi_reversion": RSIReversionStrategy(),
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
