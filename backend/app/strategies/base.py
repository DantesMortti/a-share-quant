from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

import pandas as pd

from ..models import StrategyMeta, StrategySignal


class BaseStrategy(ABC):
    """A股短线策略统一基类。"""

    meta: StrategyMeta

    def merge_params(self, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        merged = dict(self.meta.default_params)
        if params:
            merged.update(params)
        return merged

    @abstractmethod
    def evaluate_bar(
        self,
        symbol: str,
        name: str,
        df: pd.DataFrame,
        idx: int,
        params: Optional[Dict[str, Any]] = None,
    ) -> StrategySignal:
        """评估 df 在索引 idx 处的交易信号（禁止使用未来函数，仅可访问 df.iloc[:idx+1]）。"""
        raise NotImplementedError

    def evaluate_latest(
        self,
        symbol: str,
        name: str,
        df: pd.DataFrame,
        params: Optional[Dict[str, Any]] = None,
    ) -> StrategySignal:
        return self.evaluate_bar(symbol, name, df, len(df) - 1, params=params)

    def generate_history_markers(
        self,
        symbol: str,
        name: str,
        df: pd.DataFrame,
        params: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """生成K线图买卖点标记。"""
        markers: List[Dict[str, Any]] = []
        start_idx = min(25, max(5, len(df) - 1))
        for i in range(start_idx, len(df)):
            sig = self.evaluate_bar(symbol, name, df, i, params=params)
            if sig.action in ("BUY", "SELL"):
                markers.append(
                    {
                        "date": sig.date,
                        "action": sig.action,
                        "price": sig.price,
                        "score": sig.score,
                        "reason": sig.reason,
                    }
                )
        return markers
