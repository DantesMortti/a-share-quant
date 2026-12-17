import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

from app.auto_paper_store import (  # noqa: E402
    load_paper_state,
    reset_auto_paper_state,
    run_daily_auto_session,
)
from app.backtest import compare_all_strategies  # noqa: E402
from app.config import (  # noqa: E402
    COMMISSION_RATE,
    DEFAULT_WATCHLIST,
    INITIAL_CASH,
    MIN_COMMISSION,
    STAMP_TAX_RATE,
    TRANSFER_FEE_RATE,
)
from app.data_provider import market_data  # noqa: E402
from app.strategies.registry import get_strategy, list_strategies, scan_signals  # noqa: E402

st.set_page_config(
    page_title="A股短线量化自动模拟盘 (30W · 万0.854免5)",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
    .metric-card {
        background: #111827;
        border: 1px solid #223047;
        border-radius: 10px;
        padding: 12px 16px;
    }
    .badge-rule {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        background: rgba(59, 130, 246, 0.15);
        color: #93c5fd;
        font-size: 12px;
        margin-right: 6px;
        margin-bottom: 4px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _init_if_needed() -> dict:
    state = load_paper_state()
    if not state["account"].get("last_run_date"):
        state = run_daily_auto_session(use_full_market=False)
    return state


def render_kline_plotly(symbol: str, strategy_id: str, days: int = 120) -> go.Figure:
    meta = market_data.get_stock_meta(symbol)
    df, _ = market_data.get_daily_bars(symbol, days=days)
    strat = get_strategy(strategy_id)
    markers = strat.generate_history_markers(symbol, meta["name"], df)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.74, 0.26],
    )

    # A股红涨绿跌蜡烛图
    fig.add_trace(
        go.Candlestick(
            x=df["date"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            increasing_line_color="#ef4444",
            increasing_fillcolor="#ef4444",
            decreasing_line_color="#22c55e",
            decreasing_fillcolor="#22c55e",
            name="K线",
        ),
        row=1,
        col=1,
    )

    for col, color, label in [
        ("ma5", "#f59e0b", "MA5"),
        ("ma10", "#38bdf8", "MA10"),
        ("ma20", "#c084fc", "MA20"),
    ]:
        fig.add_trace(
            go.Scatter(
                x=df["date"],
                y=df[col],
                mode="lines",
                line=dict(color=color, width=1.2),
                name=label,
            ),
            row=1,
            col=1,
        )

    # 策略历史买卖点标记
    buy_m = [m for m in markers if m["action"] == "BUY"]
    sell_m = [m for m in markers if m["action"] == "SELL"]
    if buy_m:
        fig.add_trace(
            go.Scatter(
                x=[m["date"] for m in buy_m],
                y=[m["price"] * 0.985 for m in buy_m],
                mode="markers+text",
                marker=dict(symbol="triangle-up", size=11, color="#ef4444"),
                text=["B"] * len(buy_m),
                textposition="bottom center",
                textfont=dict(color="#ef4444", size=10),
                name="策略买点(B)",
            ),
            row=1,
            col=1,
        )
    if sell_m:
        fig.add_trace(
            go.Scatter(
                x=[m["date"] for m in sell_m],
                y=[m["price"] * 1.015 for m in sell_m],
                mode="markers+text",
                marker=dict(symbol="triangle-down", size=11, color="#22c55e"),
                text=["S"] * len(sell_m),
                textposition="top center",
                textfont=dict(color="#22c55e", size=10),
                name="策略卖点(S)",
            ),
            row=1,
            col=1,
        )

    # 成交量
    vol_colors = [
        "rgba(239,68,68,0.55)" if c >= o else "rgba(34,197,94,0.55)"
        for c, o in zip(df["close"], df["open"])
    ]
    fig.add_trace(
        go.Bar(x=df["date"], y=df["volume"], marker_color=vol_colors, name="成交量"),
        row=2,
        col=1,
    )

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#111827",
        plot_bgcolor="#111827",
        height=520,
        margin=dict(l=12, r=12, t=24, b=12),
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
    )
    fig.update_xaxes(type="category", nticks=10)
    return fig


