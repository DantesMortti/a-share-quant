# A股短线大师量化系统 V3.0 (`a_share_quant`)

集 **7 大短线量化策略、养家全市场情绪周期、主线板块共振、ATR/移动追踪止盈/时间止损、策略自适应权重与连亏熔断、样本外 Walk-Forward 防过拟合体检、每日 AI 复盘战报** 与 **5 大渠道手机实时推送** 于一体的 A 股短线量化交易与自动模拟盘平台。

## 核心实盘级配置
- **初始资金**：`¥300,000`（30万）
- **交易费率**：双边佣金 **万 0.854（免 5）** + 过户费万 0.1，**卖出 0 印花税**
- **A 股规则**：严格 **T+1 交收**、**100 股一手**、主板 ±10% / 创业板科创板 ±20% 涨跌停拦截
- **大师级四维风控**：
  - `ATR 动态止损` + `风险平价仓位`（单笔最大止损 ≤ 总资金 1.8%）
  - 浮盈 **+6%** 上移止损至保本线；浮盈 **+10%** 启动 **移动追踪止盈（回撤 3.8% / 破 MA5）**
  - 持有满 **3 个交易日** 横盘滞涨自动触发 **时间止损换股**
- **7 大短线量化策略**：米勒维尼 VCP 突破、趋势量价突破、龙头强势二波、均线动量回踩、MACD 水上金叉、布林缩口变盘突破、RSI 超跌均值回归（支持 **欧奈尔 RPS 相对强度 + 主线板块共振 + 自适应动态权重与连亏熔断**）。

---

## GitHub Actions 每日 3 时段全自动巡航 + 手机推送

仓库内置 `.github/workflows/daily_paper_trade.yml`，每个交易日（周一至周五）自动执行：
- **10:30（北京时间）**：早盘巡航 + 止损/高分共振预警推送
- **14:35（北京时间）**：尾盘黄金窗口自动调仓 + 成交通知推送
- **15:15（北京时间）**：盘后最终结算 + 推送完整《每日盘后 AI 复盘战报》并更新 `data/paper_state.json`

### 30 秒配置手机实时推送（任选 1 个渠道）
打开 GitHub 仓库 → **Settings → Secrets and variables → Actions → New repository secret**：
- **个人微信（Server酱，最简）**：`SERVERCHAN_SENDKEY`（在 [sct.ftqq.com](https://sct.ftqq.com/) 微信扫码获取）
- **企业微信机器人**：`WECHAT_WORK_WEBHOOK`
- **飞书机器人**：`FEISHU_WEBHOOK`
- **钉钉机器人**：`DINGTALK_WEBHOOK`（安全设置关键词填 `A股`）
- **Telegram**：`TELEGRAM_BOT_TOKEN` 与 `TELEGRAM_CHAT_ID`

---

## 本地运行与测试
```powershell
# 启动 Streamlit V3.0 看板
cd a_share_quant
.\backend\.venv\Scripts\streamlit.exe run streamlit_app.py

# 运行全量单元测试
cd a_share_quant\backend
.\.venv\Scripts\pytest.exe -v
```
