from datetime import datetime
from typing import Any, Dict, List


def generate_daily_ai_review(
    cur_date: str,
    account: Dict[str, Any],
    sentiment: Dict[str, Any],
    positions: List[Dict[str, Any]],
    today_actions: List[str],
    today_trades: List[Dict[str, Any]],
    strategy_weights: Dict[str, Dict[str, Any]],
    resonance_opportunities: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    V2.5 每日盘后 AI 量化复盘战报生成器：
    自动汇总全市场情绪周期、账户净值归因、策略进化/熔断状态、交割单逐笔复盘与明日盯盘计划。
    """
    hot_secs = " / ".join(
        f"{s['name']}({s['pct_change']:+.2f}%)" for s in sentiment.get("hot_sectors", [])[:5]
    ) or "暂无"

    # 1. 策略进化状态摘要
    boosted = [w["strategy_name"] for w in strategy_weights.values() if w["weight"] > 1.1]
    fused = [w["strategy_name"] for w in strategy_weights.values() if w["is_fused"]]
    downweighted = [
        w["strategy_name"] for w in strategy_weights.values() if 0 < w["weight"] < 0.9
    ]

    # 2. 交割单归因点评
    sell_trades = [t for t in today_trades if t.get("side") == "SELL"]
    buy_trades = [t for t in today_trades if t.get("side") == "BUY"]
    sell_pnl_sum = sum(float(t.get("realized_pnl", 0.0)) for t in sell_trades)

    attribution_lines: List[str] = []
    for t in sell_trades:
        pnl = float(t.get("realized_pnl", 0.0))
        reason = str(t.get("reason", ""))
        if "追踪止盈" in reason or "5日线移动止盈" in reason:
            tag = "🎯 移动止盈锁利"
        elif "保本" in reason:
            tag = "🛡️ 保本无损退出"
        elif "时间止损" in reason:
            tag = "⏱️ 腾笼换鸟换股"
        elif "止损" in reason:
            tag = "✂️ 果断截断亏损"
        else:
            tag = "📤 策略信号离场"
        attribution_lines.append(
            f"- {tag}：**{t['name']}({t['symbol']})** {t['quantity']}股 @¥{t['price']:.2f}，"
            f"实现盈亏 `¥{pnl:+,.2f}`（{reason}）"
        )
    for t in buy_trades:
        attribution_lines.append(
            f"- 📥 新开仓：**{t['name']}({t['symbol']})** {t['quantity']}股 @¥{t['price']:.2f}（{t['reason']}）"
        )
    if not attribution_lines:
        attribution_lines.append("- 今日严守纪律，无新增买卖成交（持仓继续按四维风控线跟踪）。")

    # 3. 持仓健康度诊断
    pos_lines: List[str] = []
    for p in positions:
        pos_lines.append(
            f"- **{p['name']}({p['symbol']})**：持仓 {p['total_qty']}股（持有{p.get('holding_days', 0)}天），"
            f"浮盈 `{p['pnl_pct']:+.2f}%`（¥{p['unrealized_pnl']:+,.2f}），"
            f"状态 `{p.get('risk_stage', '正常风控')}`，动态止损线 `¥{p.get('stop_loss', '-')}`"
        )
    if not pos_lines:
        pos_lines.append("- 当前空仓（100% 现金待机），等待高置信度共振买点。")

    # 4. 明日重点盯盘计划（Top 3 共振/强势标的）
    watch_lines: List[str] = []
    for r in resonance_opportunities[:3]:
        watch_lines.append(
            f"- **{r['name']}({r['symbol']})** [{r.get('tags', '')}] | 综合分 `{r['composite_score']}` | "
            f"RPS20 `{r.get('rps20', 50)}` | 现价 `¥{r['price']:.2f}` / 参考止损 `¥{r['stop_loss']}`"
        )
    if not watch_lines:
        watch_lines.append("- 明日开盘重点观察主线板块前排分歧低吸机会，不盲目追高。")

    md_lines = [
        f"### 📋 《A股短线量化每日盘后复盘战报》 · {cur_date}",
        "",
        "#### 一、全市场情绪周期与主线定调",
        f"- **情绪温度**：`{sentiment['temperature']} 分` · **{sentiment['phase_name']}**",
        f"- **盘面广度**：涨停 `{sentiment['limit_up_count']}` 家 / 跌停 `{sentiment['limit_down_count']}` 家 | 封板率 `{sentiment['seal_rate_pct']}%` | 最高连板 `{sentiment['max_board']}板` | 昨涨停溢价 `{sentiment['prev_zt_premium_pct']:+.2f}%`",
        f"- **今日主线板块 Top 5**：{hot_secs}",
        f"- **周期仓位指令**：建议仓位上限 `{sentiment['suggested_position_cap_pct']}%`（≤{sentiment['suggested_max_positions']}只）— {sentiment['advice']}",
        "",
        "#### 二、30万模拟盘账户战绩与持仓体检",
        f"- **总资产**：`¥{account['total_equity']:,.2f}` | **累计总收益**：`{account['total_return_pct']:+.2f}%`（`¥{account['total_pnl']:+,.2f}`）",
        f"- **资金分布**：可用现金 `¥{account['cash']:,.2f}` | 持仓市值 `¥{account['market_value']:,.2f}`（仓位 `{account.get('position_ratio_pct', 0):.1f}%`）",
        *pos_lines,
        "",
        "#### 三、今日交割单逐笔归因复盘",
        *(
            [f"- 今日平仓汇总盈亏：`¥{sell_pnl_sum:+,.2f}`（共 {len(sell_trades)} 笔卖出 / {len(buy_trades)} 笔买入）"]
            if (sell_trades or buy_trades)
            else []
        ),
        *attribution_lines,
        "",
        "#### 四、策略自适应进化与熔断监控",
        f"- 🔥 **强势加权策略**：{', '.join(boosted) if boosted else '无（均衡运行）'}",
        f"- ⚠️ **降权观察策略**：{', '.join(downweighted) if downweighted else '无'}",
        f"- 🧊 **连亏熔断休眠**：{', '.join(fused) if fused else '无（全部策略健康）'}",
        "",
        "#### 五、明日实战盯盘备选池",
        *watch_lines,
    ]

    return {
        "date": cur_date,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "headline": (
            f"{cur_date} | {sentiment['phase_name']}({sentiment['temperature']}分) | "
            f"总资产 ¥{account['total_equity']:,.2f} ({account['total_return_pct']:+.2f}%)"
        ),
        "summary_metrics": {
            "total_equity": account["total_equity"],
            "total_return_pct": account["total_return_pct"],
            "temperature": sentiment["temperature"],
            "phase_name": sentiment["phase_name"],
            "today_buys": len(buy_trades),
            "today_sells": len(sell_trades),
            "today_realized_pnl": round(sell_pnl_sum, 2),
            "fused_count": len(fused),
        },
        "markdown": "\n".join(md_lines),
    }
