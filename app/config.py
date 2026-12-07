import os
from pathlib import Path

from dotenv import load_dotenv

# 先读项目目录下的 .env（不覆盖已有环境变量），命令行脚本单独运行时也能拿到配置
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(BASE_DIR)))
DB_PATH = DATA_DIR / "data.db"
RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", "5"))
UPDATE_TOKEN = os.environ.get("UPDATE_TOKEN", "")
# POST /api/update 两次全量抓取之间的最短间隔（秒），防止被反复触发
UPDATE_MIN_INTERVAL = int(os.environ.get("UPDATE_MIN_INTERVAL", "900"))
# 可选：网页登录口令；设置后登录页可写入会话 Cookie（见 POST /api/auth/login）
LOGIN_PASSWORD = os.environ.get("LOGIN_PASSWORD", "")

# 与 nginx 反代子路径一致（写死，勿改环境变量）
URL_PREFIX = "/knology-news"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)

# 可选：覆盖量子位 RSS URL（官方 /feed 或 /feed/atom 在你所在网络 403 时，可填自建 RSSHub 等）
QBITAI_RSS_URL = os.environ.get("QBITAI_RSS_URL", "").strip()
# 量子位 RSS 被 CDN 拦截时，优先用 WordPress REST API 兜底。
QBITAI_API_URL = os.environ.get(
    "QBITAI_API_URL",
    "https://www.qbitai.com/wp-json/wp/v2/posts",
).strip()

# RSS 信源清单见 app/rss_sources.py（RSS_FEEDS）

# GitHub 趋势：日/周/月为 trending 页；季/年榜用 Search API（新建仓库 + 按星标排序）
GITHUB_TRENDING_BASE = "https://github.com/trending"
GITHUB_TOP_N = 10
# 可选：提高 api.github.com 搜索接口额度
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

# ---------- 仓库「怎么用」解读（Anthropic Messages 兼容接口，如公司 Sub2API）----------
AI_BASE_URL = os.environ.get("AI_BASE_URL", "").strip()
AI_API_KEY = os.environ.get("AI_API_KEY", "").strip()
AI_MODEL = os.environ.get("AI_MODEL", "claude-sonnet-5-5").strip()
# anthropic：POST /v1/messages；openai：POST /v1/chat/completions（星罗、DeepSeek 等 OpenAI 兼容接口）
AI_API_STYLE = os.environ.get("AI_API_STYLE", "anthropic").strip().lower()
# 对哪些榜单的仓库生成解读、每次最多生成多少个、失败最多重试几次
GUIDE_PERIODS = [p.strip() for p in os.environ.get("GUIDE_PERIODS", "daily,monthly").split(",") if p.strip()]
GUIDE_MAX_PER_RUN = int(os.environ.get("GUIDE_MAX_PER_RUN", "25"))
GUIDE_MAX_ATTEMPTS = int(os.environ.get("GUIDE_MAX_ATTEMPTS", "3"))

# ---------- 飞书群机器人每日摘要 ----------
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK", "").strip()
# 机器人开启「签名校验」时填写
FEISHU_SECRET = os.environ.get("FEISHU_SECRET", "").strip()
# 或者用自建应用的机器人直接发到指定会话（群或与机器人的单聊，chat_id 为 oc_ 开头）
FEISHU_APP_ID = os.environ.get("FEISHU_APP_ID", "").strip()
FEISHU_APP_SECRET = os.environ.get("FEISHU_APP_SECRET", "").strip()
FEISHU_CHAT_ID = os.environ.get("FEISHU_CHAT_ID", "").strip()
# 或者调用服务器上已授权的 lark-cli 发送（可用用户身份发到自己的会话）
FEISHU_LARK_CHAT_ID = os.environ.get("FEISHU_LARK_CHAT_ID", "").strip()
FEISHU_LARK_AS = os.environ.get("FEISHU_LARK_AS", "user").strip()
LARK_CLI = os.environ.get("LARK_CLI", "lark-cli").strip()
# 北京时间几点的那次定时更新后推送（逗号分隔），每天最多推一次
DIGEST_HOURS = [int(h) for h in os.environ.get("DIGEST_HOURS", "7").split(",") if h.strip()]
PUBLIC_URL = os.environ.get("PUBLIC_URL", "https://www.niuwancheng.cn/knology-news/").strip()
