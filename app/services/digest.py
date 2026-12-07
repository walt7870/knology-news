"""每天把 GitHub 趋势日榜（及月榜新上榜仓库）的中文解读推送到飞书群机器人。

在 .env 配置 FEISHU_WEBHOOK（可选 FEISHU_SECRET）。定时更新跑完后调用 maybe_send_digest()：
北京时间落在 DIGEST_HOURS 的那次更新才推送，每天最多一次。

手动运行：python -m app.services.digest [--dry-run] [--force]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import logging
import re
import subprocess
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from app.config import (
    DIGEST_HOURS,
    FEISHU_APP_ID,
    FEISHU_APP_SECRET,
    FEISHU_CHAT_ID,
    FEISHU_LARK_AS,
    FEISHU_LARK_CHAT_ID,
    FEISHU_SECRET,
    FEISHU_WEBHOOK,
    LARK_CLI,
    PUBLIC_URL,
)
from app.repositories.db import (
    digest_sent,
    fetch_github_rows,
    get_repo_guide_states,
    get_repo_guides,
    init_db,
    mark_repos_pushed,
    record_digest,
)
from app.services.repo_guide import repo_key

log = logging.getLogger(__name__)
SH = ZoneInfo("Asia/Shanghai")


def _num(text: str | None) -> int:
    m = re.search(r"[\d,]+", text or "")
    return int(m.group(0).replace(",", "")) if m else 0


def _stars(text: str | None, prefix: str) -> str:
    n = _num(text)
    return f"{prefix} +{n:,} ★" if n else ""


def _md(text: str) -> str:
    """飞书 markdown 里会被当成格式或标签的字符做最小转义（代码块内不用）。"""
    return (
        (text or "")
        .replace("<", "＜")
        .replace(">", "＞")
        .replace("[", "［")
        .replace("]", "］")
        .replace("*", "＊")
        .replace("`", "'")
        .replace("\n", " ")
    )


def _code(cmds: list[str]) -> str:
    fence = "`" * 3
    body = "\n".join(c.replace(fence, "'" * 3) for c in cmds)
    return f"{fence}bash\n{body}\n{fence}"


def _panel(r: dict, g: dict, label: str, stars_prefix: str, detail: bool) -> dict:
    """单个仓库：收起时看名字和一句话，展开看怎么用。"""
    one = _md(g.get("one_liner") or r.get("description") or "暂无简介")
    meta = " · ".join(x for x in [r.get("language") or "", _stars(r.get("stars_today"), stars_prefix)] if x)
    title = f"**{label}{_md(r['repo_name'])}**　<font color='grey'>{_md(meta)}</font>\n{one}"
    parts = []
    if not g:
        parts.append("<font color='grey'>解读还没生成，下次更新后补上。</font>")
    if g.get("audience"):
        parts.append(f"**适合**　{_md(g['audience'])}")
    if detail and g.get("install"):
        parts.append("**安装**\n" + _code(g["install"][:2]))
    if detail and g.get("usage"):
        parts.append("**上手**\n" + "\n".join(f"{n}. {_md(x)}" for n, x in enumerate(g["usage"], 1)))
    if detail and g.get("notes"):
        parts.append("**注意**\n" + "\n".join(f"- {_md(x)}" for x in g["notes"][:2]))
    lic = g.get("license")
    parts.append(f"[打开仓库]({r['url']})" + (f"　<font color='grey'>许可证 {_md(lic)}</font>" if lic else ""))
    return {
        "tag": "collapsible_panel",
        "expanded": False,
        "header": {
            "title": {"tag": "markdown", "content": title},
            "vertical_align": "top",
            "icon": {"tag": "standard_icon", "token": "down-small-ccm_outlined", "size": "16px 16px"},
            "icon_position": "right",
            "icon_expanded_angle": -180,
        },
        "border": {"color": "grey", "corner_radius": "6px"},
        "padding": "4px 8px 4px 8px",
        "vertical_spacing": "8px",
        "elements": [{"tag": "markdown", "content": "\n\n".join(parts)}],
    }


def _section(title: str) -> dict:
    return {"tag": "markdown", "content": f"**{title}**", "margin": "8px 0 0 0"}


CARD_MAX_BYTES = 28000  # 飞书卡片上限约 30KB


def build_card(now: datetime) -> tuple[dict, list[str]]:
    daily = fetch_github_rows("daily")
    monthly = fetch_github_rows("monthly")
    keys = [k for k in (repo_key(r["url"]) for r in daily + monthly) if k]
    guides = get_repo_guides(keys)
    states = get_repo_guide_states(keys)

    pushed: list[str] = []
    day_rows = []
    for r in daily:
        key = repo_key(r["url"])
        day_rows.append((r, guides.get(key or "", {})))
        if key:
            pushed.append(key)
    # 月榜：只列以前没推送过的仓库，避免每天重复
    month_rows = []
    for r in monthly:
        key = repo_key(r["url"])
        if not key or key in pushed or (states.get(key) or {}).get("pushed_at"):
            continue
        month_rows.append((r, guides.get(key, {})))
        pushed.append(key)

    def assemble(detail_day: bool, detail_month: bool) -> dict:
        elements: list[dict] = []
        if day_rows:
            top_r, top_g = max(day_rows, key=lambda x: _num(x[0].get("stars_today")))
            focus = (
                "<font color='grey'>今日涨星最多</font>\n"
                f"**{_md(top_r['repo_name'])}**　{_stars(top_r.get('stars_today'), '今日')}\n"
                + _md(top_g.get("one_liner") or top_r.get("description") or "")
            )
            elements.append(
                {
                    "tag": "column_set",
                    "background_style": "turquoise-50",
                    "columns": [
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "padding": "8px 12px 8px 12px",
                            "elements": [{"tag": "markdown", "content": focus}],
                        }
                    ],
                }
            )
            elements.append(_section("日榜 · 点开看怎么用"))
            elements += [_panel(r, g, f"{r['rank']}. ", "今日", detail_day) for r, g in day_rows]
        if month_rows:
            elements.append(_section("月榜新上榜"))
            elements += [_panel(r, g, "", "本月", detail_month) for r, g in month_rows]
        elements.append(
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": "在资讯汇览查看全部"},
                "type": "primary_filled",
                "margin": "8px 0 0 0",
                "behaviors": [{"type": "open_url", "default_url": PUBLIC_URL.rstrip("/") + "/#github"}],
            }
        )
        elements.append(
            {
                "tag": "markdown",
                "content": "<font color='grey'>解读由 AI 根据仓库 README 整理，执行命令前请核对原仓库。</font>",
                "text_size": "notation",
            }
        )
        top = day_rows[0][0]["repo_name"] if day_rows else ""
        subtitle = f"日榜 {len(day_rows)} 个" + (f" · 月榜新上榜 {len(month_rows)} 个" if month_rows else "")
        return {
            "schema": "2.0",
            "config": {
                "width_mode": "default",
                "summary": {"content": f"GitHub 趋势日报：{top} 等 {len(day_rows)} 个仓库"},
            },
            "header": {
                "title": {"tag": "plain_text", "content": f"GitHub 趋势日报 · {now.month}月{now.day}日"},
                "subtitle": {"tag": "plain_text", "content": subtitle},
                "template": "turquoise",
            },
            "body": {
                "direction": "vertical",
                "padding": "12px 12px 16px 12px",
                "vertical_spacing": "8px",
                "elements": elements,
            },
        }

    # 超长时先收起月榜的详细用法，再收起日榜的；收起后仍有一句话和「适合」，详细用法看网站
    for detail in ((True, True), (True, False), (False, False)):
        card = assemble(*detail)
        if len(json.dumps(card, ensure_ascii=False).encode()) <= CARD_MAX_BYTES:
            break
    return card, pushed


def _check(data: dict) -> None:
    code = data.get("code", data.get("StatusCode", 0))
    if code != 0:
        raise RuntimeError(f"飞书返回 {code}: {data.get('msg') or data.get('StatusMessage')}")


def _configured() -> bool:
    return bool(FEISHU_LARK_CHAT_ID or FEISHU_WEBHOOK or (FEISHU_APP_ID and FEISHU_APP_SECRET and FEISHU_CHAT_ID))


def send_card_via_lark_cli(card: dict, day: str) -> None:
    """用服务器上已登录的 lark-cli 发送；幂等键按日期，同一天重复调用不会重复发。"""
    cmd = [
        LARK_CLI, "im", "+messages-send",
        "--chat-id", FEISHU_LARK_CHAT_ID,
        "--as", FEISHU_LARK_AS,
        "--msg-type", "interactive",
        "--content", json.dumps(card, ensure_ascii=False),
        "--idempotency-key", f"gh-digest-{day}",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    try:
        data = json.loads(out.stdout)
    except ValueError:
        data = {}
    if out.returncode != 0 or not data.get("ok"):
        err = data.get("error") or (out.stderr or out.stdout)[-300:]
        raise RuntimeError(f"lark-cli 发送失败: {err}")


def send_card_as_app(card: dict) -> None:
    t = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": FEISHU_APP_ID, "app_secret": FEISHU_APP_SECRET},
        timeout=20,
    )
    t.raise_for_status()
    td = t.json()
    _check(td)
    r = requests.post(
        "https://open.feishu.cn/open-apis/im/v1/messages",
        params={"receive_id_type": "chat_id"},
        headers={"Authorization": f"Bearer {td['tenant_access_token']}"},
        json={"receive_id": FEISHU_CHAT_ID, "msg_type": "interactive", "content": json.dumps(card, ensure_ascii=False)},
        timeout=20,
    )
    _check(r.json())


def send_card(card: dict, day: str = "") -> None:
    if FEISHU_LARK_CHAT_ID:
        send_card_via_lark_cli(card, day or datetime.now(SH).strftime("%Y-%m-%d"))
        return
    if not FEISHU_WEBHOOK:
        send_card_as_app(card)
        return
    body: dict = {"msg_type": "interactive", "card": card}
    if FEISHU_SECRET:
        ts = str(int(time.time()))
        sign = hmac.new(f"{ts}\n{FEISHU_SECRET}".encode(), digestmod=hashlib.sha256).digest()
        body.update(timestamp=ts, sign=base64.b64encode(sign).decode())
    r = requests.post(FEISHU_WEBHOOK, json=body, timeout=20)
    r.raise_for_status()
    _check(r.json())


def maybe_send_digest(force: bool = False, dry_run: bool = False) -> dict:
    now = datetime.now(SH)
    day = now.strftime("%Y-%m-%d")
    if not dry_run:
        if not _configured():
            return {"skipped": "飞书未配置（FEISHU_LARK_CHAT_ID、FEISHU_WEBHOOK 或 FEISHU_APP_ID/SECRET/CHAT_ID）"}
        if not force and now.hour not in DIGEST_HOURS:
            return {"skipped": f"{now.hour} 点不在推送时段 {DIGEST_HOURS}"}
        if not force and digest_sent(day):
            return {"skipped": "今天已推送"}
    card, pushed = build_card(now)
    if dry_run:
        return {"dry_run": True, "card": card}
    send_card(card, day)
    mark_repos_pushed(pushed)
    record_digest(day, len(pushed))
    log.info("飞书日报已推送：%s 个仓库", len(pushed))
    return {"sent": True, "repos": len(pushed)}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="推送 GitHub 趋势日报到飞书")
    ap.add_argument("--dry-run", action="store_true", help="只打印卡片 JSON，不发送")
    ap.add_argument("--force", action="store_true", help="忽略推送时段和当天是否已推送")
    a = ap.parse_args()
    init_db()
    print(json.dumps(maybe_send_digest(a.force, a.dry_run), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
