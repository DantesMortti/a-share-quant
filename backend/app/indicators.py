import numpy as np
import pandas as pd


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """为日线行情 DataFrame 计算全套短线技术指标。"""
    out = df.copy()
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)
    vol = out["volume"].astype(float)

    # 均线系统
    out["ma5"] = close.rolling(5, min_periods=1).mean()
    out["ma10"] = close.rolling(10, min_periods=1).mean()
    out["ma20"] = close.rolling(20, min_periods=1).mean()
    out["ma60"] = close.rolling(60, min_periods=1).mean()

    # 涨跌幅
    out["pct_change"] = close.pct_change().fillna(0.0) * 100.0

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["macd"] = ema12 - ema26
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = (out["macd"] - out["macd_signal"]) * 2.0

    # RSI (6 & 14)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    for period in (6, 14):
        avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        rsi = 100.0 - (100.0 / (1.0 + rs))
        out[f"rsi{period}"] = rsi.fillna(50.0)

    # 布林带 (20, 2) 与带宽（用于缩口变盘突破）
    std20 = close.rolling(20, min_periods=5).std().fillna(0.0)
    out["boll_mid"] = out["ma20"]
    out["boll_upper"] = out["ma20"] + 2.0 * std20
    out["boll_lower"] = out["ma20"] - 2.0 * std20
    out["boll_width"] = ((out["boll_upper"] - out["boll_lower"]) / out["boll_mid"].replace(0, np.nan)).fillna(0.0)
    out["boll_width_q25"] = out["boll_width"].rolling(25, min_periods=10).quantile(0.30).shift(1)

    # MACD 前一日值（用于精准识别金叉/死叉）
    out["macd_prev"] = out["macd"].shift(1).fillna(0.0)
    out["macd_signal_prev"] = out["macd_signal"].shift(1).fillna(0.0)

    # 近10日最大单日涨幅（不含当日，识别强势涨停/大阳基因）
    out["max_pct_10d"] = out["pct_change"].rolling(10, min_periods=3).max().shift(1).fillna(0.0)

    # 成交量均线与量比（相对于近5日均量）
    out["vol_ma5"] = vol.rolling(5, min_periods=1).mean()
    out["vol_ma20"] = vol.rolling(20, min_periods=1).mean()
    prev_vol_ma5 = out["vol_ma5"].shift(1).replace(0, np.nan)
    out["vol_ratio"] = (vol / prev_vol_ma5).fillna(1.0)

    # 20日高低点与15日低点（不包含当日，用于突破与威科夫弹簧假跌破判断）
    out["high20_prev"] = high.rolling(20, min_periods=5).max().shift(1)
    out["low20_prev"] = low.rolling(20, min_periods=5).min().shift(1)
    out["low15_prev"] = low.rolling(15, min_periods=5).min().shift(1)

    # 日内收盘强度 IBS = (close - low) / (high - low)
    span = (high - low).replace(0, np.nan)
    out["ibs"] = ((close - low) / span).fillna(0.5)

    # V4.5 机构级微观结构 Alpha 因子（零未来函数）
    open_p = out["open"].astype(float)
    prev_close = close.shift(1)
    # 1) 隔夜情绪 vs 日内主力吃货背离 (Smart Money Divergence)
    overnight_ret = (open_p / prev_close - 1.0).fillna(0.0)
    intraday_ret = (close / open_p - 1.0).fillna(0.0)
    out["smart_money_div"] = (intraday_ret - overnight_ret).rolling(5, min_periods=3).sum() * 100.0

    # 2) Amihud 无量轻盈控盘度 (单位成交额推涨幅度相对近20日均值比)
    ret = close.pct_change().fillna(0.0)
    amt_yi = out["amount"].astype(float).replace(0, np.nan) / 1e8
    amihud = (ret.abs() / amt_yi).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    amihud_ma20 = amihud.rolling(20, min_periods=10).mean().replace(0, np.nan)
    out["amihud_lightness"] = np.where(ret > 0.008, (amihud / amihud_ma20).fillna(1.0), 0.0)

    # 3) 考夫曼趋势效率比 ER(10) 及前一日值
    net_move = (close - close.shift(10)).abs()
    sum_move = close.diff().abs().rolling(10, min_periods=5).sum().replace(0, np.nan)
    out["kaufman_er"] = (net_move / sum_move).fillna(0.3)
    out["kaufman_er_prev"] = out["kaufman_er"].shift(1).fillna(0.3)

    # V5.0 现代A股反共识因子：5日负乖离率 Bias5、昨日成交量与昨日Bias5
    out["bias5"] = ((close / out["ma5"].replace(0, np.nan) - 1.0) * 100.0).fillna(0.0)
    out["bias5_prev"] = out["bias5"].shift(1).fillna(0.0)
    out["vol_prev"] = vol.shift(1).fillna(vol)

    # ATR14
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr14"] = tr.rolling(14, min_periods=1).mean()

    return out
