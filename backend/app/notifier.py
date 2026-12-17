import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def _post_json(url: str, payload: Dict[str, Any], timeout: int = 10) -> Tuple[bool, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            return True, body[:200]
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:160]}"
    except Exception as exc:
        return False, str(exc)


def _post_form(url: str, params: Dict[str, str], timeout: int = 10) -> Tuple[bool, str]:
    data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            return True, body[:200]
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:160]}"
    except Exception as exc:
        return False, str(exc)


class NotifierManager:
    """
    V3.0 全渠道手机端实时推送引擎（零外部依赖）：
    自动支持 5 大主流免费渠道（配置任意一个或多个即可同时推送）：
    1. WECHAT_WORK_WEBHOOK : 企业微信群机器人（可绑定个人微信直收）
    2. SERVERCHAN_SENDKEY  : Server酱（最极简个人微信推送）
    3. FEISHU_WEBHOOK      : 飞书自定义机器人
    4. DINGTALK_WEBHOOK    : 钉钉自定义机器人
    5. TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID : Telegram 机器人
    """

    def __init__(self, overrides: Optional[Dict[str, str]] = None) -> None:
        env = dict(os.environ)
        if overrides:
            for k, v in overrides.items():
                if v and v.strip():
                    env[k] = v.strip()

        self.wechat_work_webhook = env.get("WECHAT_WORK_WEBHOOK", "").strip()
        self.serverchan_sendkey = env.get("SERVERCHAN_SENDKEY", "").strip()
        self.feishu_webhook = env.get("FEISHU_WEBHOOK", "").strip()
        self.dingtalk_webhook = env.get("DINGTALK_WEBHOOK", "").strip()
        self.telegram_token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_chat_id = env.get("TELEGRAM_CHAT_ID", "").strip()

    def configured_channels(self) -> List[str]:
        channels: List[str] = []
        if self.wechat_work_webhook:
            channels.append("企业微信")
        if self.serverchan_sendkey:
            channels.append("Server酱(微信)")
        if self.feishu_webhook:
            channels.append("飞书")
        if self.dingtalk_webhook:
            channels.append("钉钉")
        if self.telegram_token and self.telegram_chat_id:
            channels.append("Telegram")
        return channels

    def send_markdown(self, title: str, markdown_body: str) -> Dict[str, Any]:
        """向所有已配置的手机推送渠道广播 Markdown 消息。"""
        results: List[Dict[str, Any]] = []

        if self.wechat_work_webhook:
            # 企业微信单条 markdown 限制约 4096 字节
            content = f"## {title}\n{markdown_body}"[:3800]
            ok, msg = _post_json(
                self.wechat_work_webhook,
                {"msgtype": "markdown", "markdown": {"content": content}},
            )
            results.append({"channel": "企业微信", "ok": ok, "detail": msg})

        if self.serverchan_sendkey:
            url = f"https://sctapi.ftqq.com/{self.serverchan_sendkey}.send"
            ok, msg = _post_form(url, {"title": title[:100], "desp": markdown_body[:15000]})
            results.append({"channel": "Server酱(微信)", "ok": ok, "detail": msg})

        if self.feishu_webhook:
            plain = markdown_body.replace("### ", "").replace("#### ", "").replace("**", "")
            ok, msg = _post_json(
                self.feishu_webhook,
                {
                    "msg_type": "interactive",
                    "card": {
                        "header": {
                            "title": {"tag": "plain_text", "content": title},
                            "template": "red",
                        },
                        "elements": [
                            {"tag": "markdown", "content": plain[:3800]},
                        ],
                    },
                },
            )
            results.append({"channel": "飞书", "ok": ok, "detail": msg})

        if self.dingtalk_webhook:
            ok, msg = _post_json(
                self.dingtalk_webhook,
                {
                    "msgtype": "markdown",
                    "markdown": {"title": title, "text": f"### {title}\n{markdown_body}"[:3800]},
                },
            )
            results.append({"channel": "钉钉", "ok": ok, "detail": msg})

        if self.telegram_token and self.telegram_chat_id:
            url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
            plain = f"【{title}】\n\n" + markdown_body.replace("### ", "").replace("#### ", "").replace("**", "")
            ok, msg = _post_json(
                url,
                {
                    "chat_id": self.telegram_chat_id,
                    "text": plain[:4000],
                    "disable_web_page_preview": True,
                },
            )
            results.append({"channel": "Telegram", "ok": ok, "detail": msg})

        return {
            "sent_count": len(results),
            "success_count": sum(1 for r in results if r["ok"]),
            "results": results,
        }


def build_intraday_alert_markdown(
    state: Dict[str, Any],
    session_label: str = "盘中巡航",
) -> Optional[str]:
    """
    构建盘中实战预警消息：
    包含：今日新成交动作、持仓逼近止损/止盈告警、以及高分多策略共振机会。
    若均无重要异动则返回 None（避免打扰）。
    """
    acc = state.get("account", {})
    sentiment = state.get("sentiment", {})
    positions = state.get("positions", [])
    logs = state.get("run_logs", [])
    resonance = state.get("resonance_opportunities", [])

    latest_actions = logs[0].get("actions", []) if logs else []
    has_trade_action = any(
        ("买入" in a or "卖出" in a) for a in latest_actions
    )

    risk_alerts: List[str] = []
    for p in positions:
        price = float(p.get("last_price", 0))
        sl = p.get("stop_loss")
        tp = p.get("take_profit")
        if sl and price <= float(sl) * 1.015:
            risk_alerts.append(
                f"- ⚠️ **{p['name']}({p['symbol']})** 现价 `¥{price:.2f}` 逼近止损线 `¥{sl:.2f}`（状态：{p.get('risk_stage', '')}）"
            )
        elif tp and price >= float(tp) * 0.985:
            risk_alerts.append(
                f"- 🎯 **{p['name']}({p['symbol']})** 现价 `¥{price:.2f}` 接近止盈目标 `¥{tp:.2f}`"
            )

    top_resonance = [r for r in resonance if r.get("is_resonance") or r.get("composite_score", 0) >= 85][:3]

    if not has_trade_action and not risk_alerts and not top_resonance:
        return None

    lines = [
        f"**时段**：{session_label} ({acc.get('last_run_date', '--')})",
        f"**情绪周期**：{sentiment.get('temperature', '--')}分 · {sentiment.get('phase_name', '--')}（涨停{sentiment.get('limit_up_count', 0)} / 跌停{sentiment.get('limit_down_count', 0)}）",
        f"**模拟盘总资产**：`¥{acc.get('total_equity', 300000):,.2f}`（累计 `{acc.get('total_return_pct', 0):+.2f}%`）",
        "",
    ]

    if has_trade_action:
        lines.append("#### ⚡ 本次自动调仓成交")
        for a in latest_actions:
            lines.append(f"- {a}")
        lines.append("")

    if risk_alerts:
        lines.append("#### 🚨 持仓风控预警")
        lines.extend(risk_alerts)
        lines.append("")

    if top_resonance:
        lines.append("#### 🔥 高分多策略共振雷达")
        for r in top_resonance:
            lines.append(
                f"- **{r['name']}({r['symbol']})** [{r.get('tags', '')}] | 综合分 `{r['composite_score']}` | 现价 `¥{r['price']:.2f}` / 止损 `¥{r['stop_loss']}`"
            )

    return "\n".join(lines)
