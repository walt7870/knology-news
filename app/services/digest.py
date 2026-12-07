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
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from app.config import (
    DIGEST_HOURS,
    FEISHU_APP_ID,
    FEISHU_APP_SECRET,
    FEISHU_CHAT_ID,
    FEISHU_SECRET,
    FEISHU_WEBHOOK,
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


def _stars(text: str | None, prefix: str) -> str:
    m = re.search(r"[\d,]+", text or "")
    return f"{prefix} +{m.group(0)} ★" if m else ""


def _md(text: str) -> str:
    """飞书 lark_md 里会被当成格式的字符做最小转义。"""
    return (text or "").replace("[", "［").replace("]", "］").replace("*", "＊").replace("\n", " ")


def _how(guide: dict) -> str:
    if guide.get("install"):
        return "安装：" + _md(guide["install"][0])
    if guide.get("usage"):
        return "上手：" + _md(guide["usage"][0])
    return ""


def build_card(now: datetime) -> tuple[dict, list[str]]:
    daily = fetch_github_rows("daily")
    monthly = fetch_github_rows("monthly")
    keys = [k for k in (repo_key(r["url"]) for r in daily + monthly) if k]
    guides = get_repo_guides(keys)
    states = get_repo_guide_states(keys)

    elements: list[dict] = []
    pushed: list[str] = []

    lines = []
    for r in daily:
        key = repo_key(r["url"])
        g = guides.get(key or "", {})
        head = f"**{r['rank']}. [{_md(r['repo_name'])}]({r['url']})**"
        meta = " · ".join(x for x in [r.get("language") or "", _stars(r.get("stars_today"), "今日")] if x)
        block = [head + (f"　{meta}" if meta else "")]
        block.append(_md(g.get("one_liner") or r.get("description") or "（暂无简介）"))
        how = _how(g)
        if how:
            block.append(how)
        lines.append("\n".join(block))
        if key:
            pushed.append(key)
    if lines:
        elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "\n\n".join(lines)}})

    # 月榜：只列以前没推送过的仓库，避免每天重复
    fresh = []
    for r in monthly:
        key = repo_key(r["url"])
        if not key or key in pushed or (states.get(key) or {}).get("pushed_at"):
            continue
        g = guides.get(key, {})
        fresh.append(
            f"**[{_md(r['repo_name'])}]({r['url']})** {_stars(r.get('stars_today'), '本月')}\n"
            + _md(g.get("one_liner") or r.get("description") or "（暂无简介）")
        )
        pushed.append(key)
    if fresh:
        elements.append({"tag": "hr"})
        elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "**月榜新上榜**\n\n" + "\n\n".join(fresh)}})

    elements.append({"tag": "hr"})
    elements.append(
        {
            "tag": "action",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "查看完整用法解读"},
                    "type": "primary",
                    "url": PUBLIC_URL.rstrip("/") + "/#github",
                }
            ],
        }
    )
    elements.append(
        {"tag": "note", "elements": [{"tag": "plain_text", "content": "解读由 AI 根据仓库 README 整理，执行命令前请核对原仓库。"}]}
    )
    card = {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": f"GitHub 趋势日报 · {now.month}月{now.day}日"},
            "template": "turquoise",
        },
        "elements": elements,
    }
    return card, pushed


def _check(data: dict) -> None:
    code = data.get("code", data.get("StatusCode", 0))
    if code != 0:
        raise RuntimeError(f"飞书返回 {code}: {data.get('msg') or data.get('StatusMessage')}")


def _configured() -> bool:
    return bool(FEISHU_WEBHOOK or (FEISHU_APP_ID and FEISHU_APP_SECRET and FEISHU_CHAT_ID))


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


def send_card(card: dict) -> None:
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
            return {"skipped": "飞书未配置（FEISHU_WEBHOOK 或 FEISHU_APP_ID/SECRET/CHAT_ID）"}
        if not force and now.hour not in DIGEST_HOURS:
            return {"skipped": f"{now.hour} 点不在推送时段 {DIGEST_HOURS}"}
        if not force and digest_sent(day):
            return {"skipped": "今天已推送"}
    card, pushed = build_card(now)
    if dry_run:
        return {"dry_run": True, "card": card}
    send_card(card)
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
