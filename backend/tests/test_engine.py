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
    # 万0.854免5：1万元买入 = 佣金 0.854 + 过户费 0.1 = 0.95 元（不再收5元最低佣金）
    buy_fee = calc_trade_fee("BUY", 10_000.0)
    assert buy_fee == pytest.approx(0.95, abs=0.01)

    # 10万元卖出：佣金 8.54 + 印花税 50 + 过户费 1 = 59.54 元
    sell_fee = calc_trade_fee("SELL", 100_000.0)
    assert sell_fee == pytest.approx(59.54, abs=0.01)


def test_strategies_scan_and_backtest():
    signals = scan_signals()
    assert len(signals) >= 36  # 12只标的 x 3个策略

    res = run_backtest("volume_breakout", days=90, initial_cash=500_000.0)
    assert res["strategy_id"] == "volume_breakout"
    assert res["trading_days"] > 30
    assert len(res["equity_curve"]) == res["trading_days"]

    comp = compare_all_strategies(days=90, initial_cash=500_000.0)
    assert len(comp["results"]) == 3
    assert comp["best_strategy_id"] in {"volume_breakout", "ma_pullback", "rsi_reversion"}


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
    assert len(r_stocks.json()) == 12

    r_kline = client.get("/api/market/300059/kline?days=60&strategy_id=volume_breakout")
    assert r_kline.status_code == 200
    assert len(r_kline.json()["bars"]) == 60

    r_order = client.post(
        "/api/paper/order",
        json={"symbol": "300059", "side": "BUY", "quantity": 200},
    )
    assert r_order.status_code == 200
    assert r_order.json()["account"]["positions"][0]["frozen_qty"] == 200
