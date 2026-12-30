from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .backtest import compare_all_strategies, run_backtest
from .config import APP_SEMVER, DEFAULT_WATCHLIST, get_price_limit_pct
from .data_provider import market_data
from .models import (
    AutoTradeRequest,
    BacktestRequest,
    CompareBacktestRequest,
    OrderRequest,
    ResetAccountRequest,
    StockInfo,
)
from .paper_trading import paper_engine
from .strategies.registry import get_strategy, list_strategies, scan_signals

app = FastAPI(
    title="A股短线大师量化交易与模拟盘系统",
    version=APP_SEMVER,
    description="支持V5.0 6大逆向微结构短线策略共振、左侧双段阶梯建仓、逆向拥挤派发止盈、养家情绪周期、ATR/移动止盈/时间止损、万0.854免5(0印花税)与实时模拟盘推演。",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _clean_float(val: Any) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    return round(float(val), 4)


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "data_mode": market_data.mode,
        "current_date": market_data.get_current_market_date(),
        "sim_step_count": market_data.sim_step_count,
    }


@app.post("/api/market/mode")
def switch_data_mode(prefer_live: bool = Query(True)) -> Dict[str, Any]:
    market_data.set_mode(prefer_live=prefer_live)
    return {
        "prefer_live": prefer_live,
        "data_mode": market_data.mode,
    }


@app.get("/api/stocks", response_model=List[StockInfo])
def get_watchlist() -> List[StockInfo]:
    result: List[StockInfo] = []
    for item in DEFAULT_WATCHLIST:
        sym = item["symbol"]
        df, source = market_data.get_daily_bars(sym, days=30)
        last = df.iloc[-1]
        result.append(
            StockInfo(
                symbol=sym,
                name=item["name"],
                sector=item["sector"],
                board=item["board"],
                price_limit_pct=get_price_limit_pct(sym),
                last_close=round(float(last["close"]), 2),
                pct_change=round(float(last["pct_change"]), 2),
                volume=round(float(last["volume"]), 0),
                amount=round(float(last["amount"]), 2),
                data_source=source,
            )
        )
    return result


@app.get("/api/market/{symbol}/kline")
def get_kline(
    symbol: str,
    days: int = Query(120, ge=30, le=400),
    strategy_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    meta = market_data.get_stock_meta(symbol)
    df, source = market_data.get_daily_bars(symbol, days=days)
    bars = []
    for _, row in df.iterrows():
        bars.append(
            {
                "date": str(row["date"]),
                "open": round(float(row["open"]), 2),
                "high": round(float(row["high"]), 2),
                "low": round(float(row["low"]), 2),
                "close": round(float(row["close"]), 2),
                "volume": round(float(row["volume"]), 0),
                "amount": round(float(row["amount"]), 2),
                "pct_change": round(float(row["pct_change"]), 2),
                "ma5": _clean_float(row["ma5"]),
                "ma10": _clean_float(row["ma10"]),
                "ma20": _clean_float(row["ma20"]),
                "rsi14": _clean_float(row["rsi14"]),
                "macd": _clean_float(row["macd"]),
                "macd_signal": _clean_float(row["macd_signal"]),
                "macd_hist": _clean_float(row["macd_hist"]),
                "boll_upper": _clean_float(row["boll_upper"]),
                "boll_mid": _clean_float(row["boll_mid"]),
                "boll_lower": _clean_float(row["boll_lower"]),
                "vol_ratio": _clean_float(row["vol_ratio"]),
            }
        )

    markers = []
    if strategy_id:
        try:
            strat = get_strategy(strategy_id)
            markers = strat.generate_history_markers(symbol, meta["name"], df)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    return {
        "symbol": symbol,
        "name": meta["name"],
        "sector": meta["sector"],
        "board": meta["board"],
        "price_limit_pct": get_price_limit_pct(symbol),
        "data_source": source,
        "bars": bars,
        "markers": markers,
    }


@app.get("/api/strategies")
def get_strategies() -> List[Dict[str, Any]]:
    return [s.model_dump() for s in list_strategies()]


@app.get("/api/signals")
def get_signals(strategy_id: Optional[str] = Query(None)) -> Dict[str, Any]:
    try:
        sigs = scan_signals(strategy_id=strategy_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "current_date": market_data.get_current_market_date(),
        "count": len(sigs),
        "signals": [s.model_dump() for s in sigs],
    }


@app.post("/api/backtest")
def api_backtest(req: BacktestRequest) -> Dict[str, Any]:
    try:
        return run_backtest(
            strategy_id=req.strategy_id,
            symbols=req.symbols,
            days=req.days,
            initial_cash=req.initial_cash,
            stop_loss_pct=req.stop_loss_pct,
            take_profit_pct=req.take_profit_pct,
            max_positions=req.max_positions,
            params=req.params,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/backtest/compare")
def api_compare_backtest(req: CompareBacktestRequest) -> Dict[str, Any]:
    try:
        return compare_all_strategies(
            symbols=req.symbols,
            days=req.days,
            initial_cash=req.initial_cash,
            stop_loss_pct=req.stop_loss_pct,
            take_profit_pct=req.take_profit_pct,
            max_positions=req.max_positions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/paper/account")
def get_paper_account() -> Dict[str, Any]:
    return paper_engine.get_account_summary()


@app.post("/api/paper/order")
def place_paper_order(req: OrderRequest) -> Dict[str, Any]:
    try:
        result = paper_engine.place_order(
            symbol=req.symbol,
            side=req.side,
            quantity=req.quantity,
            price=req.price,
            strategy_id=req.strategy_id,
            reason=req.reason,
        )
        return {"order": result, "account": paper_engine.get_account_summary()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/paper/auto-trade")
def auto_trade(req: AutoTradeRequest) -> Dict[str, Any]:
    try:
        return paper_engine.run_strategy_auto_trade(
            strategy_id=req.strategy_id,
            max_positions=req.max_positions,
            position_pct=req.position_pct,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/paper/advance-day")
def advance_day() -> Dict[str, Any]:
    return paper_engine.advance_day()


@app.post("/api/paper/reset")
def reset_account(req: ResetAccountRequest) -> Dict[str, Any]:
    return paper_engine.reset_account(initial_cash=req.initial_cash)
