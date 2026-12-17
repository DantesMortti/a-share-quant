from pathlib import Path
from typing import Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "paper_trading.db"

# 系统全局唯一版本与同步仓库标准常量（Single Source of Truth）
APP_VERSION = "V3.0"
APP_SEMVER = "3.0.0"
GITHUB_REPO = "DantesMortti/a-share-quant"
GITHUB_BRANCH = "main"

# A股默认交易规则配置
INITIAL_CASH = 300_000.0          # 模拟盘默认初始资金 30万
COMMISSION_RATE = 0.0000854       # 佣金万0.854
MIN_COMMISSION = 0.0              # 免5（无最低5元佣金限制）
STAMP_TAX_RATE = 0.0              # 卖出免印花税（按用户要求设为 0）
TRANSFER_FEE_RATE = 0.00001       # 过户费万0.1（双边）
LOT_SIZE = 100                    # A股最小买入单位：1手 = 100股

# 风控参数
MAX_POSITION_PCT = 0.25           # 单只股票最大仓位 25%
DEFAULT_STOP_LOSS_PCT = 0.05      # 默认固定止损 -5%
DEFAULT_TAKE_PROFIT_PCT = 0.12    # 默认固定止盈 +12%

# 默认A股短线观察池（覆盖主板、创业板、科创板高流动性活跃标的）
DEFAULT_WATCHLIST: List[Dict[str, str]] = [
    {"symbol": "300059", "name": "东方财富", "sector": "互联网金融", "board": "创业板"},
    {"symbol": "300750", "name": "宁德时代", "sector": "新能源", "board": "创业板"},
    {"symbol": "002594", "name": "比亚迪", "sector": "新能源汽车", "board": "主板"},
    {"symbol": "600030", "name": "中信证券", "sector": "券商", "board": "主板"},
    {"symbol": "002230", "name": "科大讯飞", "sector": "人工智能", "board": "主板"},
    {"symbol": "688981", "name": "中芯国际", "sector": "半导体", "board": "科创板"},
    {"symbol": "300308", "name": "中际旭创", "sector": "算力光模块", "board": "创业板"},
    {"symbol": "601127", "name": "赛力斯", "sector": "智能汽车", "board": "主板"},
    {"symbol": "000001", "name": "平安银行", "sector": "银行", "board": "主板"},
    {"symbol": "601318", "name": "中国平安", "sector": "保险", "board": "主板"},
    {"symbol": "600519", "name": "贵州茅台", "sector": "白酒消费", "board": "主板"},
    {"symbol": "000858", "name": "五粮液", "sector": "白酒消费", "board": "主板"},
]

SYMBOL_MAP: Dict[str, Dict[str, str]] = {item["symbol"]: item for item in DEFAULT_WATCHLIST}


def get_price_limit_pct(symbol: str) -> float:
    """根据A股板块返回涨跌停幅度（300/688为20%，其余主板10%）。"""
    if symbol.startswith("300") or symbol.startswith("301") or symbol.startswith("688"):
        return 0.20
    if symbol.startswith("8") or symbol.startswith("4"):
        return 0.30
    return 0.10
