from typing import Any, Dict, List, Optional

from ..config import DEFAULT_WATCHLIST
from ..data_provider import market_data
from ..market_regime import regime_engine
from ..models import StrategyMeta, StrategySignal
from .air_refuel import AirRefuelStrategy
from .base import BaseStrategy
from .boll_squeeze import BollSqueezeStrategy
from .dragon_momentum import DragonMomentumStrategy
from .gap_reversal import GapReversalStrategy
from .ma_pullback import MAPullbackStrategy
from .overnight_limit_gene import OvernightLimitGeneStrategy
from .rsi_reversion import RSIReversionStrategy
from .vcp_breakout import VCPBreakoutStrategy
from .volume_breakout import VolumeBreakoutStrategy
from .wyckoff_spring import WyckoffSpringStrategy

# V4.0 10 大策略矩阵（9 大核心稳健/趋势策略 + 1 套独立 25% 仓位尾盘隔夜打板策略）
STRATEGIES: Dict[str, BaseStrategy] = {
    "overnight_limit_gene": OvernightLimitGeneStrategy(),
    "wyckoff_spring": WyckoffSpringStrategy(),
    "air_refuel": AirRefuelStrategy(),
    "gap_reversal": GapReversalStrategy(),
    "rsi_reversion": RSIReversionStrategy(),
    "vcp_breakout": VCPBreakoutStrategy(),
    "volume_breakout": VolumeBreakoutStrategy(),
    "dragon_momentum": DragonMomentumStrategy(),
    "ma_pullback": MAPullbackStrategy(),
    "boll_squeeze": BollSqueezeStrategy(),
}


def list_strategies() -> List[StrategyMeta]:
    return [s.meta for s in STRATEGIES.values()]


def get_strategy(strategy_id: str) -> BaseStrategy:
    if strategy_id not in STRATEGIES:
        raise ValueError(f"未知策略 ID: {strategy_id}")
    return STRATEGIES[strategy_id]


def compute_rps_rankings(symbols: Optional[List[str]] = None) -> Dict[str, Dict[str, float]]:
    """
    欧奈尔 RPS 相对强度评分 (0 ~ 100)：
    计算标的近 20 日 / 50 日相对涨幅在股票池中的百分位排名，自动锁定市场前排强势股。
    """
    target_symbols = symbols or [item["symbol"] for item in DEFAULT_WATCHLIST]
    ret20_list: List[tuple] = []
    ret50_list: List[tuple] = []

    for sym in target_symbols:
        df, _ = market_data.get_daily_bars(sym, days=65)
        if len(df) < 15:
            continue
        last_close = float(df.iloc[-1]["close"])
        c20 = float(df.iloc[max(0, len(df) - 21)]["close"])
        c50 = float(df.iloc[max(0, len(df) - 51)]["close"])
        r20 = (last_close / c20 - 1.0) * 100.0 if c20 > 0 else 0.0
        r50 = (last_close / c50 - 1.0) * 100.0 if c50 > 0 else 0.0
        ret20_list.append((sym, r20))
        ret50_list.append((sym, r50))

    def _to_percentile(items: List[tuple]) -> Dict[str, float]:
        if not items:
            return {}
        ordered = sorted(items, key=lambda x: x[1])
        n = len(ordered)
        res = {}
        for rank, (sym, _) in enumerate(ordered):
            pct = 100.0 if n == 1 else round((rank / (n - 1)) * 100.0, 1)
            res[sym] = pct
        return res

    rps20 = _to_percentile(ret20_list)
    rps50 = _to_percentile(ret50_list)
    ret20_map = dict(ret20_list)

    out: Dict[str, Dict[str, float]] = {}
    for sym in target_symbols:
        out[sym] = {
            "rps20": rps20.get(sym, 50.0),
            "rps50": rps50.get(sym, 50.0),
            "ret20_pct": round(ret20_map.get(sym, 0.0), 2),
        }
    return out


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
    """返回全市场真实情绪周期（涨跌停、封板率、连板高度、昨涨停溢价、主线板块 Top 5）。"""
    return regime_engine.get_market_regime()


