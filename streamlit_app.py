import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
    sync_state_from_github,
)
from app.backtest import compare_all_strategies, run_walk_forward_audit  # noqa: E402
from app.config import (  # noqa: E402
    APP_VERSION,
    COMMISSION_RATE,
    DEFAULT_WATCHLIST,
    GITHUB_REPO,
    INITIAL_CASH,
    MIN_COMMISSION,
    STAMP_TAX_RATE,
    TRANSFER_FEE_RATE,
)
from app.data_provider import market_data  # noqa: E402
from app.meta_strategy import compute_adaptive_strategy_weights  # noqa: E402
from app.notifier import NotifierManager, build_intraday_alert_markdown  # noqa: E402
from app.strategies.registry import (  # noqa: E402
    compute_market_sentiment,
    get_strategy,
    list_strategies,
    scan_resonance_opportunities,
    scan_signals,
)

st.set_page_config(
    page_title=f"A股短线大师量化系统 {APP_VERSION} (30W · 万0.854免5 · 0印花税)",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.0rem; padding-bottom: 2rem; }
    .badge-rule {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        background: rgba(59, 130, 246, 0.14);
        border: 1px solid rgba(59, 130, 246, 0.25);
        color: #93c5fd;
        font-size: 12px;
        margin-right: 6px;
        margin-bottom: 4px;
    }
    .badge-hot {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        background: rgba(239, 68, 68, 0.16);
        border: 1px solid rgba(239, 68, 68, 0.35);
        color: #fca5a5;
        font-size: 12px;
        margin-right: 6px;
        margin-bottom: 4px;
    }
    .ai-box {
        background: linear-gradient(135deg, rgba(17,24,39,0.95), rgba(30,41,59,0.75));
        border: 1px solid #2a3a56;
        border-radius: 12px;
        padding: 14px 18px;
        margin-bottom: 12px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _beijing_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


# ==================== 高速缓存层（确保切换丝滑无卡顿） ====================

@st.cache_data(ttl=300, show_spinner=False)
def cached_kline(symbol: str, strategy_id: str, days: int, mode_key: str, step_key: int):
    meta = market_data.get_stock_meta(symbol)
    df, source = market_data.get_daily_bars(symbol, days=days)
    strat = get_strategy(strategy_id)
    markers = strat.generate_history_markers(symbol, meta["name"], df)
    return meta, df, source, markers


@st.cache_data(ttl=120, show_spinner=False)
def cached_signals_and_sentiment(mode_key: str, step_key: int):
    sentiment = compute_market_sentiment()
    resonance = scan_resonance_opportunities()
    all_sigs = scan_signals()
    return sentiment, resonance, all_sigs


@st.cache_data(ttl=300, show_spinner=False)
def cached_compare_backtest(
    days: int,
    initial_cash: float,
    stop_loss_pct: float,
    take_profit_pct: float,
    max_positions: int,
    slippage_pct: float,
    mode_key: str,
):
    return compare_all_strategies(
        days=days,
        initial_cash=initial_cash,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        max_positions=max_positions,
        slippage_pct=slippage_pct,
    )


@st.cache_data(ttl=300, show_spinner=False)
def cached_walk_forward(
    days: int,
    initial_cash: float,
    stop_loss_pct: float,
    take_profit_pct: float,
    max_positions: int,
    slippage_pct: float,
    mode_key: str,
):
    return run_walk_forward_audit(
        days=days,
        initial_cash=initial_cash,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        max_positions=max_positions,
        slippage_pct=slippage_pct,
    )


@st.cache_data(ttl=300, show_spinner=False)
def cached_adaptive_weights(mode_key: str, step_key: int):
    return compute_adaptive_strategy_weights()


def _init_and_auto_check(auto_post_close: bool) -> dict:
    # 每次新会话首次打开时，自动尝试与 GitHub main 分支最新 data/paper_state.json 对齐
    if not st.session_state.get("github_synced_once"):
        st.session_state["github_synced_once"] = True
        synced, msg = sync_state_from_github(force=False)
        st.session_state["github_sync_msg"] = msg
        if synced:
            st.toast(f"☁️ {msg}", icon="🔄")

    state = load_paper_state()
    bj = _beijing_now()
    today_str = bj.strftime("%Y-%m-%d")
    last_run = state["account"].get("last_run_date", "")

    if auto_post_close and bj.weekday() < 5 and (bj.hour > 15 or (bj.hour == 15 and bj.minute >= 5)):
        if last_run < today_str and not st.session_state.get(f"auto_ran_{today_str}"):
            st.session_state[f"auto_ran_{today_str}"] = True
            with st.spinner("检测到今日已收盘且尚未结算，正在本地沙盒补跑收盘结算..."):
                state = run_daily_auto_session(use_full_market=True)
            st.toast(f"已完成 {today_str} 本地收盘补跑！", icon="✅")
    return state


def render_kline_plotly(symbol: str, strategy_id: str, days: int = 120) -> go.Figure:
    meta, df, _, markers = cached_kline(symbol, strategy_id, days, market_data.mode, market_data.sim_step_count)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.74, 0.26],
    )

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
            name=f"{meta['name']} K线",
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
        height=500,
        margin=dict(l=12, r=12, t=24, b=12),
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
    )
    fig.update_xaxes(type="category", nticks=10)
    return fig


