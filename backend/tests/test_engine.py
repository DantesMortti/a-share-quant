import pytest
from fastapi.testclient import TestClient

from app.backtest import calc_trade_fee, compare_all_strategies, run_backtest
from app.data_provider import market_data
from app.main import app
from app.paper_trading import paper_engine
from app.strategies.registry import scan_signals


@pytest.fixture(autouse=True)
def force_simulation_mode():
    """测试环境使用离线仿真模式，保证执行快速且确定。"""
    market_data.set_mode(prefer_live=False)
    paper_engine.reset_account(300_000.0)
    yield
    paper_engine.reset_account(300_000.0)


def test_a_share_fee_calculation():
    # 万0.854免5 + 过户费万0.1，无印花税：1万元买入 = 0.95 元
    buy_fee = calc_trade_fee("BUY", 10_000.0)
    assert buy_fee == pytest.approx(0.95, abs=0.01)

    # 10万元卖出（无印花税）：佣金 8.54 + 过户费 1 = 9.54 元
    sell_fee = calc_trade_fee("SELL", 100_000.0)
    assert sell_fee == pytest.approx(9.54, abs=0.01)


def test_strategies_scan_and_backtest():
    from app.market_regime import regime_engine
    from app.risk_manager import (
        calc_atr_stop_loss,
        calc_risk_parity_quantity,
        evaluate_master_exit,
    )
    from app.strategies.registry import compute_rps_rankings

    signals = scan_signals()
    assert len(signals) >= 300  # 54只标的(36龙头+6ETF+12高弹性) x 6个V5.0逆向精锐策略

    res = run_backtest("beta_mispricing", days=90, initial_cash=300_000.0)
    assert res["strategy_id"] == "beta_mispricing"
    assert res["trading_days"] > 30
    assert len(res["equity_curve"]) == res["trading_days"]

    comp = compare_all_strategies(days=90, initial_cash=300_000.0)
    assert len(comp["results"]) == 6
    assert comp["best_strategy_id"] in {
        "beta_mispricing",
        "pillar_origin_dip",
        "quant_dump_exhaust",
        "rsi_reversion",
        "wyckoff_spring",
        "overnight_limit_gene",
    }

    # 验证全市场情绪周期与主线板块引擎
    regime = regime_engine.get_market_regime(force_refresh=True)
    assert 0 <= regime["temperature"] <= 100
    assert regime["phase_id"] in {"ice_point", "ignition", "main_wave", "climax", "ebbing"}
    assert len(regime["hot_sectors"]) >= 1

    # 验证欧奈尔 RPS 相对强度
    rps = compute_rps_rankings()
    assert len(rps) >= 30
    assert any(v["rps20"] == 100.0 for v in rps.values())

    # 验证大师级四维风控（ATR动态止损 + 风险平价 + 保本 + 追踪止盈 + 3日时间止损）
    sl = calc_atr_stop_loss(100.0, atr14=2.5)
    assert 92.0 <= sl <= 97.2
    qty = calc_risk_parity_quantity(300_000.0, 300_000.0, 100.0, sl)
    assert qty >= 100 and qty % 100 == 0

    # 验证双轨定制止盈：灵敏锁利轨 (+6% 涨后回撤触发移动追踪止盈)
    pos_trail = {"avg_cost": 100.0, "highest_price": 108.0, "holding_days": 2, "stop_loss": 95.0, "strategy_id": "wyckoff_spring"}
    reason, upd = evaluate_master_exit(pos_trail, close=105.0, ma5=106.0)
    assert reason is not None and "追踪止盈" in reason
    assert upd["risk_stage"] == "🚀追踪止盈中"

    # 持有4日横盘滞涨触发时间止损
    pos_time = {"avg_cost": 100.0, "highest_price": 101.2, "holding_days": 4, "stop_loss": 95.0, "strategy_id": "air_refuel"}
    reason_t, _ = evaluate_master_exit(pos_time, close=100.5, ma5=100.4)
    assert reason_t is not None and "时间止损" in reason_t

    # V4.0 独立尾盘隔夜打板仓：次日(holding_days=1)无论涨跌强制清仓
    pos_ov = {"avg_cost": 100.0, "highest_price": 101.0, "holding_days": 1, "stop_loss": 96.0, "strategy_id": "overnight_limit_gene"}
    reason_ov, _ = evaluate_master_exit(pos_ov, close=100.8, ma5=100.0)
    assert reason_ov is not None and "次日必清" in reason_ov

    # V5.0 原创机制4：逆向拥挤信号高胜率派发止盈
    pos_rev = {"avg_cost": 100.0, "highest_price": 103.5, "holding_days": 1, "stop_loss": 95.0, "strategy_id": "beta_mispricing"}
    reason_rev, upd_rev = evaluate_master_exit(pos_rev, close=103.5, ma5=98.0, rsi6=78.0, bias5=5.6, vol_ratio=1.9)
    assert reason_rev is not None and "逆向派发" in reason_rev
    assert upd_rev["risk_stage"] == "🎯逆向派发止盈"

    # 验证盘中快照与分时走势接口
    snap = market_data.get_intraday_quotes(["300059", "601318"])
    assert len(snap["quotes"]) == 2
    min_df, _ = market_data.get_intraday_minute_bars("300059")
    assert len(min_df) >= 200
    assert "vwap" in min_df.columns


