from typing import Any, Dict, List, Optional

from .backtest import run_backtest
from .strategies.registry import STRATEGIES


def compute_adaptive_strategy_weights(
    paper_trades: Optional[List[Dict[str, Any]]] = None,
    lookback_days: int = 65,
    slippage_pct: float = 0.0015,
) -> Dict[str, Dict[str, Any]]:
    """
    V2.5 策略自适应权重与连亏熔断引擎 (Meta-Strategy Engine)：
    - 对 7 大短线策略分别执行近 65 个交易日的滚动真实滑点评估，并融合模拟盘真实交割单表现
    - 动态分配权重 (0.0 ~ 1.45)：
      * 🔥 强势加权 (1.20 ~ 1.45)：近期正收益且胜率/盈亏比优秀
      * ✅ 正常运行 (0.90 ~ 1.15)：表现平稳
      * ⚠️ 降权观察 (0.55 ~ 0.75)：近期风格不适配、轻微亏损
      * 🧊 熔断休眠 (0.00)：连续亏损 >= 3 笔且近期收益 < -3.0%，自动暂停新开仓防止连续打脸
    """
    paper_trades = paper_trades or []
    results: Dict[str, Dict[str, Any]] = {}

    for strat_id, strat in STRATEGIES.items():
        # 1. 近 65 日滚动评估（带 0.15% 双边滑点与大师风控）
        bt = run_backtest(
            strategy_id=strat_id,
            days=lookback_days,
            initial_cash=300_000.0,
            slippage_pct=slippage_pct,
        )
        m = bt["metrics"]
        ret_pct = float(m["total_return_pct"])
        win_rate = float(m["win_rate_pct"])
        pf = float(m["profit_factor"])
        tail_losses = int(m.get("tail_consec_losses", 0))
        closed = int(m["closed_trades"])

        # 2. 结合真实模拟盘该策略的尾部连亏
        real_sells = [
            t for t in paper_trades if t.get("side") == "SELL" and t.get("strategy_id") == strat_id
        ]
        real_tail_losses = 0
        for t in real_sells:
            if float(t.get("realized_pnl", 0.0)) <= 0:
                real_tail_losses += 1
            else:
                break

        effective_consec_losses = max(tail_losses, real_tail_losses)

        # 3. 判定状态与动态权重
        is_fused = effective_consec_losses >= 3 and ret_pct < -3.0
        if is_fused:
            weight = 0.0
            status = "🧊 熔断休眠"
            note = f"触发连亏熔断（连续亏损{effective_consec_losses}笔且近{lookback_days}日收益{ret_pct:+.2f}%），自动暂停开仓"
        elif ret_pct >= 3.0 and (pf >= 1.3 or win_rate >= 55.0):
            weight = round(min(1.45, 1.20 + ret_pct / 40.0), 2)
            status = "🔥 强势加权"
            note = f"当前市场风格高度契合（近{lookback_days}日{ret_pct:+.2f}%，胜率{win_rate:.1f}%），自动加权优先出击"
        elif ret_pct < -1.5 or (closed >= 3 and pf < 0.85):
            weight = 0.65
            status = "⚠️ 降权观察"
            note = f"近期风格偏弱（近{lookback_days}日{ret_pct:+.2f}%，盈亏比{pf:.2f}），自动降权控制回撤"
        else:
            weight = 1.0
            status = "✅ 正常运行"
            note = f"表现稳健（近{lookback_days}日{ret_pct:+.2f}%，胜率{win_rate:.1f}%），按标准权重运行"

        results[strat_id] = {
            "strategy_id": strat_id,
            "strategy_name": strat.meta.name,
            "weight": weight,
            "status": status,
            "is_fused": is_fused,
            "recent_return_pct": ret_pct,
            "win_rate_pct": win_rate,
            "profit_factor": pf,
            "closed_trades": closed,
            "consec_losses": effective_consec_losses,
            "note": note,
        }

    return results