def render_intraday_minute_chart(symbol: str, name: str) -> go.Figure:
    min_df, src = market_data.get_intraday_minute_bars(symbol)
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_heights=[0.72, 0.28],
    )
    fig.add_trace(
        go.Scatter(
            x=min_df["time"],
            y=min_df["price"],
            mode="lines",
            line=dict(color="#ef4444", width=1.8),
            fill="tozeroy",
            fillcolor="rgba(239,68,68,0.10)",
            name="分时现价",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=min_df["time"],
            y=min_df["vwap"],
            mode="lines",
            line=dict(color="#f59e0b", width=1.4, dash="dot"),
            name="分时均价(VWAP)",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=min_df["time"],
            y=min_df["volume"],
            marker_color="rgba(56,189,248,0.45)",
            name="分钟成交量",
        ),
        row=2,
        col=1,
    )
    src_tag = (
        "腾讯财经实时分时"
        if src == "tencent_min"
        else ("AKShare实时分时" if src == "akshare_min" else "拟真分时推演")
    )
    fig.update_layout(
        title=f"{name} ({symbol}) 盘中分时走势 & 均价线 [{src_tag}]",
        template="plotly_dark",
        paper_bgcolor="#111827",
        plot_bgcolor="#111827",
        height=390,
        margin=dict(l=12, r=12, t=38, b=12),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
    )
    fig.update_xaxes(type="category", nticks=9)
    return fig


def _safe_live_price(pos: Dict[str, Any], q: Optional[Dict[str, Any]], is_real_source: bool) -> Tuple[float, float]:
    """
    安全获取持仓盘中价格（双层防脏数据/防仿真污染护盾）：
    1. 若当前盘口为仿真降级 (intraday_sim)，绝不混入随机仿真价，直接锁定持仓真实结算价！
    2. 即便为实时源，若报价偏离基准价超过 ±35%（超出A股单日物理涨跌停极限），自动拦截丢弃。
    """
    base_p = float(pos["last_price"])
    base_day_pct = float(pos.get("day_pct", 0.0))
    if not is_real_source or not q:
        return base_p, base_day_pct
    live_p = float(q.get("price", 0) or 0)
    if live_p <= 0 or (base_p > 0 and abs(live_p / base_p - 1.0) > 0.35):
        return base_p, base_day_pct
    return live_p, float(q.get("pct_change", base_day_pct))


def _build_position_alerts(
    positions: List[Dict[str, Any]],
    quote_map: Dict[str, Dict[str, Any]],
    is_real_source: bool = True,
) -> List[str]:
    alerts: List[str] = []
    for pos in positions:
        sym = pos["symbol"]
        price, _ = _safe_live_price(pos, quote_map.get(sym), is_real_source)
        sl = pos.get("stop_loss")
        tp = pos.get("take_profit")
        if sl and price <= float(sl) * 1.012:
            alerts.append(f"⚠️ **{pos['name']}({sym})** 现价 `¥{price:.2f}` 已逼近/触及止损线 `¥{sl:.2f}`，注意严格执行止损！")
        elif tp and price >= float(tp) * 0.985:
            alerts.append(f"🎯 **{pos['name']}({sym})** 现价 `¥{price:.2f}` 已接近/达到止盈目标 `¥{tp:.2f}`，可分批锁定利润！")
    return alerts


