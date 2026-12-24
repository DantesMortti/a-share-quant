import hashlib
import json
import logging
import time
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .config import DEFAULT_WATCHLIST, SYMBOL_MAP, get_price_limit_pct
from .indicators import compute_indicators

logger = logging.getLogger(__name__)


def _tencent_code(symbol: str) -> str:
    """将 6 位 A 股/ETF 代码转换为腾讯财经代码格式（sh5/sh6/sh9、sz0/sz1/sz3）。"""
    if symbol.startswith(("5", "6", "9")):
        return f"sh{symbol}"
    if symbol.startswith(("8", "4")):
        return f"bj{symbol}"
    return f"sz{symbol}"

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
            return getattr(self, "_live_provider_name", "tencent_live")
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
        if self.prefer_live:
            # 第一主源：腾讯财经前复权日K线（海内外机房均极速畅通，独立尝试不受 AKShare 状态影响）
            try:
                df = self._fetch_tencent_daily(symbol, count)
                if df is not None and len(df) >= 35:
                    self._live_available = True
                    self._live_provider_name = "tencent_live"
                    self._last_live_check = time.time()
                    return df, "tencent"
            except Exception as exc:
                logger.warning("Tencent daily fetch failed for %s: %s. Trying AKShare.", symbol, exc)

            # 第二备源：AKShare 东方财富
            if self._live_available is not False or time.time() - self._last_live_check > 300:
                try:
                    df = self._fetch_akshare(symbol, count)
                    if df is not None and len(df) >= 40:
                        self._live_available = True
                        self._live_provider_name = "akshare_live"
                        self._last_live_check = time.time()
                        return df, "akshare"
                except Exception as exc:
                    logger.warning("AKShare fetch failed for %s: %s. Falling back to simulation.", symbol, exc)
                    self._live_available = False
                    self._last_live_check = time.time()

        return self._generate_simulated_bars(symbol, count), "simulation"

    def _fetch_tencent_daily(self, symbol: str, count: int) -> Optional[pd.DataFrame]:
        code = _tencent_code(symbol)
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{min(count, 400)},qfq"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))

        stock_node = raw.get("data", {}).get(code, {})
        bars = stock_node.get("qfqday") or stock_node.get("day")
        if not bars or len(bars) < 20:
            return None

        rows = []
        for item in bars:
            if len(item) < 6:
                continue
            date_s = str(item[0])[:10]
            open_p = float(item[1])
            close_p = float(item[2])
            high_p = float(item[3])
            low_p = float(item[4])
            vol = float(item[5])  # 手
            amt = round(vol * 100.0 * ((open_p + close_p) / 2.0), 2)
            rows.append(
                {
                    "date": date_s,
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "volume": vol,
                    "amount": amt,
                }
            )
        if not rows:
            return None
        return pd.DataFrame(rows).tail(count).reset_index(drop=True)

    def _fetch_akshare(self, symbol: str, count: int) -> Optional[pd.DataFrame]:
        import akshare as ak  # lazy import so startup stays fast

        end_dt = datetime.now()
        start_dt = end_dt - timedelta(days=int(count * 1.65) + 30)
        # 兼容 akshare >= 1.20.46 将 stock_zh_a_hist 重命名为 stock_zh_a_hist_em
        hist_fn = getattr(ak, "stock_zh_a_hist_em", None) or getattr(ak, "stock_zh_a_hist", None)
        if hist_fn is None:
            return None
        raw = hist_fn(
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

    def get_intraday_quotes(self, symbols: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        获取盘中实时盘口快照（用于 Streamlit 盘中实时刷新监控）：
        - 优先调用 AKShare 实时快照（20秒内存缓存，流畅不卡顿）
        - 网络不可用/非交易时段自动降级为高拟真盘中微结构脉冲行情
        """
        target_symbols = symbols or [s["symbol"] for s in DEFAULT_WATCHLIST]
        now_ts = time.time()
        now_str = datetime.now().strftime("%H:%M:%S")

        # 检查是否处于 A 股交易时段（工作日 09:15 - 11:35 或 12:55 - 15:05）
        dt = datetime.now()
        hm = dt.hour * 100 + dt.minute
        is_trading_time = dt.weekday() < 5 and ((915 <= hm <= 1135) or (1255 <= hm <= 1505))

        quotes: List[Dict[str, Any]] = []
        source = "intraday_sim"

        if self.prefer_live:
            # 第一主源：腾讯财经批量实时盘口（毫秒级一次拉完所有股票，海内外畅通）
            try:
                codes = ",".join(_tencent_code(s) for s in target_symbols)
                url = f"https://qt.gtimg.cn/q={codes}"
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    txt = resp.read().decode("gbk", errors="ignore")
                parsed: List[Dict[str, Any]] = []
                for line in txt.strip().splitlines():
                    if "~" not in line:
                        continue
                    parts = line.split("~")
                    if len(parts) < 50:
                        continue
                    sym = parts[2].strip()
                    if sym not in target_symbols:
                        continue
                    meta = self.get_stock_meta(sym)
                    price = float(parts[3] or 0)
                    prev_c = float(parts[4] or 0)
                    open_p = float(parts[5] or 0)
                    high_p = float(parts[33] or price)
                    low_p = float(parts[34] or price)
                    pct = float(parts[32] or 0)
                    turnover = float(parts[38] or 0) if parts[38] else 0.0
                    vol_ratio = float(parts[49] or 1.0) if parts[49] else 1.0
                    amt_wan = float(parts[37] or 0) if parts[37] else 0.0
                    if price <= 0:
                        continue
                    parsed.append(
                        {
                            "symbol": sym,
                            "name": parts[1].strip() or meta["name"],
                            "sector": meta["sector"],
                            "price": round(price, 2),
                            "pct_change": round(pct, 2),
                            "open": round(open_p, 2),
                            "high": round(high_p, 2),
                            "low": round(low_p, 2),
                            "prev_close": round(prev_c, 2),
                            "vol_ratio": round(vol_ratio, 2),
                            "turnover_pct": round(turnover, 2),
                            "amount_yi": round(amt_wan / 10000.0, 2),
                        }
                    )
                if parsed:
                    quotes = parsed
                    source = "tencent_realtime"
                    self._live_available = True
            except Exception as exc:
                logger.warning("Tencent realtime quote failed: %s. Trying Sina Finance.", exc)

            # 第二主源：新浪财经批量实时盘口（海外云机房极稳备用）
            if not quotes:
                try:
                    codes = ",".join(_tencent_code(s) for s in target_symbols)
                    url = f"https://hq.sinajs.cn/list={codes}"
                    req = urllib.request.Request(
                        url,
                        headers={
                            "User-Agent": "Mozilla/5.0",
                            "Referer": "https://finance.sina.com.cn/",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=8) as resp:
                        txt = resp.read().decode("gbk", errors="ignore")
                    parsed_sina: List[Dict[str, Any]] = []
                    for line in txt.strip().splitlines():
                        if '="' not in line:
                            continue
                        left, right = line.split('="', 1)
                        sym = left.strip()[-6:]
                        if sym not in target_symbols:
                            continue
                        fields = right.rstrip('";').split(",")
                        if len(fields) < 10:
                            continue
                        name = fields[0].strip()
                        open_p = float(fields[1] or 0)
                        prev_c = float(fields[2] or 0)
                        price = float(fields[3] or 0)
                        high_p = float(fields[4] or price)
                        low_p = float(fields[5] or price)
                        amt = float(fields[9] or 0)
                        if price <= 0:
                            continue
                        pct = round((price / prev_c - 1.0) * 100.0, 2) if prev_c > 0 else 0.0
                        meta = self.get_stock_meta(sym)
                        parsed_sina.append(
                            {
                                "symbol": sym,
                                "name": name or meta["name"],
                                "sector": meta["sector"],
                                "price": round(price, 2),
                                "pct_change": pct,
                                "open": round(open_p, 2),
                                "high": round(high_p, 2),
                                "low": round(low_p, 2),
                                "prev_close": round(prev_c, 2),
                                "vol_ratio": 1.0,
                                "turnover_pct": 0.0,
                                "amount_yi": round(amt / 1e8, 2),
                            }
                        )
                    if parsed_sina:
                        quotes = parsed_sina
                        source = "sina_realtime"
                        self._live_available = True
                except Exception as exc:
                    logger.warning("Sina realtime quote failed: %s. Trying AKShare.", exc)

            # 第二备源：AKShare 实时快照
            if not quotes:
                try:
                    cached_spot = getattr(self, "_spot_cache", None)
                    if cached_spot and (now_ts - cached_spot[0] < 20):
                        spot_df = cached_spot[1]
                    else:
                        import akshare as ak

                        spot_df = ak.stock_zh_a_spot_em()
                        setattr(self, "_spot_cache", (now_ts, spot_df))

                    if spot_df is not None and not spot_df.empty:
                        sub = spot_df[spot_df["代码"].isin(target_symbols)]
                        if not sub.empty:
                            source = "akshare_realtime"
                            self._live_available = True
                            row_map = {str(r["代码"]): r for _, r in sub.iterrows()}
                            for sym in target_symbols:
                                r = row_map.get(sym)
                                if r is None:
                                    continue
                                meta = self.get_stock_meta(sym)
                                quotes.append(
                                    {
                                        "symbol": sym,
                                        "name": str(r.get("名称", meta["name"])),
                                        "sector": meta["sector"],
                                        "price": round(float(r.get("最新价", 0) or 0), 2),
                                        "pct_change": round(float(r.get("涨跌幅", 0) or 0), 2),
                                        "open": round(float(r.get("今开", 0) or 0), 2),
                                        "high": round(float(r.get("最高", 0) or 0), 2),
                                        "low": round(float(r.get("最低", 0) or 0), 2),
                                        "prev_close": round(float(r.get("昨收", 0) or 0), 2),
                                        "vol_ratio": round(float(r.get("量比", 1.0) or 1.0), 2),
                                        "turnover_pct": round(float(r.get("换手率", 0) or 0), 2),
                                        "amount_yi": round(float(r.get("成交额", 0) or 0) / 1e8, 2),
                                    }
                                )
                except Exception as exc:
                    logger.warning("AKShare intraday realtime quote failed: %s. Falling back to intraday sim.", exc)

        if not quotes:
            # 降级：基于最新日线 + 当前30秒时间片生成平滑的盘中实时报价
            bucket = int(now_ts // 30)
            for sym in target_symbols:
                meta = self.get_stock_meta(sym)
                df, _ = self.get_daily_bars(sym, days=15)
                last = df.iloc[-1]
                prev = df.iloc[-2] if len(df) >= 2 else last
                prev_close = float(prev["close"])
                base_close = float(last["close"])
                seed = int(hashlib.md5(f"intra_{sym}_{bucket}".encode()).hexdigest()[:8], 16)
                rng = np.random.default_rng(seed)
                jitter = float(rng.normal(0.0, 0.0035))
                price = round(max(0.5, base_close * (1.0 + jitter)), 2)
                pct = round((price / prev_close - 1.0) * 100.0, 2) if prev_close > 0 else 0.0
                quotes.append(
                    {
                        "symbol": sym,
                        "name": meta["name"],
                        "sector": meta["sector"],
                        "price": price,
                        "pct_change": pct,
                        "open": round(float(last["open"]), 2),
                        "high": round(max(float(last["high"]), price), 2),
                        "low": round(min(float(last["low"]), price), 2),
                        "prev_close": round(prev_close, 2),
                        "vol_ratio": round(float(last.get("vol_ratio", 1.0)), 2),
                        "turnover_pct": round(float(rng.uniform(1.2, 8.5)), 2),
                        "amount_yi": round(float(last.get("amount", 0)) / 1e8, 2),
                    }
                )

        return {
            "timestamp": now_str,
            "is_trading_time": is_trading_time,
            "source": source,
            "quotes": quotes,
        }

    def get_intraday_minute_bars(self, symbol: str) -> Tuple[pd.DataFrame, str]:
        """获取单只股票当日 1 分钟分时线 + 分时均价(VWAP)（腾讯财经主源 + AKShare备源）。"""
        if self.prefer_live:
            # 第一主源：腾讯财经当日 1 分钟分时线
            try:
                code = _tencent_code(symbol)
                url = f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={code}"
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
                mins = raw.get("data", {}).get(code, {}).get("data", {}).get("data", [])
                if mins and len(mins) >= 5:
                    rows = []
                    prev_cum_vol = 0.0
                    for line in mins:
                        parts = str(line).split()
                        if len(parts) < 4:
                            continue
                        hhmm = parts[0]
                        t_str = f"{hhmm[:2]}:{hhmm[2:4]}"
                        price = float(parts[1])
                        cum_vol = float(parts[2])
                        cum_amt = float(parts[3])
                        inc_vol = max(0.0, cum_vol - prev_cum_vol)
                        prev_cum_vol = cum_vol
                        vwap = round(cum_amt / (cum_vol * 100.0), 2) if cum_vol > 0 else price
                        rows.append({"time": t_str, "price": price, "vwap": vwap, "volume": inc_vol})
                    if rows:
                        return pd.DataFrame(rows), "tencent_min"
            except Exception as exc:
                logger.warning("Tencent minute bars failed for %s: %s", symbol, exc)

            # 第二备源：AKShare 分时
            try:
                import akshare as ak

                raw = ak.stock_zh_a_hist_min_em(symbol=symbol, period="1", adjust="")
                if raw is not None and not raw.empty:
                    raw["时间"] = raw["时间"].astype(str)
                    last_day = raw["时间"].iloc[-1][:10]
                    day_df = raw[raw["时间"].str.startswith(last_day)].copy()
                    if len(day_df) >= 5:
                        out = pd.DataFrame(
                            {
                                "time": day_df["时间"].str.slice(11, 16),
                                "price": pd.to_numeric(day_df["收盘"], errors="coerce"),
                                "volume": pd.to_numeric(day_df["成交量"], errors="coerce").fillna(0),
                            }
                        ).dropna(subset=["price"])
                        cum_amt = (out["price"] * out["volume"]).cumsum()
                        cum_vol = out["volume"].cumsum().replace(0, np.nan)
                        out["vwap"] = (cum_amt / cum_vol).fillna(out["price"]).round(2)
                        return out.reset_index(drop=True), "akshare_min"
            except Exception as exc:
                logger.warning("Intraday min bars failed for %s: %s", symbol, exc)

        # 高拟真 A 股当日分时走势生成（09:30-11:30, 13:00-15:00 共 240 分钟）
        df, _ = self.get_daily_bars(symbol, days=10)
        last = df.iloc[-1]
        open_p = float(last["open"])
        close_p = float(last["close"])
        high_p = float(last["high"])
        low_p = float(last["low"])
        total_vol = float(last["volume"])

        times: List[str] = []
        for h, m_start, m_end in [(9, 30, 60), (10, 0, 60), (11, 0, 31), (13, 0, 60), (14, 0, 60)]:
            for m in range(m_start, m_end):
                times.append(f"{h:02d}:{m:02d}")
        times.append("15:00")

        n = len(times)
        seed = int(hashlib.md5(f"minbar_{symbol}_{last['date']}".encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)

        # 用布朗桥从 open_p 平滑过渡到 close_p
        steps = rng.normal(0.0, 1.0, size=n)
        bridge = np.cumsum(steps)
        bridge = bridge - np.linspace(bridge[0], bridge[-1], n)
        scale = max((high_p - low_p) * 0.25, open_p * 0.005)
        if np.std(bridge) > 0:
            bridge = bridge / np.std(bridge) * scale * 0.45
        trend = np.linspace(open_p, close_p, n)
        prices = np.clip(trend + bridge, low_p, high_p)
        prices[0] = open_p
        prices[-1] = close_p

        # U型成交量分布（开盘和尾盘放量）
        u_shape = 1.0 + 1.4 * np.cos(np.linspace(0, np.pi, n)) ** 2
        vols = np.maximum(10.0, (total_vol / n) * u_shape * rng.uniform(0.6, 1.5, size=n))
        cum_amt = np.cumsum(prices * vols)
        cum_vol = np.cumsum(vols)
        vwap = cum_amt / np.where(cum_vol == 0, 1, cum_vol)

        out = pd.DataFrame(
            {
                "time": times,
                "price": np.round(prices, 2),
                "vwap": np.round(vwap, 2),
                "volume": np.round(vols, 0),
            }
        )
        return out, "intraday_sim"


# 全局单例
market_data = MarketDataProvider(prefer_live=True)
