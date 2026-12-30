from pathlib import Path
from typing import Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "paper_trading.db"

# 系统全局唯一版本与同步仓库标准常量（Single Source of Truth）
APP_VERSION = "V5.0"
APP_SEMVER = "5.0.0"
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

# 默认A股全主线短线活跃池（共 54 只：36只主线龙头 + 6只核心行业ETF + 12只高弹性打板基因股，海内外均可通过腾讯财经极速拉取）
DEFAULT_WATCHLIST: List[Dict[str, str]] = [
    # 互联网金融 & 券商（情绪风向标）
    {"symbol": "300059", "name": "东方财富", "sector": "互联网金融", "board": "创业板"},
    {"symbol": "300033", "name": "同花顺", "sector": "互联网金融", "board": "创业板"},
    {"symbol": "600030", "name": "中信证券", "sector": "券商", "board": "主板"},
    {"symbol": "601688", "name": "华泰证券", "sector": "券商", "board": "主板"},
    # AI 算力 & 光模块 & 大模型
    {"symbol": "300308", "name": "中际旭创", "sector": "AI算力", "board": "创业板"},
    {"symbol": "300502", "name": "新易盛", "sector": "AI算力", "board": "创业板"},
    {"symbol": "601138", "name": "工业富联", "sector": "AI算力", "board": "主板"},
    {"symbol": "000977", "name": "浪潮信息", "sector": "AI算力", "board": "主板"},
    {"symbol": "002230", "name": "科大讯飞", "sector": "人工智能", "board": "主板"},
    {"symbol": "688111", "name": "金山办公", "sector": "人工智能", "board": "科创板"},
    # 半导体芯片（自主可控主线）
    {"symbol": "688981", "name": "中芯国际", "sector": "半导体", "board": "科创板"},
    {"symbol": "688041", "name": "海光信息", "sector": "半导体", "board": "科创板"},
    {"symbol": "688256", "name": "寒武纪", "sector": "半导体", "board": "科创板"},
    {"symbol": "002371", "name": "北方华创", "sector": "半导体", "board": "主板"},
    {"symbol": "603501", "name": "韦尔股份", "sector": "半导体", "board": "主板"},
    # 人形机器人 & 智能制造
    {"symbol": "300124", "name": "汇川技术", "sector": "机器人", "board": "创业板"},
    {"symbol": "002050", "name": "三花智控", "sector": "机器人", "board": "主板"},
    {"symbol": "601689", "name": "拓普集团", "sector": "机器人", "board": "主板"},
    # 新能源 & 智能汽车
    {"symbol": "300750", "name": "宁德时代", "sector": "新能源", "board": "创业板"},
    {"symbol": "002594", "name": "比亚迪", "sector": "智能汽车", "board": "主板"},
    {"symbol": "601127", "name": "赛力斯", "sector": "智能汽车", "board": "主板"},
    {"symbol": "000625", "name": "长安汽车", "sector": "智能汽车", "board": "主板"},
    {"symbol": "300274", "name": "阳光电源", "sector": "新能源", "board": "创业板"},
    # 消费电子 & 通信
    {"symbol": "002475", "name": "立讯精密", "sector": "消费电子", "board": "主板"},
    {"symbol": "000063", "name": "中兴通讯", "sector": "通信设备", "board": "主板"},
    {"symbol": "002241", "name": "歌尔股份", "sector": "消费电子", "board": "主板"},
    # 国防军工 & 低空经济
    {"symbol": "600893", "name": "航发动力", "sector": "国防军工", "board": "主板"},
    {"symbol": "600760", "name": "中航沈飞", "sector": "国防军工", "board": "主板"},
    {"symbol": "002085", "name": "万丰奥威", "sector": "低空经济", "board": "主板"},
    # 医药创新
    {"symbol": "603259", "name": "药明康德", "sector": "创新药", "board": "主板"},
    {"symbol": "600276", "name": "恒瑞医药", "sector": "创新药", "board": "主板"},
    # 大消费 & 金融权重
    {"symbol": "600519", "name": "贵州茅台", "sector": "白酒消费", "board": "主板"},
    {"symbol": "000858", "name": "五粮液", "sector": "白酒消费", "board": "主板"},
    {"symbol": "601318", "name": "中国平安", "sector": "保险", "board": "主板"},
    {"symbol": "000001", "name": "平安银行", "sector": "银行", "board": "主板"},
    {"symbol": "600036", "name": "招商银行", "sector": "银行", "board": "主板"},
    # 核心行业 ETF 卫星池（天然 0 印花税 + 趋势纯粹无个股暴雷风险，完美契合万0.854免5费率）
    {"symbol": "588000", "name": "科创50ETF", "sector": "科技宽基ETF", "board": "ETF"},
    {"symbol": "512480", "name": "半导体ETF", "sector": "半导体", "board": "ETF"},
    {"symbol": "512880", "name": "证券ETF", "sector": "券商", "board": "ETF"},
    {"symbol": "159915", "name": "创业板ETF", "sector": "成长宽基ETF", "board": "ETF"},
    {"symbol": "515030", "name": "新能源车ETF", "sector": "新能源", "board": "ETF"},
    {"symbol": "159819", "name": "人工智能ETF", "sector": "人工智能", "board": "ETF"},
    # V4.0 高弹性人气打板基因池（12只中小盘高换手人气龙头，专供尾盘隔夜打板仓与共振扫描）
    {"symbol": "002156", "name": "通富微电", "sector": "半导体", "board": "主板"},
    {"symbol": "300418", "name": "昆仑万维", "sector": "人工智能", "board": "创业板"},
    {"symbol": "002261", "name": "拓维信息", "sector": "人工智能", "board": "主板"},
    {"symbol": "300339", "name": "润和软件", "sector": "鸿蒙信创", "board": "创业板"},
    {"symbol": "000066", "name": "中国长城", "sector": "信创算力", "board": "主板"},
    {"symbol": "300476", "name": "胜宏科技", "sector": "AI算力", "board": "创业板"},
    {"symbol": "002405", "name": "四维图新", "sector": "智能汽车", "board": "主板"},
    {"symbol": "300058", "name": "蓝色光标", "sector": "AI应用", "board": "创业板"},
    {"symbol": "603019", "name": "中科曙光", "sector": "AI算力", "board": "主板"},
    {"symbol": "002384", "name": "东山精密", "sector": "消费电子", "board": "主板"},
    {"symbol": "300624", "name": "万兴科技", "sector": "AI应用", "board": "创业板"},
    {"symbol": "002555", "name": "三七互娱", "sector": "游戏传媒", "board": "主板"},
]

SYMBOL_MAP: Dict[str, Dict[str, str]] = {item["symbol"]: item for item in DEFAULT_WATCHLIST}


def get_price_limit_pct(symbol: str) -> float:
    """根据A股板块/ETF返回涨跌停幅度（300/688/588/159915为20%，其余主板与普通ETF为10%）。"""
    if symbol.startswith(("300", "301", "688", "588")) or symbol in ("159915",):
        return 0.20
    if symbol.startswith(("8", "4")):
        return 0.30
    return 0.10
