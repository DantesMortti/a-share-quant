import hashlib
import logging
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .config import DEFAULT_WATCHLIST, SYMBOL_MAP, get_price_limit_pct
from .indicators import compute_indicators

logger = logging.getLogger(__name__)

# 股票基准价格（用于离线仿真降级，贴近真实A股价格区间）
SIM_BASE_PRICES: Dict[str, float] = {
    "300059": 24.50,   # 东方财富
    "300750": 248.00,  # 宁德时代
    "002594": 276.00,  # 比亚迪
    "600030": 28.40,   # 中信证券
    "002230": 48.60,   # 科大讯飞
    "688981": 89.20,   # 中芯国际
    "300308": 136.50,  # 中际旭创
    "601127": 128.00,  # 赛力斯
    "000001": 11.45,   # 平安银行
    "601318": 54.20,   # 中国平安
    "600519": 1520.00, # 贵州茅台
    "000858": 146.00,  # 五粮液
}


class MarketDataProvider:
    """
    A股行情数据提供器：
    1. 优先尝试 AKShare 拉取真实前复权日线数据，并缓存 15 分钟。
    2. 网络异常/接口限流时自动无缝降级为高拟真 A 股行情生成器（含趋势、波动聚集、放量突破与涨跌停约束）。
    3. 支持模拟盘“向前推进交易日”：可在最新数据后动态续写下一交易日仿真K线，随时演练 T+1 交易。
    """

    def __init__(self, prefer_live: bool = True):
        self.prefer_live = prefer_live
        self._cache: Dict[str, Tuple[float, pd.DataFrame, str]] = {}
        self._extended_bars: Dict[str, List[Dict]] = {}
        self._cache_ttl = 900  # 15 minutes
        self._live_available: Optional[bool] = None
        self._last_live_check: float = 0.0
        self.sim_step_count: int = 0

    @property
    def mode(self) -> str:
        if not self.prefer_live:
            return "simulation"
        if self._live_available is True:
            return "akshare_live"
        if self._live_available is False:
            return "simulation_fallback"
        return "auto"

    def set_mode(self, prefer_live: bool) -> None:
        self.prefer_live = prefer_live
        self._cache.clear()
        self._live_available = None

    def get_stock_meta(self, symbol: str) -> Dict[str, str]:
        if symbol in SYMBOL_MAP:
            return SYMBOL_MAP[symbol]
        board = "创业板" if symbol.startswith(("300", "301")) else ("科创板" if symbol.startswith("688") else "主板")
        return {"symbol": symbol, "name": f"A股{symbol}", "sector": "自选", "board": board}

    def get_daily_bars(self, symbol: str, days: int = 240) -> Tuple[pd.DataFrame, str]:
        """获取指定股票最近 days 个交易日含技术指标的日线 DataFrame。"""
        now = time.time()
        cached = self._cache.get(symbol)
        if cached and (now - cached[0] < self._cache_ttl) and len(cached[1]) >= min(days, 60):
            base_df, source = cached[1], cached[2]
        else:
            base_df, source = self._fetch_base_bars(symbol, max(days + 60, 260))
            self._cache[symbol] = (now, base_df, source)

        # 拼接模拟盘推进产生的后续仿真交易日
        extra = self._extended_bars.get(symbol, [])
        if extra:
            extra_df = pd.DataFrame(extra)
            full_df = pd.concat([base_df, extra_df], ignore_index=True)
            source = f"{source}+sim_step({len(extra)})"
        else:
            full_df = base_df.copy()

        full_df = compute_indicators(full_df)
        if len(full_df) > days:
            full_df = full_df.tail(days).reset_index(drop=True)
        return full_df, source

    def _fetch_base_bars(self, symbol: str, count: int) -> Tuple[pd.DataFrame, str]:
        if self.prefer_live and (self._live_available is not False or time.time() - self._last_live_check > 300):
            try:
                df = self._fetch_akshare(symbol, count)
                if df is not None and len(df) >= 40:
                    self._live_available = True
                    self._last_live_check = time.time()
                    return df, "akshare"
            except Exception as exc:
                logger.warning("AKShare fetch failed for %s: %s. Falling back to simulation.", symbol, exc)
                self._live_available = False
                self._last_live_check = time.time()

        return self._generate_simulated_bars(symbol, count), "simulation"

    def _fetch_akshare(self, symbol: str, count: int) -> Optional[pd.DataFrame]:
        import akshare as ak  # lazy import so startup stays fast

        end_dt = datetime.now()
        start_dt = end_dt - timedelta(days=int(count * 1.65) + 30)
        raw = ak.stock_zh_a_hist(
            symbol=symbol,
            period="daily",
            start_date=start_dt.strftime("%Y%m%d"),
            end_date=end_dt.strftime("%Y%m%d"),
            adjust="qfq",
        )
        if raw is None or raw.empty:
            return None

        col_map = {
            "日期": "date",
            "开盘": "open",
            "最高": "high",
            "最低": "low",
            "收盘": "close",
            "成交量": "volume",
            "成交额": "amount",
        }
        df = raw.rename(columns=col_map)[["date", "open", "high", "low", "close", "volume", "amount"]].copy()
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        for col in ("open", "high", "low", "close", "volume", "amount"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        return df.tail(count).reset_index(drop=True)

    def _generate_simulated_bars(self, symbol: str, count: int) -> pd.DataFrame:
        """
        生成高拟真 A 股日线行情：
        - 具备牛/熊/震荡区制切换（Markov regime）
        - 具备放量突破、回调缩量与超跌反弹特征，便于真实测试三大短线策略
        - 严格遵守板块涨跌停限制（10% / 20%）
        """
        seed = int(hashlib.md5(f"ashare_v1_{symbol}".encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)

        limit_pct = get_price_limit_pct(symbol)
        base_price = SIM_BASE_PRICES.get(symbol, float(rng.uniform(15.0, 120.0)))

        # 生成工作日日期序列
        dates: List[str] = []
        cur = datetime.now().date()
        while len(dates) < count:
            if cur.weekday() < 5:
                dates.append(cur.strftime("%Y-%m-%d"))
            cur -= timedelta(days=1)
        dates.reverse()

        # 区制参数: 0=震荡, 1=强势拉升, 2=短线急跌回调
        regimes = [
            (0.0005, 0.017),
            (0.0075, 0.025),
            (-0.0085, 0.024),
        ]
        trans = [
            [0.86, 0.08, 0.06],
            [0.14, 0.78, 0.08],
            [0.18, 0.07, 0.75],
        ]
        state = int(rng.integers(0, 3))

        rows = []
        prev_close = base_price
        base_vol = float(rng.uniform(180_000, 950_000))  # 手

        for i, d in enumerate(dates):
            state = int(rng.choice([0, 1, 2], p=trans[state]))
            mu, sigma = regimes[state]

            # 偶尔制造放量突破事件或情绪情绪脉冲
            event_shock = 0.0
            vol_mult = float(rng.lognormal(0.0, 0.30))
            if state == 1 and rng.random() < 0.14:
                event_shock = float(rng.uniform(0.025, 0.065))
                vol_mult *= float(rng.uniform(1.6, 2.6))
            elif state == 2 and rng.random() < 0.12:
                event_shock = -float(rng.uniform(0.02, 0.055))
                vol_mult *= float(rng.uniform(0.7, 1.3))

            ret = float(rng.normal(mu, sigma)) + event_shock
            ret = max(-limit_pct * 0.995, min(limit_pct * 0.995, ret))

            gap = float(rng.normal(0.0, 0.006))
            open_p = round(max(0.5, prev_close * (1.0 + gap)), 2)
            close_p = round(max(0.5, prev_close * (1.0 + ret)), 2)

            # 限制在涨跌停内
            up_limit = round(prev_close * (1.0 + limit_pct), 2)
            dn_limit = round(prev_close * (1.0 - limit_pct), 2)
            open_p = min(up_limit, max(dn_limit, open_p))
            close_p = min(up_limit, max(dn_limit, close_p))

            intra_vol = abs(close_p - open_p) + prev_close * float(rng.uniform(0.006, 0.022))
            high_p = round(min(up_limit, max(open_p, close_p) + intra_vol * float(rng.uniform(0.2, 0.7))), 2)
            low_p = round(max(dn_limit, min(open_p, close_p) - intra_vol * float(rng.uniform(0.2, 0.7))), 2)

            volume = round(base_vol * vol_mult * (1.0 + abs(ret) * 8.0), 0)
            amount = round(volume * 100.0 * ((open_p + close_p) / 2.0), 2)

            rows.append(
                {
                    "date": d,
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "volume": volume,
                    "amount": amount,
                }
            )
            prev_close = close_p

        return pd.DataFrame(rows)

    def advance_next_trading_day(self, symbols: Optional[List[str]] = None) -> str:
        """
        为股票池统一推进下一个模拟交易日（生成新的一根日K线），
        用于模拟盘 T+1 解冻与策略连续推演测试。
        """
        target_symbols = symbols or [s["symbol"] for s in DEFAULT_WATCHLIST]
        self.sim_step_count += 1
        new_date_str = ""

        for symbol in target_symbols:
            df, _ = self.get_daily_bars(symbol, days=60)
            last = df.iloc[-1]
            last_date = datetime.strptime(str(last["date"]), "%Y-%m-%d").date()
            nxt = last_date + timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
            new_date_str = nxt.strftime("%Y-%m-%d")

            seed = int(hashlib.md5(f"step_{symbol}_{new_date_str}_{self.sim_step_count}".encode()).hexdigest()[:8], 16)
            rng = np.random.default_rng(seed)

            prev_close = float(last["close"])
            limit_pct = get_price_limit_pct(symbol)

            # 结合近期趋势与均值回归的微结构波动
            ma10 = float(last.get("ma10", prev_close))
            rsi14 = float(last.get("rsi14", 50.0))
            drift = 0.002 if prev_close > ma10 else -0.001
            if rsi14 < 30:
                drift += 0.012
            elif rsi14 > 75:
                drift -= 0.010

            ret = float(rng.normal(drift, 0.026))
            ret = max(-limit_pct * 0.99, min(limit_pct * 0.99, ret))

            up_limit = round(prev_close * (1.0 + limit_pct), 2)
            dn_limit = round(prev_close * (1.0 - limit_pct), 2)
            open_p = round(min(up_limit, max(dn_limit, prev_close * (1.0 + float(rng.normal(0.0, 0.008))))), 2)
            close_p = round(min(up_limit, max(dn_limit, prev_close * (1.0 + ret))), 2)
            spread = prev_close * float(rng.uniform(0.008, 0.025))
            high_p = round(min(up_limit, max(open_p, close_p) + spread * 0.5), 2)
            low_p = round(max(dn_limit, min(open_p, close_p) - spread * 0.5), 2)

            prev_vol = float(last["volume"])
            vol_mult = float(rng.lognormal(0.0, 0.35)) * (1.0 + abs(ret) * 6.0)
            volume = round(max(10_000.0, prev_vol * 0.6 + prev_vol * 0.4 * vol_mult), 0)
            amount = round(volume * 100.0 * ((open_p + close_p) / 2.0), 2)

            self._extended_bars.setdefault(symbol, []).append(
                {
                    "date": new_date_str,
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "volume": volume,
                    "amount": amount,
                }
            )

        return new_date_str

    def reset_simulation_steps(self) -> None:
        self._extended_bars.clear()
        self.sim_step_count = 0

    def get_current_market_date(self) -> str:
        df, _ = self.get_daily_bars(DEFAULT_WATCHLIST[0]["symbol"], days=5)
        return str(df.iloc[-1]["date"])

    def get_latest_price(self, symbol: str) -> Tuple[float, float, str]:
        """返回 (最新收盘价, 昨日收盘价, 日期)。"""
        df, _ = self.get_daily_bars(symbol, days=10)
        last = df.iloc[-1]
        prev = df.iloc[-2] if len(df) >= 2 else last
        return float(last["close"]), float(prev["close"]), str(last["date"])


# 全局单例
market_data = MarketDataProvider(prefer_live=True)