def test_v25_meta_strategy_walk_forward_and_daily_review():
    from app.backtest import run_walk_forward_audit
    from app.daily_review import generate_daily_ai_review
    from app.market_regime import regime_engine
    from app.meta_strategy import compute_adaptive_strategy_weights

    # 1. 验证策略自适应权重与连亏熔断引擎 (V5.0 6大逆向精锐策略)
    weights = compute_adaptive_strategy_weights(lookback_days=60, slippage_pct=0.0015)
    assert len(weights) == 6
    for w in weights.values():
        assert 0.0 <= w["weight"] <= 1.5
        assert "status" in w

    # 2. 验证样本外 Walk-Forward 防过拟合体检
    wf = run_walk_forward_audit(days=120, slippage_pct=0.0015)
    assert len(wf) == 6
    assert all(r["grade"].startswith(("A", "B", "C")) for r in wf)

    # 3. 验证每日盘后 AI 复盘战报生成
    regime = regime_engine.get_market_regime(force_refresh=True)
    review = generate_daily_ai_review(
        cur_date="2026-12-17",
        account={
            "total_equity": 302_500.0,
            "total_return_pct": 0.83,
            "total_pnl": 2_500.0,
            "cash": 230_000.0,
            "market_value": 72_500.0,
            "position_ratio_pct": 24.0,
        },
        sentiment=regime,
        positions=[],
        today_actions=["测试调仓"],
        today_trades=[],
        strategy_weights=weights,
        resonance_opportunities=[],
    )
    assert "每日盘后复盘战报" in review["markdown"]
    assert review["summary_metrics"]["total_equity"] == 302_500.0


def test_v30_mobile_notifier_and_intraday_alert(monkeypatch):
    from app import notifier as notifier_mod
    from app.notifier import NotifierManager, build_intraday_alert_markdown

    calls = []

    def fake_post_json(url, payload, timeout=10):
        calls.append(("json", url, payload))
        return True, "ok"

    def fake_post_form(url, params, timeout=10):
        calls.append(("form", url, params))
        return True, "ok"

    monkeypatch.setattr(notifier_mod, "_post_json", fake_post_json)
    monkeypatch.setattr(notifier_mod, "_post_form", fake_post_form)

    nm = NotifierManager(
        overrides={
            "WECHAT_WORK_WEBHOOK": "https://example.com/wx",
            "SERVERCHAN_SENDKEY": "SCT_TEST_KEY",
            "FEISHU_WEBHOOK": "https://example.com/fs",
            "DINGTALK_WEBHOOK": "https://example.com/dd",
            "TELEGRAM_BOT_TOKEN": "123:ABC",
            "TELEGRAM_CHAT_ID": "999",
        }
    )
    assert len(nm.configured_channels()) == 5

    res = nm.send_markdown("V3.0 测试战报", "测试内容 **加粗**")
    assert res["sent_count"] == 5
    assert res["success_count"] == 5
    assert len(calls) == 5

    # 测试盘中止损预警消息构建
    fake_state = {
        "account": {"last_run_date": "2026-12-17", "total_equity": 298000.0, "total_return_pct": -0.67},
        "sentiment": {"temperature": 62.0, "phase_name": "发酵主升期", "limit_up_count": 68, "limit_down_count": 4},
        "positions": [
            {"symbol": "300059", "name": "东方财富", "last_price": 23.10, "stop_loss": 23.00, "take_profit": 28.00, "risk_stage": "正常风控"}
        ],
        "run_logs": [{"actions": ["今日无成交"]}],
        "resonance_opportunities": [],
    }
    alert_md = build_intraday_alert_markdown(fake_state, session_label="早盘10:30巡航")
    assert alert_md is not None
    assert "逼近止损线" in alert_md


def test_paper_trading_t_plus_1_and_lot_size():
    # 非100股整数倍买入应拒绝
    with pytest.raises(ValueError, match="100"):
        paper_engine.place_order("300059", "BUY", 150)

    # 正常买入 500 股
    buy_res = paper_engine.place_order("300059", "BUY", 500)
    assert buy_res["status"] == "filled"

    # 当日卖出应触发 T+1 冻结报错
    with pytest.raises(ValueError, match="T\\+1"):
        paper_engine.place_order("300059", "SELL", 500)

    # 推进下一交易日后解冻，可正常卖出
    paper_engine.advance_day()
    sell_res = paper_engine.place_order("300059", "SELL", 500)
    assert sell_res["status"] == "filled"
    acc = paper_engine.get_account_summary()
    assert len(acc["positions"]) == 0
    assert len(acc["trades"]) == 2


def test_fastapi_endpoints():
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200

    r_stocks = client.get("/api/stocks")
    assert r_stocks.status_code == 200
    assert len(r_stocks.json()) >= 30

    r_kline = client.get("/api/market/300059/kline?days=60&strategy_id=beta_mispricing")
    assert r_kline.status_code == 200
    assert len(r_kline.json()["bars"]) == 60

    r_order = client.post(
        "/api/paper/order",
        json={"symbol": "300059", "side": "BUY", "quantity": 200},
    )
    assert r_order.status_code == 200
    assert r_order.json()["account"]["positions"][0]["frozen_qty"] == 200