def scan_resonance_opportunities(
    symbols: Optional[List[str]] = None,
    hot_sectors: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    V3.5 智能大师级选股雷达：
    - 9 大精锐短线策略共振加权（>=2 策略同时 BUY 标记为【🔥 多策略共振】）
    - 叠加【欧奈尔 RPS20 相对强度】过滤（RPS20 >= 75 加分，弱势股降权）
    - 叠加【主线板块共振】（所属板块命中当日主线 Top 3 加分）
    - 叠加【普跌日逆势抗跌 Alpha】（二轮实验胜出方案B：普跌日逆势收阳站稳MA10额外+10分！）
    """
    target_symbols = symbols or [item["symbol"] for item in DEFAULT_WATCHLIST]
    if hot_sectors is None:
        hot_sectors = regime_engine.get_market_regime().get("hot_sector_names", [])

    # 计算当日标的池下跌家数占比，识别是否为“普跌恐慌日”
    day_pct_map: Dict[str, float] = {}
    above_ma10_map: Dict[str, bool] = {}
    for sym in target_symbols:
        df, _ = market_data.get_daily_bars(sym, days=20)
        if not df.empty:
            last = df.iloc[-1]
            day_pct_map[sym] = float(last["pct_change"])
            above_ma10_map[sym] = float(last["close"]) >= float(last["ma10"])
    is_broad_down_day = (
        len(day_pct_map) >= 10
        and (sum(1 for p in day_pct_map.values() if p < 0) / len(day_pct_map)) >= 0.65
    )

    rps_map = compute_rps_rankings(target_symbols)
    all_sigs = scan_signals(strategy_id=None, symbols=target_symbols)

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

        meta = market_data.get_stock_meta(sym)
        sector = meta.get("sector", "综合")
        in_hot_sector = any(h and (h in sector or sector in h) for h in hot_sectors)

        rps_info = rps_map.get(sym, {"rps20": 50.0, "rps50": 50.0, "ret20_pct": 0.0})
        rps20 = rps_info["rps20"]
        rps50 = rps_info["rps50"]

        # 普跌日逆势抗跌 Alpha 判定
        is_down_day_alpha = (
            is_broad_down_day
            and day_pct_map.get(sym, 0.0) >= 0.6
            and above_ma10_map.get(sym, False)
        )

        # 综合打分：基础分 + 多策略共振(+8/个) + 主线板块(+7) + RPS强势(+6) + 普跌抗跌Alpha(+10)
        bonus = (resonance_count - 1) * 8.0
        if in_hot_sector:
            bonus += 7.0
        if rps20 >= 75.0:
            bonus += 6.0
        elif rps20 < 30.0 and top.strategy_id not in ("rsi_reversion", "wyckoff_spring"):
            bonus -= 8.0
        if is_down_day_alpha:
            bonus += 10.0

        composite_score = round(min(100.0, max(0.0, top.score + bonus)), 1)

        tags = []
        if resonance_count >= 2:
            tags.append(f"🔥{resonance_count}策略共振")
        if is_down_day_alpha:
            tags.append("🛡️普跌抗跌Alpha")
        if in_hot_sector:
            tags.append(f"🚀主线:{sector}")
        if rps20 >= 75.0:
            tags.append(f"⚡RPS强({rps20:.0f})")

        ranked.append(
            {
                "symbol": sym,
                "name": top.name,
                "sector": sector,
                "price": top.price,
                "date": top.date,
                "resonance_count": resonance_count,
                "is_resonance": resonance_count >= 2,
                "in_hot_sector": in_hot_sector,
                "is_down_day_alpha": is_down_day_alpha,
                "rps20": rps20,
                "rps50": rps50,
                "ret20_pct": rps_info["ret20_pct"],
                "tags": " ".join(tags) if tags else "⭐单策略买点",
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

    ranked.sort(key=lambda x: (-x["composite_score"], -x["resonance_count"], -x["rps20"]))
    return ranked
