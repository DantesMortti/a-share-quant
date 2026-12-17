from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class StockInfo(BaseModel):
    symbol: str
    name: str
    sector: str = "综合"
    board: str = "主板"
    price_limit_pct: float = 0.10
    last_close: Optional[float] = None
    pct_change: Optional[float] = None
    volume: Optional[float] = None
    amount: Optional[float] = None
    data_source: str = "simulation"


class BarData(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float = 0.0
    pct_change: float = 0.0
    ma5: Optional[float] = None
    ma10: Optional[float] = None
    ma20: Optional[float] = None
    rsi14: Optional[float] = None
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_hist: Optional[float] = None
    boll_upper: Optional[float] = None
    boll_mid: Optional[float] = None
    boll_lower: Optional[float] = None
    vol_ratio: Optional[float] = None


class StrategySignal(BaseModel):
    symbol: str
    name: str
    strategy_id: str
    strategy_name: str
    action: Literal["BUY", "SELL", "HOLD"]
    score: float = Field(..., ge=0, le=100, description="信号强度评分 0-100")
    price: float
    date: str
    reason: str
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    suggested_pct: float = 0.20
    metrics: Dict[str, Any] = Field(default_factory=dict)


class StrategyMeta(BaseModel):
    id: str
    name: str
    style: str
    holding_period: str
    description: str
    entry_rules: List[str]
    exit_rules: List[str]
    default_params: Dict[str, Any]


class OrderRequest(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"]
    quantity: int = Field(..., gt=0, description="股数，买入需为100的整数倍")
    price: Optional[float] = Field(None, description="留空则按当前模拟盘最新收盘价成交")
    strategy_id: str = "manual"
    reason: str = "手动下单"


class AutoTradeRequest(BaseModel):
    strategy_id: str
    max_positions: int = Field(4, ge=1, le=10)
    position_pct: float = Field(0.22, gt=0.05, le=0.50)


class ResetAccountRequest(BaseModel):
    initial_cash: float = Field(300_000.0, ge=10_000.0, le=100_000_000.0)


class BacktestRequest(BaseModel):
    strategy_id: str
    symbols: Optional[List[str]] = None
    days: int = Field(180, ge=40, le=500)
    initial_cash: float = Field(300_000.0, ge=10_000.0)
    stop_loss_pct: float = Field(0.05, ge=0.01, le=0.30)
    take_profit_pct: float = Field(0.12, ge=0.02, le=1.00)
    max_positions: int = Field(4, ge=1, le=10)
    params: Dict[str, Any] = Field(default_factory=dict)


class CompareBacktestRequest(BaseModel):
    symbols: Optional[List[str]] = None
    days: int = Field(180, ge=40, le=500)
    initial_cash: float = Field(300_000.0, ge=10_000.0)
    stop_loss_pct: float = Field(0.05, ge=0.01, le=0.30)
    take_profit_pct: float = Field(0.12, ge=0.02, le=1.00)
    max_positions: int = Field(4, ge=1, le=10)