def main() -> None:
    strategies = list_strategies()
    strat_map = {s.id: s for s in strategies}

    # ==================== 侧边栏 ====================
    with st.sidebar:
        st.title("⚙️ 智能模拟盘控制台")
        prefer_live = st.toggle("优先 AKShare 实时A股行情", value=True)
        if market_data.prefer_live != prefer_live:
            market_data.set_mode(prefer_live=prefer_live)
            st.cache_data.clear()

        auto_post_close = st.toggle(
            "盘后本地沙盒自动补跑（云端建议保持关闭，以GitHub Actions为准）",
            value=False,
        )
        refresh_sec = st.selectbox(
            "盘中看板自动刷新频率",
            options=[0, 30, 60],
            index=1,
            format_func=lambda x: "手动刷新" if x == 0 else f"每 {x} 秒局部无闪烁刷新",
        )

        st.markdown("---")
        st.subheader("☁️ GitHub 数据同步")
        if st.button("☁️ 强制从 GitHub 同步最新数据", use_container_width=True):
            with st.spinner("正在拉取 GitHub main 分支最新模拟盘状态..."):
                synced, msg = sync_state_from_github(force=True)
                st.cache_data.clear()
            st.session_state["github_sync_msg"] = msg
            if synced:
                st.toast(msg, icon="✅")
                st.rerun()
            else:
                st.warning(msg)
        if st.session_state.get("github_sync_msg"):
            st.caption(f"同步状态：{st.session_state['github_sync_msg']}")

        st.markdown("---")
        st.subheader(f"🤖 {len(strategies)}策略大师级沙盒调仓")
        strat_choice = st.selectbox(
            "自动调仓模式",
            options=["ALL"] + [s.id for s in strategies],
            format_func=lambda x: f"🔥 {len(strategies)}策略共振 + RPS + 情绪周期（推荐）" if x == "ALL" else strat_map[x].name,
        )
        use_full_market = st.checkbox("启用全盘活跃股扫描 (AKShare)", value=True)

        c_run, c_next = st.columns(2)
        with c_run:
            if st.button("▶ 立即跑今日", use_container_width=True, type="primary"):
                with st.spinner(f"正在扫描全盘{len(strategies)}大策略并执行智能调仓..."):
                    run_daily_auto_session(
                        strategy_id=None if strat_choice == "ALL" else strat_choice,
                        use_full_market=use_full_market,
                        advance_if_same_day=False,
                    )
                    st.cache_data.clear()
                st.toast("今日模拟盘调仓完成（沙盒预览，云端权威持久化由 GitHub Actions 自动提交）", icon="✅")
                st.rerun()
        with c_next:
            if st.button("⏩ 推演次日(T+1)", use_container_width=True):
                with st.spinner("推进下一模拟交易日并解冻T+1..."):
                    run_daily_auto_session(
                        strategy_id=None if strat_choice == "ALL" else strat_choice,
                        use_full_market=False,
                        advance_if_same_day=True,
                    )
                    st.cache_data.clear()
                st.toast("已推进下一交易日并解冻 T+1！", icon="⏩")
                st.rerun()

        if st.button("🔄 重置为 30万初始资金", use_container_width=True):
            reset_auto_paper_state(INITIAL_CASH)
            st.cache_data.clear()
            st.toast("模拟盘已重置为 ¥300,000", icon="🔄")
            st.rerun()

        st.markdown("---")
        st.caption(
            f"**{APP_VERSION} 大师级交易与风控标准**\n\n"
            f"- 权威仓库：`{GITHUB_REPO}`\n"
            f"- 初始资金：`¥{INITIAL_CASH:,.0f}`\n"
            f"- 佣金率：`万{COMMISSION_RATE * 10000:.3f}`（**免5**，最低 `¥{MIN_COMMISSION:.0f}`）\n"
            f"- 过户费：`万{TRANSFER_FEE_RATE * 10000:.1f}` | 卖出印花税：**`0`**\n"
            f"- 仓位管理：`ATR风险平价` + `左侧双段阶梯建仓(12%首仓 + 回调缩量补12%二仓)`\n"
            f"- 五维出场：`ATR止损` + `灵敏追踪止盈(+3.2%保本/+5.2%回撤2.2%)` + `逆向拥挤派发止盈` + `4日横盘时间止损`\n"
            f"- 标的矩阵：`36主线龙头 + 6核心ETF + 12高弹性打板基因股`（共 {len(DEFAULT_WATCHLIST)} 只）\n"
            f"- 方案A仓位：`75%逆向稳健底盘(≤3只)` + `25%独立尾盘隔夜打板仓(1只，次日必清)`\n"
            f"- 云端定时：`GitHub Actions` 每个交易日 **10:30 / 14:35 / 15:15(仅结算)** + **盘中5分钟零依赖风控哨兵**"
        )

    state = _init_and_auto_check(auto_post_close=auto_post_close)
    acc = state["account"]

    # 首屏秒开优化：优先直接读取 GitHub Actions 已算好的 sentiment / resonance（0.01s 秒开），
    # 避免每次打开网页时同步阻塞拉取 36 只日K线与东财接口导致 20 秒白屏！
    if state.get("sentiment") and not st.session_state.get("force_live_scan"):
        sentiment = state["sentiment"]
        resonance_ops = state.get("resonance_opportunities", [])
        all_signals_raw = state.get("latest_signals", [])
        all_signals = all_signals_raw
    else:
        sentiment, resonance_ops, all_signals_obj = cached_signals_and_sentiment(
            market_data.mode, market_data.sim_step_count
        )
        all_signals = [s.model_dump() for s in all_signals_obj]
        st.session_state["force_live_scan"] = False

    # ==================== 顶部概览与养家全市场情绪周期面板 ====================
    st.title(f"📈 A股短线大师量化系统 {APP_VERSION}")
    st.markdown(
        f'<div>'
        f'<span class="badge-rule">初始资金 ¥{acc["initial_cash"]:,.0f}</span>'
        f'<span class="badge-rule">万0.854免5 · 0印花税</span>'
        f'<span class="badge-hot">{len(strategies)}大逆向微结构策略(贝塔错杀/主力成本底/砸盘衰竭 + 25%打板仓)</span>'
        f'<span class="badge-rule">{len(DEFAULT_WATCHLIST)}只全池(36龙头+6ETF+12高弹性) · 左侧双段建仓 · 逆向派发止盈</span>'
        f'<span class="badge-hot">📱 盘中预警 + 15:15战报自动推送</span>'
        f'<span class="badge-rule">最近结算: {acc.get("last_run_date") or "--"}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    hot_sectors_list = sentiment.get("hot_sectors", [])[:5]
    hot_sectors_html = (
        "".join(
            f"<span class='badge-hot'>🚀 {sec['name']} {sec['pct_change']:+.2f}%</span>"
            for sec in hot_sectors_list
        )
        if hot_sectors_list
        else "<span class='badge-rule'>板块数据更新中...</span>"
    )
    prem = sentiment.get("prev_zt_premium_pct", 0.0)
    prem_color = "#ef4444" if prem >= 0 else "#22c55e"
    regime_src = "AKShare全市场实时" if sentiment.get("source") == "akshare_full_market" else "多维广度情绪模型"

    regime_html = (
        f'<div class="ai-box">'
        f'<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px;align-items:center;">'
        f'<div>'
        f'<span style="font-size:12px;color:#94a3b8;">🧠 养家全市场情绪周期中枢 [{regime_src}]</span>'
        f'<div style="font-size:19px;font-weight:700;color:#f8fafc;margin-top:2px;">'
        f'{sentiment["temperature"]} 分 · {sentiment["phase_name"]}'
        f'</div>'
        f'</div>'
        f'<div style="font-size:12px;color:#cbd5e1;display:flex;flex-wrap:wrap;gap:14px;">'
        f'<span>涨停 <b style="color:#ef4444;">{sentiment["limit_up_count"]}</b> / 跌停 <b style="color:#22c55e;">{sentiment["limit_down_count"]}</b></span>'
        f'<span>封板率 <b>{sentiment["seal_rate_pct"]}%</b></span>'
        f'<span>最高连板 <b style="color:#f59e0b;">{sentiment["max_board"]}板</b></span>'
        f'<span>昨涨停溢价 <b style="color:{prem_color};">{prem:+.2f}%</b></span>'
        f'<span>建议仓位上限 <b>{sentiment["suggested_position_cap_pct"]}%</b> (≤{sentiment["suggested_max_positions"]}只)</span>'
        f'</div>'
        f'</div>'
        f'<div style="margin-top:8px;font-size:12px;color:#93c5fd;">💡 周期操盘指令：{sentiment["advice"]}</div>'
        f'<div style="margin-top:8px;">'
        f'<span style="font-size:12px;color:#94a3b8;margin-right:6px;">今日主线板块 Top 5：</span>'
        f'{hot_sectors_html}'
        f'</div>'
        f'</div>'
    )
    st.markdown(regime_html, unsafe_allow_html=True)

    # 账户核心 KPI
    k1, k2, k3, k4, k5 = st.columns(5)
    pnl = float(acc.get("total_pnl", 0.0))
    ret_pct = float(acc.get("total_return_pct", 0.0))
    k1.metric("总资产 (CNY)", f"¥{acc['total_equity']:,.2f}", f"{ret_pct:+.2f}%")
    k2.metric("可用资金", f"¥{acc['cash']:,.2f}")
    k3.metric("持仓市值", f"¥{acc['market_value']:,.2f}", f"仓位 {acc.get('position_ratio_pct', 0):.1f}%")
    k4.metric("累计总盈亏", f"¥{pnl:+,.2f}")
    k5.metric("持仓 / 共振买点", f"{len(state['positions'])} 只 / {sum(1 for r in resonance_ops if r['is_resonance'])} 个共振")

    tab_intraday, tab_paper, tab_evolve, tab_signals, tab_kline, tab_backtest, tab_notify = st.tabs(
        [
            "🔴 盘中实时变化",
            "📊 自动模拟盘实况",
            "🧬 策略进化 & AI复盘",
            f"🔥 {len(strategies)}策略共振 + RPS",
            "🕯️ K线与买卖点",
            "🏆 滑点回测 & 防过拟合",
            "📱 手机推送中心",
        ]
    )

    # ==================== Tab 1: 盘中实时变化（局部自动刷新，丝滑不卡顿） ====================
    with tab_intraday:
        run_every_val: Optional[int] = refresh_sec if refresh_sec > 0 else None

        @st.fragment(run_every=run_every_val)
        def intraday_live_fragment() -> None:
            watch_syms = [w["symbol"] for w in DEFAULT_WATCHLIST]
            for p in state["positions"]:
                if p["symbol"] not in watch_syms:
                    watch_syms.append(p["symbol"])

            snap = market_data.get_intraday_quotes(watch_syms)
            quotes = snap["quotes"]
            quote_map = {q["symbol"]: q for q in quotes}

            h1, h2 = st.columns([3, 1])
            is_real_quote = snap["source"] in ("tencent_realtime", "sina_realtime", "akshare_realtime")
            with h1:
                status_txt = "🟢 A股交易时段实时推送中" if snap["is_trading_time"] else "🌙 当前非交易时段（显示最新盘口）"
                src_txt = (
                    "腾讯财经实时盘口"
                    if snap["source"] == "tencent_realtime"
                    else (
                        "新浪财经实时盘口"
                        if snap["source"] == "sina_realtime"
                        else ("AKShare实时盘口" if snap["source"] == "akshare_realtime" else "离线保护模式(未混入仿真价)")
                    )
                )
                st.caption(f"{status_txt} | 数据源: **{src_txt}** | 更新时间: `{snap['timestamp']}`")
            with h2:
                if st.button("🔄 立即刷新盘口", use_container_width=True):
                    st.rerun(scope="fragment")

            if not is_real_quote:
                st.warning("⚠️ 当前云端节点实时盘口暂不可用，持仓估值与风控预警已自动锁定为最新真实结算价（严禁混入随机仿真价）。")

            # 智能持仓盘中预警
            alerts = _build_position_alerts(state["positions"], quote_map, is_real_source=is_real_quote)
            for al in alerts:
                st.warning(al)

            # 实时持仓盘中浮盈估算
            if state["positions"]:
                live_mv = 0.0
                live_rows = []
                for pos in state["positions"]:
                    live_p, day_pct = _safe_live_price(pos, quote_map.get(pos["symbol"]), is_real_quote)
                    qty = int(pos["total_qty"])
                    mv = round(qty * live_p, 2)
                    live_pnl = round(mv - qty * float(pos["avg_cost"]), 2)
                    live_pnl_pct = round((live_pnl / (qty * float(pos["avg_cost"]))) * 100.0, 2) if qty > 0 else 0.0
                    live_mv += mv
                    live_rows.append(
                        {
                            "代码": pos["symbol"],
                            "名称": pos["name"],
                            "持仓/可卖": f"{qty} / {pos['available_qty']}",
                            "成本价": round(float(pos["avg_cost"]), 2),
                            "盘中现价": live_p,
                            "今日涨跌(%)": day_pct,
                            "盘中浮盈(元)": live_pnl,
                            "累计盈亏(%)": live_pnl_pct,
                            "止损/止盈": f"{pos.get('stop_loss', '-')} / {pos.get('take_profit', '-')}",
                        }
                    )
                live_equity = round(float(acc["cash"]) + live_mv, 2)
                live_ret = round((live_equity / float(acc["initial_cash"]) - 1.0) * 100.0, 2)
                st.info(
                    f"📡 **盘中实时估算总资产**：`¥{live_equity:,.2f}`（较 30万初始资金 `{live_ret:+.2f}%`）"
                )
                st.dataframe(pd.DataFrame(live_rows), use_container_width=True, hide_index=True)

            # 左侧盘中分时图 + 右侧热门股实时异动排行
            col_min, col_board = st.columns([1.35, 1.0])
            with col_min:
                sel_options = {q["symbol"]: f"{q['symbol']} {q['name']} ({q['pct_change']:+.2f}%)" for q in quotes}
                default_sym = state["positions"][0]["symbol"] if state["positions"] else quotes[0]["symbol"]
                pick_sym = st.selectbox(
                    "查看盘中 1 分钟分时线与均价线 (VWAP)",
                    list(sel_options.keys()),
                    index=list(sel_options.keys()).index(default_sym) if default_sym in sel_options else 0,
                    format_func=lambda x: sel_options[x],
                    key="intraday_pick_sym",
                )
                fig_min = render_intraday_minute_chart(pick_sym, quote_map[pick_sym]["name"])
                st.plotly_chart(fig_min, use_container_width=True)

            with col_board:
                st.markdown("**🔥 观察池实时涨跌幅 & 量比监控**")
                q_df = pd.DataFrame(quotes).sort_values(by="pct_change", ascending=False)[
                    ["symbol", "name", "price", "pct_change", "vol_ratio", "turnover_pct", "amount_yi"]
                ].rename(
                    columns={
                        "symbol": "代码",
                        "name": "名称",
                        "price": "现价",
                        "pct_change": "涨跌(%)",
                        "vol_ratio": "量比",
                        "turnover_pct": "换手(%)",
                        "amount_yi": "成交(亿)",
                    }
                )
                st.dataframe(q_df, use_container_width=True, hide_index=True, height=390)

        intraday_live_fragment()

    # ==================== Tab 2: 每日自动模拟盘实况 ====================
    with tab_paper:
        col_left, col_right = st.columns([1.35, 1.0])
        with col_left:
            st.subheader("30万模拟盘账户净值走势")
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
                    height=290,
                    margin=dict(l=12, r=12, t=20, b=12),
                )
                st.plotly_chart(fig_eq, use_container_width=True)

            st.subheader("当前持仓明细（ATR止损 / 移动追踪止盈 / 持有天数）")
            if state["positions"]:
                pos_df = pd.DataFrame(
                    [
                        {
                            "代码": p["symbol"],
                            "名称": p["name"],
                            "持仓/可卖": f"{p['total_qty']} / {p['available_qty']}",
                            "建仓阶段": f"{p.get('scale_stage', 2)}/2仓",
                            "持有天数": f"{p.get('holding_days', 0)}天",
                            "成本": round(float(p["avg_cost"]), 2),
                            "最新价": p["last_price"],
                            "最高价": p.get("highest_price", p["last_price"]),
                            "浮盈(元)": p["unrealized_pnl"],
                            "收益(%)": p["pnl_pct"],
                            "动态止损线": p.get("stop_loss", "-"),
                            "风控状态": p.get("risk_stage", "正常风控"),
                            "来源策略": p.get("strategy_name", ""),
                        }
                        for p in state["positions"]
                    ]
                )
                st.dataframe(pos_df, use_container_width=True, hide_index=True)
            else:
                st.info("当前空仓，等待下一个高评分共振买点。")

        with col_right:
            st.subheader("每日自动巡航运行日志")
            for log in state.get("run_logs", [])[:8]:
                with st.expander(
                    f"📅 {log['date']} | 总资产 ¥{log['total_equity']:,.2f} ({log['return_pct']:+.2f}%) | 扫描 {log['scanned_stocks']} 只",
                    expanded=(log == state["run_logs"][0]),
                ):
                    st.caption(f"执行时间: {log['timestamp']} · 数据源: {log['data_mode']}")
                    for act in log["actions"]:
                        st.markdown(f"- {act}")

            st.subheader("历史交割单（万0.854免5 · 0印花税）")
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
                        "fee": "税费",
                        "realized_pnl": "实现盈亏",
                        "reason": "触发原因",
                    }
                )
                st.dataframe(tr_df, use_container_width=True, hide_index=True, height=300)
            else:
                st.info("暂无成交记录。")

    # ==================== Tab 3: 策略自适应进化 & 每日盘后 AI 复盘战报 ====================
    with tab_evolve:
        st.subheader(f"🧬 {len(strategies)} 大短线策略自适应权重 & 连亏熔断监控台")
        st.caption(
            "系统每日自动根据各策略近 65 日真实滑点滚动表现与模拟盘连亏情况，动态分配权重（强势加权最高 1.45x，连亏≥3笔且走弱自动熔断休眠 0.0x）。"
        )
        sw_map = state.get("strategy_weights") or cached_adaptive_weights(
            market_data.mode, market_data.sim_step_count
        )
        sw_list = sorted(sw_map.values(), key=lambda x: (-x["weight"], -x["recent_return_pct"]))

        col_wchart, col_wtable = st.columns([1.0, 1.45])
        with col_wchart:
            bar_colors = [
                "#64748b" if item["is_fused"] else ("#ef4444" if item["weight"] > 1.1 else ("#f59e0b" if item["weight"] < 0.9 else "#38bdf8"))
                for item in sw_list
            ]
            fig_w = go.Figure(
                go.Bar(
                    x=[item["weight"] for item in sw_list],
                    y=[item["strategy_name"] for item in sw_list],
                    orientation="h",
                    marker_color=bar_colors,
                    text=[f"{item['weight']:.2f}x" for item in sw_list],
                    textposition="outside",
                )
            )
            fig_w.add_vline(x=1.0, line_dash="dash", line_color="#94a3b8")
            fig_w.update_layout(
                title="策略动态权重分布 (基准=1.0x)",
                template="plotly_dark",
                paper_bgcolor="#111827",
                plot_bgcolor="#111827",
                height=320,
                margin=dict(l=12, r=32, t=38, b=12),
                xaxis=dict(range=[0, 1.65]),
                yaxis=dict(autorange="reversed"),
            )
            st.plotly_chart(fig_w, use_container_width=True)

        with col_wtable:
            sw_df = pd.DataFrame(
                [
                    {
                        "策略": item["strategy_name"],
                        "进化状态": item["status"],
                        "动态权重": f"{item['weight']:.2f}x",
                        "近65日收益(%)": item["recent_return_pct"],
                        "胜率(%)": item["win_rate_pct"],
                        "盈亏比": item["profit_factor"],
                        "尾部连亏": f"{item['consec_losses']}笔",
                        "诊断说明": item["note"],
                    }
                    for item in sw_list
                ]
            )
            st.dataframe(sw_df, use_container_width=True, hide_index=True, height=320)

        st.markdown("---")
        st.subheader("📋 每日盘后 AI 复盘战报")
        reviews = state.get("daily_reviews", [])
        if reviews:
            rev_options = {i: r["headline"] for i, r in enumerate(reviews)}
            sel_rev_idx = st.selectbox(
                "选择历史复盘战报",
                list(rev_options.keys()),
                format_func=lambda idx: rev_options[idx],
            )
            active_rev = reviews[sel_rev_idx]
            st.markdown(active_rev["markdown"])
            with st.expander("📎 展开 Markdown 原文（一键复制分享）"):
                st.code(active_rev["markdown"], language="markdown")
        else:
            st.info("暂无复盘战报，请点击左侧“▶ 立即跑今日”生成首份 AI 复盘战报。")

    # ==================== Tab 4: 策略共振 + RPS + 主线板块选股台 ====================
    with tab_signals:
        sh1, sh2 = st.columns([3, 1])
        with sh1:
            st.subheader(f"🔥 {APP_VERSION} 智能大师选股雷达（{len(strategies)}策略共振 + 欧奈尔RPS + 主线板块）")
        with sh2:
            if st.button(f"🔄 实时重扫{len(DEFAULT_WATCHLIST)}只全池", use_container_width=True):
                st.cache_data.clear()
                st.session_state["force_live_scan"] = True
                st.rerun()
        if resonance_ops:
            res_df = pd.DataFrame(
                [
                    {
                        "共振与主线标签": r.get("tags", "⭐单策略买点"),
                        "代码": r["symbol"],
                        "名称": r["name"],
                        "板块": r.get("sector", ""),
                        "综合评分": r["composite_score"],
                        "RPS20": r.get("rps20", 50.0),
                        "20日涨幅(%)": r.get("ret20_pct", 0.0),
                        "现价": r["price"],
                        "触发策略组合": " + ".join(r["strategies"]),
                        "ATR止损参考": r["stop_loss"],
                        "共振逻辑": r["reason"],
                    }
                    for r in resonance_ops
                ]
            )
            st.dataframe(res_df, use_container_width=True, hide_index=True)
        else:
            st.info("当前观察池暂无触发 BUY 的标的，可等待下一个交易日或切换策略查看。")

        st.markdown("---")
        st.subheader(f"内置 {len(strategies)} 大 A 股短线量化策略说明书")
        for row_idx in range(0, len(strategies), 3):
            cols = st.columns(3)
            for j, s in enumerate(strategies[row_idx : row_idx + 3]):
                with cols[j]:
                    st.markdown(f"#### {s.name}")
                    st.caption(f"{s.style} · 周期 {s.holding_period}")
                    st.write(s.description)
                    with st.expander("查看入场与出场规则"):
                        st.markdown("**入场条件：**")
                        for r in s.entry_rules:
                            st.markdown(f"- {r}")
                        st.markdown("**出场与风控：**")
                        for r in s.exit_rules:
                            st.markdown(f"- {r}")

        st.markdown("---")
        f1, f2 = st.columns(2)
        with f1:
            sig_strat = st.selectbox(
                "按策略筛选全部信号",
                ["ALL"] + [s.id for s in strategies],
                format_func=lambda x: f"全部 {len(strategies)} 个策略" if x == "ALL" else strat_map[x].name,
                key="sig_filter_strat",
            )
        with f2:
            sig_act = st.selectbox("按动作筛选", ["ALL", "BUY", "SELL", "HOLD"])

        sig_rows = [
            {
                "代码": s["symbol"],
                "名称": s["name"],
                "策略": s["strategy_name"],
                "信号": s["action"],
                "评分": s["score"],
                "现价": s["price"],
                "止损": s.get("stop_loss"),
                "止盈": s.get("take_profit"),
                "触发理由": s["reason"],
            }
            for s in all_signals
            if (sig_strat == "ALL" or s["strategy_id"] == sig_strat)
            and (sig_act == "ALL" or s["action"] == sig_act)
        ]
        st.dataframe(pd.DataFrame(sig_rows), use_container_width=True, hide_index=True, height=380)

    # ==================== Tab 4: K线与买卖点（局部碎片，切换秒开） ====================
    with tab_kline:
        @st.fragment
        def kline_explorer_fragment() -> None:
            c1, c2, c3 = st.columns([1.2, 1.2, 1])
            watch_options = {
                item["symbol"]: f"{item['symbol']} {item['name']} ({item['sector']})"
                for item in DEFAULT_WATCHLIST
            }
            for pos in state["positions"]:
                watch_options.setdefault(pos["symbol"], f"{pos['symbol']} {pos['name']} (当前持仓)")

            with c1:
                sel_sym = st.selectbox(
                    "选择股票标的",
                    list(watch_options.keys()),
                    format_func=lambda x: watch_options[x],
                )
            with c2:
                sel_strat = st.selectbox(
                    "叠加策略买卖点",
                    [s.id for s in strategies],
                    format_func=lambda x: strat_map[x].name,
                )
            with c3:
                k_days = st.slider("K线周期（交易日）", 60, 240, 120, step=20)

            fig_k = render_kline_plotly(sel_sym, sel_strat, days=k_days)
            st.plotly_chart(fig_k, use_container_width=True)

        kline_explorer_fragment()

    # ==================== Tab 6: 多策略历史回测 & Walk-Forward 防过拟合体检 ====================
    with tab_backtest:
        b1, b2, b3, b4, b5, b6 = st.columns(6)
        bt_days = b1.selectbox("回测交易日数", [90, 150, 180, 250], index=2)
        bt_cash = b2.number_input("初始资金(元)", min_value=50000, max_value=10000000, value=300000, step=50000)
        bt_sl = b3.number_input("参考止损(%)", min_value=1.0, max_value=20.0, value=5.0, step=0.5)
        bt_tp = b4.number_input("参考止盈(%)", min_value=3.0, max_value=50.0, value=12.0, step=1.0)
        bt_maxpos = b5.number_input("最大持股数", min_value=1, max_value=8, value=4, step=1)
        bt_slip = b6.number_input("双边滑点(%)", min_value=0.0, max_value=1.0, value=0.15, step=0.05)

        btn_c1, btn_c2 = st.columns(2)
        with btn_c1:
            if st.button(f"🚀 运行 {len(strategies)} 策略真实滑点回测对比", type="primary", use_container_width=True):
                with st.spinner(f"正在执行 {len(strategies)} 大逆向短线策略五维风控 + 真实滑点回测..."):
                    comp = cached_compare_backtest(
                        int(bt_days),
                        float(bt_cash),
                        float(bt_sl) / 100.0,
                        float(bt_tp) / 100.0,
                        int(bt_maxpos),
                        float(bt_slip) / 100.0,
                        market_data.mode,
                    )
                st.session_state["bt_compare"] = comp
        with btn_c2:
            if st.button("🔬 运行样本外 Walk-Forward 防过拟合体检", use_container_width=True):
                with st.spinner("正在切分前60%样本内 / 后40%样本外，逐一进行防过拟合体检..."):
                    wf = cached_walk_forward(
                        int(bt_days),
                        float(bt_cash),
                        float(bt_sl) / 100.0,
                        float(bt_tp) / 100.0,
                        int(bt_maxpos),
                        float(bt_slip) / 100.0,
                        market_data.mode,
                    )
                st.session_state["bt_walk_forward"] = wf

        wf_data = st.session_state.get("bt_walk_forward")
        if wf_data:
            st.subheader("🔬 样本外 Walk-Forward 防过拟合体检报告（杜绝纸面富贵）")
            st.caption(
                f"样本内区间：`{wf_data[0]['is_period']}` | 样本外验证区间：`{wf_data[0]['oos_period']}` | 双边滑点：`{bt_slip:.2f}%`"
            )
            wf_df = pd.DataFrame(
                [
                    {
                        "策略名称": r["strategy_name"],
                        "稳健性评级": r["grade"],
                        "样本内收益(%)": r["is_return_pct"],
                        "样本外收益(%)": r["oos_return_pct"],
                        "样本外超额(%)": r["oos_excess_pct"],
                        "样本外胜率(%)": r["oos_win_rate_pct"],
                        "样本外最大回撤(%)": -r["oos_max_dd_pct"],
                        "样本外夏普": r["oos_sharpe"],
                        "最大连亏": f"{r['max_consec_losses']}笔",
                    }
                    for r in wf_data
                ]
            )
            st.dataframe(wf_df, use_container_width=True, hide_index=True)
            st.markdown("---")

        comp = st.session_state.get("bt_compare")
        if comp:
            fig_bt = go.Figure()
            colors = {
                "beta_mispricing": "#ef4444",
                "pillar_origin_dip": "#10b981",
                "quant_dump_exhaust": "#38bdf8",
                "rsi_reversion": "#f59e0b",
                "wyckoff_spring": "#22d3ee",
                "overnight_limit_gene": "#ff2d55",
            }
            for r in comp["results"]:
                ec = pd.DataFrame(r["equity_curve"])
                fig_bt.add_trace(
                    go.Scatter(
                        x=ec["date"],
                        y=ec["return_pct"],
                        mode="lines",
                        name=r["strategy_name"],
                        line=dict(color=colors.get(r["strategy_id"], "#ffffff"), width=2.0),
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
                title=f"{len(strategies)}大逆向短线策略累计收益率横向PK (含双边滑点 {comp.get('slippage_pct', 0.15)}%)",
                template="plotly_dark",
                paper_bgcolor="#111827",
                plot_bgcolor="#111827",
                height=390,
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
                        "最大连亏": f"{m.get('max_consec_losses', 0)}笔",
                        "平仓笔数": m["closed_trades"],
                    }
                )
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        elif not wf_data:
            st.info(f"点击上方按钮运行 {len(strategies)} 策略真实滑点回测对比，或执行样本外 Walk-Forward 防过拟合体检。")

    # ==================== Tab 7: 手机端全渠道实时推送中心 ====================
    with tab_notify:
        st.subheader(f"📱 {APP_VERSION} 手机端全渠道实时推送中心")
        st.caption(
            "支持 **Server酱(个人微信) / 企业微信 / 飞书 / 钉钉 / Telegram** 五大免费渠道。"
            "配置到 GitHub Secrets 后，每个交易日 **10:30（早盘预警）/ 14:35（尾盘调仓）/ 15:15（盘后AI复盘战报）** 自动发到你手机！"
        )

        # 读取 Streamlit Secrets 或环境变量中已配置的渠道
        secret_overrides: Dict[str, str] = {}
        for k in (
            "WECHAT_WORK_WEBHOOK",
            "SERVERCHAN_SENDKEY",
            "FEISHU_WEBHOOK",
            "DINGTALK_WEBHOOK",
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID",
        ):
            try:
                if k in st.secrets:
                    secret_overrides[k] = str(st.secrets[k])
            except Exception:
                pass

        base_notifier = NotifierManager(overrides=secret_overrides)
        active_channels = base_notifier.configured_channels()

        if active_channels:
            st.success(f"✅ 当前云端/本地环境已激活推送渠道：**{' / '.join(active_channels)}**")
        else:
            st.info("💡 当前尚未在环境变量 / Streamlit Secrets 中配置推送密钥，可在下方临时填入任意一个渠道立即测试！")

        col_cfg, col_guide = st.columns([1.2, 1.0])
        with col_cfg:
            st.markdown("#### 🔧 在线一键测试推送（临时填写，不落盘保存）")
            in_sc = st.text_input("Server酱 SendKey（个人微信最简推荐）", type="password", placeholder="SCTxxxxxxxxxxxxxxxx")
            in_wx = st.text_input("企业微信机器人 Webhook", type="password", placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...")
            in_fs = st.text_input("飞书机器人 Webhook", type="password", placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/...")
            in_dd = st.text_input("钉钉机器人 Webhook", type="password", placeholder="https://oapi.dingtalk.com/robot/send?access_token=...")
            c_tg1, c_tg2 = st.columns(2)
            in_tg_tok = c_tg1.text_input("Telegram Bot Token", type="password", placeholder="123456:ABC...")
            in_tg_cid = c_tg2.text_input("Telegram Chat ID", placeholder="例如 987654321")

            merged_overrides = dict(secret_overrides)
            for k, v in [
                ("SERVERCHAN_SENDKEY", in_sc),
                ("WECHAT_WORK_WEBHOOK", in_wx),
                ("FEISHU_WEBHOOK", in_fs),
                ("DINGTALK_WEBHOOK", in_dd),
                ("TELEGRAM_BOT_TOKEN", in_tg_tok),
                ("TELEGRAM_CHAT_ID", in_tg_cid),
            ]:
                if v and v.strip():
                    merged_overrides[k] = v.strip()

            b_p1, b_p2 = st.columns(2)
            with b_p1:
                if st.button("📨 发送今日AI复盘战报到手机", type="primary", use_container_width=True):
                    nm = NotifierManager(overrides=merged_overrides)
                    if not nm.configured_channels():
                        st.error("请先在上方填写至少一个推送密钥/Webhook！")
                    else:
                        reviews = state.get("daily_reviews", [])
                        body = reviews[0]["markdown"] if reviews else f"暂无复盘战报，这是一条来自 {APP_VERSION} 的连通性测试消息。"
                        title = f"📈 A股短线盘后复盘 | {acc.get('last_run_date', '')} ({acc.get('total_return_pct', 0):+.2f}%)"
                        res = nm.send_markdown(title, body)
                        if res["success_count"] > 0:
                            st.success(f"推送成功 ({res['success_count']}/{res['sent_count']})！请查看你的手机。")
                        else:
                            st.error(f"推送失败：{res['results']}")
            with b_p2:
                if st.button("🚨 发送当前盘中预警/共振雷达", use_container_width=True):
                    nm = NotifierManager(overrides=merged_overrides)
                    if not nm.configured_channels():
                        st.error("请先在上方填写至少一个推送密钥/Webhook！")
                    else:
                        alert_md = build_intraday_alert_markdown(state, session_label="手动即时预警") or (
                            f"当前情绪温度 `{sentiment['temperature']}分 ({sentiment['phase_name']})`，"
                            f"30万模拟盘总资产 `¥{acc['total_equity']:,.2f}`，暂无止损告警。"
                        )
                        res = nm.send_markdown("🚨 A股短线即时盘中预警", alert_md)
                        if res["success_count"] > 0:
                            st.success(f"预警推送成功 ({res['success_count']}/{res['sent_count']})！")
                        else:
                            st.error(f"推送失败：{res['results']}")

        with col_guide:
            st.markdown("#### 📖 30秒开启 GitHub 每日全自动手机推送")
            st.markdown(
                """
                1. 打开你的 GitHub 仓库 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**。
                2. 按你常用的手机软件，**任选以下 1 个密钥** 添加即可：
                   - **个人微信（最推荐）**：去 [sct.ftqq.com](https://sct.ftqq.com/) 微信扫码拿 SendKey，Secret 名称填 `SERVERCHAN_SENDKEY`。
                   - **企业微信（微信直收）**：建群加机器人拿 Webhook，名称填 `WECHAT_WORK_WEBHOOK`。
                   - **飞书**：群设置添加自定义机器人，名称填 `FEISHU_WEBHOOK`。
                   - **钉钉**：群设置添加自定义机器人（关键词填 `A股`），名称填 `DINGTALK_WEBHOOK`。
                   - **Telegram**：添加 `TELEGRAM_BOT_TOKEN` 和 `TELEGRAM_CHAT_ID`。
                3. 保存后，进入仓库 **Actions** → **Daily A-Share Auto Paper Trading** → 点击 **Run workflow** 即可立即在手机上收到首份战报！
                """
            )


if __name__ == "__main__":
    main()
