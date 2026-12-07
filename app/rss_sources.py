"""
RSS 信源清单（国内 / 国际）。
新增站点：在 RSS_FEEDS 中追加一条 dict 即可（需含 id / label / region / url）。
"""

from __future__ import annotations

from typing import Literal, TypedDict


class FeedEntry(TypedDict, total=False):
    """单条 RSS 配置。"""

    id: str
    label: str
    region: Literal["domestic", "international"]
    url: str
    max_items: int
    # 主 URL 失败或为空时再尝试（如主 feed 被 CDN 403 时换镜像路径）
    alt_urls: list[str]


RSS_FEEDS: list[FeedEntry] = [
    # —— 国内 ——
    {
        "id": "qbitai",
        "label": "量子位",
        "region": "domestic",
        # /feed 在部分网络下被 SLT CDN 403；Atom 路径通常可用且条目带正确 link
        "url": "https://www.qbitai.com/feed/atom",
        "alt_urls": ["https://www.qbitai.com/feed"],
        "max_items": 30,
    },
    {"id": "36kr", "label": "36氪", "region": "domestic", "url": "https://www.36kr.com/feed", "max_items": 30},
    {"id": "leiphone", "label": "雷锋网", "region": "domestic", "url": "https://www.leiphone.com/feed"},
    {"id": "ithome", "label": "IT之家", "region": "domestic", "url": "https://www.ithome.com/rss/"},
    {
        "id": "ifanr",
        "label": "爱范儿",
        "region": "domestic",
        "url": "https://www.ifanr.com/feed",
        "max_items": 24,
    },
    {
        "id": "tmtpost",
        "label": "钛媒体",
        "region": "domestic",
        "url": "https://www.tmtpost.com/feed",
        "max_items": 24,
    },
    {
        "id": "sspai",
        "label": "少数派",
        "region": "domestic",
        "url": "https://sspai.com/feed",
        "max_items": 24,
    },
    {
        "id": "infoq_cn",
        "label": "InfoQ 中文",
        "region": "domestic",
        "url": "https://www.infoq.cn/feed",
        "max_items": 24,
    },
    {
        "id": "ruanyifeng",
        "label": "阮一峰周刊",
        "region": "domestic",
        "url": "https://www.ruanyifeng.com/blog/index.xml",
        "max_items": 10,
    },
    {
        "id": "phodal",
        "label": "Phodal",
        "region": "domestic",
        "url": "https://www.phodal.com/blog/feeds/rss/",
        "max_items": 12,
    },
    {
        "id": "appinn",
        "label": "小众软件",
        "region": "domestic",
        "url": "https://www.appinn.com/feed/",
        "max_items": 20,
    },
    {
        "id": "geekpark",
        "label": "极客公园",
        "region": "domestic",
        # 官方 /rss 当前不可用，使用可解析的公开镜像源
        "url": "https://plink.anyfeeder.com/geekpark",
        "max_items": 24,
    },
    {
        "id": "digitaling",
        "label": "数英",
        "region": "domestic",
        "url": "https://www.digitaling.com/rss",
        "max_items": 20,
    },
    {
        "id": "meituan_tech",
        "label": "美团技术团队",
        "region": "domestic",
        "url": "https://tech.meituan.com/feed/",
        "max_items": 20,
    },
    {
        "id": "coolshell",
        "label": "酷壳",
        "region": "domestic",
        "url": "https://coolshell.cn/feed",
        "max_items": 12,
    },
    {
        "id": "codingnow",
        "label": "云风的 BLOG",
        "region": "domestic",
        "url": "https://blog.codingnow.com/atom.xml",
        "max_items": 12,
    },
    {
        "id": "dbanotes",
        "label": "DBA Notes",
        "region": "domestic",
        "url": "https://dbanotes.net/feed",
        "max_items": 12,
    },
    {
        "id": "hellogithub",
        "label": "HelloGitHub",
        "region": "domestic",
        "url": "https://hellogithub.com/rss",
        "max_items": 12,
    },
    {
        "id": "oschina",
        "label": "开源中国",
        "region": "domestic",
        "url": "https://www.oschina.net/news/rss",
        "max_items": 32,
    },
    # —— 国际（英文为主）：一线科技媒体 + 官方 AI/芯片来源 ——
    {"id": "openai", "label": "OpenAI News", "region": "international", "url": "https://openai.com/blog/rss.xml"},
    {
        "id": "microsoft_ai",
        "label": "Microsoft AI",
        "region": "international",
        "url": "https://news.microsoft.com/source/topics/ai/feed/",
        "max_items": 24,
    },
    {
        "id": "nvidia_ai",
        "label": "NVIDIA AI",
        "region": "international",
        "url": "https://blogs.nvidia.com/blog/category/deep-learning/feed/",
        "max_items": 24,
    },
    {
        "id": "mit_tr_ai",
        "label": "MIT Tech Review · AI",
        "region": "international",
        "url": "https://www.technologyreview.com/topic/artificial-intelligence/feed/",
    },
    {"id": "wired_ai", "label": "Wired · AI", "region": "international", "url": "https://www.wired.com/feed/tag/ai/latest/rss"},
    {
        "id": "techcrunch_ai",
        "label": "TechCrunch · AI",
        "region": "international",
        "url": "https://techcrunch.com/category/artificial-intelligence/feed/",
    },
    {
        "id": "venturebeat_ai",
        "label": "VentureBeat · AI",
        "region": "international",
        "url": "https://venturebeat.com/category/ai/feed/",
        "max_items": 24,
    },
    {
        "id": "the_decoder",
        "label": "The Decoder",
        "region": "international",
        "url": "https://the-decoder.com/feed/",
        "max_items": 20,
    },
    {
        "id": "ieee_ai",
        "label": "IEEE Spectrum · AI",
        "region": "international",
        "url": "https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss",
        "max_items": 24,
    },
    {
        "id": "ars",
        "label": "Ars Technica",
        "region": "international",
        "url": "https://feeds.arstechnica.com/arstechnica/index",
        "max_items": 24,
    },
    {
        "id": "techmeme",
        "label": "Techmeme",
        "region": "international",
        "url": "https://www.techmeme.com/feed.xml",
        "max_items": 24,
    },
    {
        "id": "thenewstack",
        "label": "The New Stack",
        "region": "international",
        "url": "https://thenewstack.io/feed/",
        "max_items": 20,
    },
    {
        "id": "infoworld",
        "label": "InfoWorld",
        "region": "international",
        "url": "https://www.infoworld.com/feed/",
        "max_items": 20,
    },
    {
        "id": "sd_times",
        "label": "SD Times",
        "region": "international",
        "url": "https://sdtimes.com/feed/",
        "max_items": 20,
    },
    {
        "id": "stack_overflow_blog",
        "label": "Stack Overflow Blog",
        "region": "international",
        "url": "https://stackoverflow.blog/feed/",
        "max_items": 20,
    },
    {
        "id": "slashdot",
        "label": "Slashdot",
        "region": "international",
        "url": "http://rss.slashdot.org/Slashdot/slashdotMain",
        "max_items": 24,
    },
    {
        "id": "verge",
        "label": "The Verge",
        "region": "international",
        "url": "https://www.theverge.com/rss/index.xml",
        "max_items": 24,
    },
]


def feeds_by_region(region: Literal["domestic", "international"]) -> list[FeedEntry]:
    return [f for f in RSS_FEEDS if f["region"] == region]


def source_ids_for_region(region: Literal["domestic", "international"]) -> list[str]:
    return [f["id"] for f in feeds_by_region(region)]


def sources_manifest_for_api() -> dict[str, list[dict[str, str]]]:
    """供前端渲染子标签，不含 url。"""
    out: dict[str, list[dict[str, str]]] = {"domestic": [], "international": []}
    for f in RSS_FEEDS:
        out[f["region"]].append({"id": f["id"], "label": f["label"]})
    return out