def main() -> None:
    strategies = list_strategies()
    strat_map = {s.id: s for s in strategies}

    # 侧边栏控制
    with st.sidebar:
        st.title("⚙️ 模拟盘控制台")
        prefer_live = st.toggle("优先 AKShare 实时A股行情", value=True)
        if market_data.prefer_live != prefer_live:
            market_data.set_mode(prefer_live=prefer_live)

        st.markdown("---")
        st.subheader("🤖 每日全盘自动运行")
        strat_choice = st.selectbox(
            "自动调仓策略",
            options=["ALL"] + [s.id for s in strategies],
            format_func=lambda x: "三策略融合择优（推荐）" if x == "ALL" else strat_map[x].name,
        )
        use_full_market = st.checkbox("启用全盘活跃股扫描 (AKShare)", value=True)

        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("▶ 立即跑今日", use_container_width=True, type="primary"):
                with st.spinner("正在扫描全盘并执行自动调仓..."):
                    run_daily_auto_session(
                        strategy_id=None if strat_choice == "ALL" else strat_choice,
                        use_full_market=use_full_market,
                        advance_if_same_day=False,
                    )
                st.success("今日模拟盘已运行完成")
                st.rerun()
        with col_b:
            if st.button("⏩ 推演次日(T+1)", use_container_width=True):
                with st.spinner("正在推进下一模拟交易日并解冻T+1..."):
                    run_daily_auto_session(
                        strategy_id=None if strat_choice == "ALL" else strat_choice,
                        use_full_market=False,
                        advance_if_same_day=True,
                    )
                st.success("已推进下一交易日")
                st.rerun()

        if st.button("🔄 重置为 30万初始资金", use_container_width=True):
            reset_auto_paper_state(INITIAL_CASH)
            st.warning("已重置模拟盘账户为 ¥300,000")
            st.rerun()

        st.markdown("---")
        st.caption(
            f"**当前交易费率模型**\n\n"
            f"- 初始资金：`¥{INITIAL_CASH:,.0f}`\n"
            f"- 佣金率：`万{COMMISSION_RATE * 10000:.3f}`（**免5**，最低 `¥{MIN_COMMISSION:.0f}`）\n"
            f"- 过户费：`万{TRANSFER_FEE_RATE * 10000:.1f}`（双边）\n"
            f"- 印花税：`万{STAMP_TAX_RATE * 10000:.1f}`（仅卖出）\n"
            f"- 交收规则：`A股 T+1 / 100股一手 / 涨跌停拦截`"
        )

    state = _init_if_needed()
    acc = state["account"]

    # 顶部标题与规则徽章
    st.title("📈 A股短线量化 · 每日全盘自动模拟盘")
    st.markdown(
        f"""
        <div>
            <span class="badge-rule">初始资金 ¥{acc['initial_cash']:,.0f}</span>
            <span class="badge-rule">佣金万0.854 · 免5</span>
            <span class="badge-rule">卖出印花税万5</span>
            <span class="badge-rule">A股 T+1 严格交收</span>
            <span class="badge-rule">最近自动运行: {acc.get('last_run_date') or '--'}</span>
            <span class="badge-rule">数据源: {'AKShare 实时A股' if acc.get('data_mode') == 'akshare_live' else '高拟真A股引擎'}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 账户核心 KPI
    k1, k2, k3, k4, k5 = st.columns(5)
    pnl = float(acc.get("total_pnl", 0.0))
    ret_pct = float(acc.get("total_return_pct", 0.0))
    k1.metric("总资产 (CNY)", f"¥{acc['total_equity']:,.2f}", f"{ret_pct:+.2f}%")
    k2.metric("可用资金", f"¥{acc['cash']:,.2f}")
    k3.metric("持仓市值", f"¥{acc['market_value']:,.2f}", f"仓位 {acc.get('position_ratio_pct', 0):.1f}%")
    k4.metric("累计总盈亏", f"¥{pnl:+,.2f}")
    k5.metric("当前持股 / 累计成交", f"{len(state['positions'])} 只 / {len(state['trades'])} 笔")

    tab_paper, tab_kline, tab_signals, tab_backtest = st.tabs(
        ["📊 每日自动模拟盘实况", "🕯️ K线与买卖点分析", "⚡ 多策略信号扫描台", "🏆 三策略历史回测对比"]
    )

    # Tab 1: 每日自动模拟盘实况
    with tab_paper:
        col_left, col_right = st.columns([1.35, 1.0])
        with col_left:
            st.subheader("账户净值走势")
            eq_hist = state.get("equity_history", [])
            if eq_hist:
                eq_df = pd.DataFrame(eq_hist)
                fig_eq = go.Figure()
                fig_eq.add_trace(
                    go.Scatter(
                        x=eq_df["date"],
                        y=eq_df["total_equity"],
                        mode="lines+markers",
                        fill="tozeroy",
                        line=dict(color="#ef4444", width=2.2),
                        fillcolor="rgba(239,68,68,0.18)",
                        name="账户总资产",
                    )
                )
                fig_eq.add_hline(
                    y=acc["initial_cash"],
                    line_dash="dash",
                    line_color="#64748b",
                    annotation_text="初始资金 30万",
                )
                fig_eq.update_layout(
                    template="plotly_dark",
                    paper_bgcolor="#111827",
                    plot_bgcolor="#111827",
                    height=300,
                    margin=dict(l=12, r=12, t=20, b=12),
                )
                st.plotly_chart(fig_eq, use_container_width=True)
            else:
                st.info("暂无净值记录，请点击左侧“立即跑今日”。")

            st.subheader("当前模拟持仓（含 T+1 冻结与风控线）")
            if state["positions"]:
                pos_df = pd.DataFrame(state["positions"])[
                    [
                        "symbol",
                        "name",
                        "total_qty",
                        "available_qty",
                        "frozen_qty",
                        "avg_cost",
                        "last_price",
                        "unrealized_pnl",
                        "pnl_pct",
                        "stop_loss",
                        "take_profit",
                        "strategy_name",
                    ]
                ].rename(
                    columns={
                        "symbol": "代码",
                        "name": "名称",
                        "total_qty": "持仓股数",
                        "available_qty": "可卖(T+1)",
                        "frozen_qty": "今日冻结",
                        "avg_cost": "成本价",
                        "last_price": "最新价",
                        "unrealized_pnl": "浮动盈亏(元)",
                        "pnl_pct": "收益率(%)",
                        "stop_loss": "止损价",
                        "take_profit": "止盈价",
                        "strategy_name": "来源策略",
                    }
                )
                st.dataframe(pos_df, use_container_width=True, hide_index=True)
            else:
                st.info("当前空仓，等待下一个满足策略条件的短线买点。")

        with col_right:
            st.subheader("每日全盘自动运行日志")
            for log in state.get("run_logs", [])[:8]:
                with st.expander(
                    f"📅 {log['date']} | 总资产 ¥{log['total_equity']:,.2f} ({log['return_pct']:+.2f}%) | 扫描 {log['scanned_stocks']} 只",
                    expanded=(log == state["run_logs"][0]),
                ):
                    st.caption(f"执行时间: {log['timestamp']} · 模式: {log['data_mode']}")
                    for act in log["actions"]:
                        st.markdown(f"- {act}")

            st.subheader("历史成交交割单")
            if state["trades"]:
                tr_df = pd.DataFrame(state["trades"])[
                    ["trade_date", "symbol", "name", "side", "price", "quantity", "fee", "realized_pnl", "reason"]
                ].rename(
                    columns={
                        "trade_date": "日期",
                        "symbol": "代码",
                        "name": "名称",
                        "side": "方向",
                        "price": "成交价",
                        "quantity": "股数",
                        "fee": "税费(元)",
                        "realized_pnl": "实现盈亏",
                        "reason": "触发原因",
                    }
                )
                st.dataframe(tr_df, use_container_width=True, hide_index=True, height=320)
            else:
                st.info("暂无成交记录。")

    # Tab 2: K线与买卖点
    with tab_kline:
        c1, c2, c3 = st.columns([1.2, 1.2, 1])
        watch_options = {item["symbol"]: f"{item['symbol']} {item['name']} ({item['sector']})" for item in DEFAULT_WATCHLIST}
        for pos in state["positions"]:
            watch_options.setdefault(pos["symbol"], f"{pos['symbol']} {pos['name']} (持仓)")

        with c1:
            sel_sym = st.selectbox("选择股票标的", list(watch_options.keys()), format_func=lambda x: watch_options[x])
        with c2:
            sel_strat = st.selectbox("叠加策略买卖点", [s.id for s in strategies], format_func=lambda x: strat_map[x].name)
        with c3:
            k_days = st.slider("K线周期（交易日）", 60, 240, 120, step=20)

        fig_k = render_kline_plotly(sel_sym, sel_strat, days=k_days)
        st.plotly_chart(fig_k, use_container_width=True)

    # Tab 3: 多策略信号扫描台
    with tab_signals:
        st.subheader("内置三大 A 股短线量化策略")
        scols = st.columns(3)
        for idx, s in enumerate(strategies):
            with scols[idx]:
                st.markdown(f"#### {s.name}")
                st.caption(f"{s.style} · 持仓周期 {s.holding_period}")
                st.write(s.description)
                with st.expander("查看完整入场/出场规则"):
                    st.markdown("**入场条件：**")
                    for r in s.entry_rules:
                        st.markdown(f"- {r}")
                    st.markdown("**出场与风控：**")
                    for r in s.exit_rules:
                        st.markdown(f"- {r}")

        st.markdown("---")
        f1, f2 = st.columns([1, 1])
        with f1:
            sig_strat = st.selectbox(
                "按策略筛选信号",
                ["ALL"] + [s.id for s in strategies],
                format_func=lambda x: "全部策略" if x == "ALL" else strat_map[x].name,
                key="sig_filter_strat",
            )
        with f2:
            sig_act = st.selectbox("按动作筛选", ["ALL", "BUY", "SELL", "HOLD"])

        sigs = scan_signals(strategy_id=None if sig_strat == "ALL" else sig_strat)
        sig_rows = [
            {
                "代码": s.symbol,
                "名称": s.name,
                "策略": s.strategy_name,
                "信号": s.action,
                "评分": s.score,
                "现价": s.price,
                "建议止损": s.stop_loss,
                "建议止盈": s.take_profit,
                "触发理由": s.reason,
            }
            for s in sigs
            if sig_act == "ALL" or s.action == sig_act
        ]
        st.dataframe(pd.DataFrame(sig_rows), use_container_width=True, hide_index=True, height=440)

    # Tab 4: 三策略历史回测对比
    with tab_backtest:
        b1, b2, b3, b4, b5 = st.columns(5)
        bt_days = b1.selectbox("回测交易日数", [90, 150, 180, 250], index=2)
        bt_cash = b2.number_input("初始资金(元)", min_value=50000, max_value=10000000, value=300000, step=50000)
        bt_sl = b3.number_input("止损(%)", min_value=1.0, max_value=20.0, value=5.0, step=0.5)
        bt_tp = b4.number_input("止盈(%)", min_value=3.0, max_value=50.0, value=12.0, step=1.0)
        bt_maxpos = b5.number_input("最大持股数", min_value=1, max_value=8, value=4, step=1)

        if st.button("🚀 运行三策略横向对比回测（万0.854免5）", type="primary"):
            with st.spinner("正在执行严格 A股 T+1 组合回测..."):
                comp = compare_all_strategies(
                    days=int(bt_days),
                    initial_cash=float(bt_cash),
                    stop_loss_pct=float(bt_sl) / 100.0,
                    take_profit_pct=float(bt_tp) / 100.0,
                    max_positions=int(bt_maxpos),
                )
            st.session_state["bt_compare"] = comp

        comp = st.session_state.get("bt_compare")
        if comp:
            fig_bt = go.Figure()
            colors = {
                "volume_breakout": "#ef4444",
                "ma_pullback": "#38bdf8",
                "rsi_reversion": "#f59e0b",
            }
            for r in comp["results"]:
                ec = pd.DataFrame(r["equity_curve"])
                fig_bt.add_trace(
                    go.Scatter(
                        x=ec["date"],
                        y=ec["return_pct"],
                        mode="lines",
                        name=r["strategy_name"],
                        line=dict(color=colors.get(r["strategy_id"], "#a855f7"), width=2.2),
                    )
                )
            base_ec = pd.DataFrame(comp["results"][0]["equity_curve"])
            fig_bt.add_trace(
                go.Scatter(
                    x=base_ec["date"],
                    y=base_ec["benchmark_pct"],
                    mode="lines",
                    name="等权股票池基准",
                    line=dict(color="#64748b", width=1.6, dash="dash"),
                )
            )
            fig_bt.update_layout(
                title="三策略累计收益率对比 (%)",
                template="plotly_dark",
                paper_bgcolor="#111827",
                plot_bgcolor="#111827",
                height=380,
                margin=dict(l=12, r=12, t=40, b=12),
            )
            st.plotly_chart(fig_bt, use_container_width=True)

            rows = []
            for r in comp["results"]:
                m = r["metrics"]
                rows.append(
                    {
                        "策略名称": r["strategy_name"] + (" 🏆" if r["strategy_id"] == comp["best_strategy_id"] else ""),
                        "期末资产": f"¥{m['final_equity']:,.2f}",
                        "总收益率(%)": m["total_return_pct"],
                        "超额收益(%)": m["excess_return_pct"],
                        "年化收益(%)": m["annual_return_pct"],
                        "最大回撤(%)": -m["max_drawdown_pct"],
                        "夏普比率": m["sharpe_ratio"],
                        "胜率(%)": m["win_rate_pct"],
                        "盈亏比": m["profit_factor"],
                        "平仓笔数": m["closed_trades"],
                    }
                )
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.info("点击上方按钮运行三策略横向对比回测（按当前万0.854免5费率与30万初始资金计算）。")


if __name__ == "__main__":
    main()
