# A股短线量化交易与每日全盘自动模拟盘 (`a_share_quant`)

专为 **A 股短线量化研究、每日自动全盘模拟盘** 与 **GitHub + Streamlit Community Cloud (`share.streamlit.io`) 一键云端部署** 打造。

## 核心配置
- **初始资金**：`¥300,000`（30万）
- **交易税费**：佣金 **万 0.854（免 5）** + 过户费万 0.1（双边）+ 卖出印花税万 5
- **A 股规则**：严格 **T+1 交收**、**100 股一手**、主板 ±10% / 创业板科创板 ±20% 涨跌停拦截
- **每日全盘自动运行**：通过 GitHub Actions 在每个交易日 **北京时间 15:15**（A股收盘后）自动扫描全市场活跃股 + 核心观察池，执行止损/止盈/买卖调仓，并将最新净值与持仓写回 `data/paper_state.json`，`share.streamlit.io` 实时同步展示。

## 内置三大短线量化策略
1. **趋势量价突破 (`volume_breakout`)**：多头排列下放量（量比 ≥ 1.5）突破前20日高点 + MACD 多头。
2. **均线动量回踩 (`ma_pullback`)**：上升趋势缩量回踩 MA10 守住 MA20 后企稳转阳，RSI14 处于 40~66。
3. **RSI 超跌均值回归 (`rsi_reversion`)**：RSI6 ≤ 28 或 RSI14 ≤ 34 且触及布林下轨止跌，反抽中轨止盈。

---

## 一键部署到 GitHub + `https://share.streamlit.io/`

### 第 1 步：推送到 GitHub
在 GitHub 新建一个仓库（例如 `a-share-quant`），然后在本地 `a_share_quant` 目录执行：
```powershell
git branch -M main
git remote add origin https://github.com/<你的用户名>/a-share-quant.git
git push -u origin main
```

### 第 2 步：在 `https://share.streamlit.io/` 上线
1. 登录 [https://share.streamlit.io/](https://share.streamlit.io/)，点击 **Create app** -> **Yup, I have an app**。
2. 选择你的仓库 `a-share-quant`，分支选 `main`，**Main file path** 填写：
   ```
   streamlit_app.py
   ```
3. 点击 **Deploy!**，等待约 1~2 分钟即可在线访问你的 30 万模拟盘看板！

### 第 3 步：确认每日自动运行（GitHub Actions）
- 仓库已内置 `.github/workflows/daily_paper_trade.yml`。
- 进入 GitHub 仓库的 **Actions** 页面，确认开启 Workflows，即可在每个交易日 15:15 自动全盘跑模拟盘并更新数据；也可以随时点击 **Run workflow** 手动触发一次。

---

## 本地运行

### 启动 Streamlit 云端同款看板
```powershell
cd a_share_quant
.\backend\.venv\Scripts\streamlit.exe run streamlit_app.py
```

### 启动本地 FastAPI + React 专业交易终端
```powershell
cd a_share_quant
.\start.ps1
```

### 手动执行一次每日全盘自动模拟盘
```powershell
cd a_share_quant
.\backend\.venv\Scripts\python.exe scripts\daily_auto_run.py
```
