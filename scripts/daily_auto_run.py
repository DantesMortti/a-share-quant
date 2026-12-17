"""
每日全盘自动模拟盘执行入口（供 GitHub Actions 定时任务或本地定时任务调用）。
用法：
    python scripts/daily_auto_run.py
    python scripts/daily_auto_run.py --sim-only --advance-day
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.auto_paper_store import run_daily_auto_session  # noqa: E402
from app.data_provider import market_data  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="A股短线量化每日全盘自动模拟盘脚本")
    parser.add_argument("--sim-only", action="store_true", help="强制使用本地仿真行情引擎")
    parser.add_argument("--no-full-market", action="store_true", help="仅扫描默认观察池，不拉取全市场快照")
    parser.add_argument("--advance-day", action="store_true", help="若当日已运行，则推进下一模拟交易日")
    parser.add_argument("--strategy", type=str, default=None, help="指定单一策略ID（留空为三策略融合择优）")
    args = parser.parse_args()

    if args.sim_only:
        market_data.set_mode(prefer_live=False)

    state = run_daily_auto_session(
        strategy_id=args.strategy,
        use_full_market=not args.no_full_market,
        advance_if_same_day=args.advance_day,
    )
    acc = state["account"]
    latest_log = state["run_logs"][0]
    print(f"=== A股短线模拟盘每日运行完成 ({acc['last_run_date']}) ===")
    print(f"数据源: {acc['data_mode']} | 扫描标的数: {acc.get('scanned_count', 0)}")
    print(
        f"总资产: ¥{acc['total_equity']:,.2f} | 可用资金: ¥{acc['cash']:,.2f} | "
        f"持仓市值: ¥{acc['market_value']:,.2f} | 累计收益: {acc['total_return_pct']:+.2f}%"
    )
    print("今日执行动作:")
    for act in latest_log["actions"]:
        print(f"  - {act}")


if __name__ == "__main__":
    main()
