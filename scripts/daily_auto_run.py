"""
每日全盘自动模拟盘执行入口（V5.0：6大逆向微结构策略 + 左侧双段建仓 + 逆向派发止盈 + 15:00闭市仅结算锁 + 手机推送）。
用法：
    python scripts/daily_auto_run.py --notify
    python scripts/daily_auto_run.py --sim-only --advance-day --notify
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.auto_paper_store import run_daily_auto_session  # noqa: E402
from app.data_provider import market_data  # noqa: E402
from app.notifier import NotifierManager, build_intraday_alert_markdown  # noqa: E402


def _detect_session_mode() -> str:
    bj = datetime.now(timezone(timedelta(hours=8)))
    hm = bj.hour * 100 + bj.minute
    if 930 <= hm < 1200:
        return "morning"
    if 1300 <= hm < 1458:
        return "tail"
    return "close"


def main() -> None:
    parser = argparse.ArgumentParser(description="A股短线量化每日全盘自动模拟盘脚本 (V5.0)")
    parser.add_argument("--sim-only", action="store_true", help="强制使用本地仿真行情引擎")
    parser.add_argument("--no-full-market", action="store_true", help="仅扫描默认观察池，不拉取全市场快照")
    parser.add_argument("--advance-day", action="store_true", help="若当日已运行，则推进下一模拟交易日")
    parser.add_argument("--strategy", type=str, default=None, help="指定单一策略ID（留空为6策略逆向自适应融合）")
    parser.add_argument("--notify", action="store_true", help="运行完成后自动推送战报/预警到已配置的手机渠道")
    parser.add_argument(
        "--session",
        type=str,
        default="auto",
        choices=["auto", "morning", "tail", "close"],
        help="推送模式：auto(按北京时间自动判断) / morning(早盘预警) / tail(尾盘调仓预警) / close(盘后完整复盘战报)",
    )
    args = parser.parse_args()

    if args.sim_only:
        market_data.set_mode(prefer_live=False)

    bj_now = datetime.now(timezone(timedelta(hours=8)))
    bj_hm = bj_now.hour * 100 + bj_now.minute
    bj_time_str = bj_now.strftime("%H:%M")

    # 智能时间防呆纠偏：15:00 闭市后强制进入 close 仅结算模式，严禁闭市后下单
    detected_mode = _detect_session_mode()
    if args.session == "auto":
        mode = detected_mode
    elif bj_hm >= 1500:
        mode = "close"
    elif 1300 <= bj_hm < 1500 and args.session == "morning":
        mode = "tail"
    else:
        mode = args.session

    is_settle_only = (not args.sim_only) and (mode == "close" or bj_hm >= 1500)

    try:
        state = run_daily_auto_session(
            strategy_id=args.strategy,
            use_full_market=not args.no_full_market,
            advance_if_same_day=args.advance_day,
            strict_live=not args.sim_only,
            settle_only=is_settle_only,
        )
    except RuntimeError as exc:
        print(str(exc))
        return
    acc = state["account"]
    latest_log = state["run_logs"][0]
    print(f"=== A股短线模拟盘运行完成 ({acc['last_run_date']} | mode={mode} | settle_only={is_settle_only}) ===")
    print(f"数据源: {acc['data_mode']} | 扫描标的数: {acc.get('scanned_count', 0)}")
    print(
        f"总资产: ¥{acc['total_equity']:,.2f} | 可用资金: ¥{acc['cash']:,.2f} | "
        f"持仓市值: ¥{acc['market_value']:,.2f} | 累计收益: {acc['total_return_pct']:+.2f}%"
    )
    print("本次执行动作:")
    for act in latest_log["actions"]:
        print(f"  - {act}")

    if args.notify:
        notifier = NotifierManager()
        channels = notifier.configured_channels()
        if not channels:
            print("[推送提示] 未检测到任何推送密钥（GitHub Secrets / 环境变量），已安静跳过。")
            return

        if mode == "close":
            reviews = state.get("daily_reviews", [])
            if reviews:
                rev = reviews[0]
                title = f"📈 A股短线盘后复盘 | {acc['last_run_date']} ({acc['total_return_pct']:+.2f}%)"
                res = notifier.send_markdown(title, rev["markdown"])
                print(f"[盘后战报推送] 渠道 {channels} -> 成功 {res['success_count']}/{res['sent_count']}")
        else:
            label = f"早盘({bj_time_str})巡航" if mode == "morning" else f"尾盘({bj_time_str})黄金窗口"
            alert_md = build_intraday_alert_markdown(state, session_label=label)
            if alert_md:
                title = f"🚨 A股短线{label}预警 | {acc['last_run_date']}"
                res = notifier.send_markdown(title, alert_md)
                print(f"[盘中预警推送] 渠道 {channels} -> 成功 {res['success_count']}/{res['sent_count']}")
            else:
                print(f"[{label}] 无重要成交、止损预警或高分共振，免打扰跳过推送。")


if __name__ == "__main__":
    main()
