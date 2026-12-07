# 资讯汇览（knology-news）— 科技 / AI 资讯与 GitHub 趋势

线上地址：<https://www.niuwancheng.cn/knology-news/>

定时从 RSS 拉取 **国内**、**国际（英文为主）** 资讯，并解析 **GitHub Trending 多周期榜单**，写入 **SQLite**（默认保留 **5** 天）。前端为单页：主标签 **国内 / 国际 / GitHub 趋势**，国内与国际下按信源分子标签，并按页加载以避免一次性暴露全部保留期数据。信源清单维护在 **`app/rss_sources.py`** 的 `RSS_FEEDS`（增删改 id、label、region、url 即可）。

## 快速部署

```bash
git clone https://github.com/walt7870/knology-news.git
cd knology-news
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # 按需编辑 UPDATE_TOKEN 等
python update_data.py         # 首次拉取数据，生成 data.db
uvicorn main:app --host 0.0.0.0 --port 8000
```

浏览器访问 `http://localhost:8000/knology-news/`（应用与前端使用固定子路径 `/knology-news`，与 nginx 一致）。登录页位于 `/knology-news/login`，支持用户名注册和登录，成功后设置 HttpOnly 会话 Cookie。`LOGIN_PASSWORD` 仅用于兼容旧口令登录；首页与资讯查询 API 公开访问。

Python 版本需为 **3.10 或更新版本**。运行数据、用户信息、环境文件与虚拟环境均不提交到仓库，首次启动会自动初始化数据库。

### nginx 配置

生产使用的完整配置见 [`deploy/nginx-news.locations`](deploy/nginx-news.locations)：静态页与资源由 nginx 直接提供并带安全响应头，其余转给本服务。最小反代示例：

```nginx
location /knology-news/ {
    proxy_pass http://127.0.0.1:8882/knology-news/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

本服务：`uvicorn main:app --host 127.0.0.1 --port 8882`，systemd 示例见 [`deploy/knology-news.service`](deploy/knology-news.service)。若需其它路径，请同步修改 `app/config.py` 中 `URL_PREFIX`、两个 HTML 页面及前端脚本中的路径配置。

### SSH 发布

`dep.sh` 先把远端代码和数据库快照到 `<REMOTE_DIR>_backups/`，再用 rsync 同步代码，安装依赖、检查 Python 编译、重启已有 systemd 服务，并在健康检查通过后校验和重载 nginx。服务器需预先配置 Python、systemd 服务和 nginx，脚本不会创建这些配置。

```bash
REMOTE_HOST=user@your-server ./dep.sh
```

可用 `REMOTE_DIR`、`SERVICE_NAME`、`HEALTH_URL`、`BACKUP_DIR`、`KEEP_BACKUPS`（默认保留最近 5 份）覆盖默认远端目录 `/opt/demo/knology_news`、服务 `knology-news.service`、内部健康地址与快照目录。同步使用 `--delete`，但会保留被排除的环境文件、数据库与虚拟环境。

## 目录结构

```text
app/
  main.py                 # FastAPI 路由与静态资源挂载
  config.py               # 路径、保留期、GitHub/RSS 配置
  rss_sources.py          # RSS 信源清单
  repositories/db.py      # SQLite 初始化、迁移与查询
  services/               # 抓取、更新时间格式化、更新编排
static/
  index.html
  login.html
  assets/css/app.css
  assets/js/app.js
main.py                   # 兼容 uvicorn main:app
update_data.py            # 兼容 cron 入口
dep.sh                    # SSH / rsync 发布入口
deploy/                   # systemd 示例
tests/                    # 单元测试
```

## 定时更新（cron 示例）

每 30 分钟拉一次（按负载自行调整）：

```cron
*/30 * * * * cd /path/to/knology-news && .venv/bin/python update_data.py >> /var/log/tech_news.log 2>&1
```

## GitHub 趋势解读与飞书日报（可选）

- **用法解读**：每次定时更新后，对日榜和月榜里新上榜的仓库读取 README 和仓库信息，调用大模型整理成中文卡片：是什么、适合谁、安装命令、上手步骤、最小示例、注意事项。同一个仓库只解读一次，失败的最多重试 3 次。网页 GitHub 标签下每个仓库可以展开「怎么用」查看。需要在 `.env` 配置 `AI_BASE_URL`、`AI_API_KEY`（Anthropic Messages 兼容接口）。
- **飞书日报**：北京时间 `DIGEST_HOURS`（默认 7 点）那次更新后，往飞书群机器人推送一张卡片：日榜 10 个仓库的一句话解读和安装命令，加上以前没推过的月榜仓库。每天最多一次。需要配置 `FEISHU_WEBHOOK`，机器人开了签名校验时再配 `FEISHU_SECRET`。
- 两者都没配置时自动跳过，不影响抓取。手动运行：

```bash
.venv/bin/python -m app.services.repo_guide --limit 3        # 生成待解读仓库中的 3 个
.venv/bin/python -m app.services.repo_guide --repo owner/name # 重新解读某个仓库
.venv/bin/python -m app.services.digest --dry-run            # 只打印今天的卡片 JSON
.venv/bin/python -m app.services.digest --force              # 立即推送一次
```

解读由模型根据 README 整理，页面和卡片上都注明了「执行命令前请核对原仓库」。README 作为资料交给模型，提示词要求忽略其中的指令；页面按纯文本转义展示。

## API

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/knology-news/api/health` | 健康检查 |
| GET | `/knology-news/api/stats` | 库内条数、最新 GitHub 批次时间 |
| GET | `/knology-news/api/sources` | 信源 id / 标签（供前端子标签），不含 RSS URL |
| GET | `/knology-news/api/news?region=domestic\|international&page=1&page_size=36` | 分页资讯列表；可选 `source_id=<信源id>` 筛选单源；返回 `total` / `has_more` |
| GET | `/knology-news/api/github/trending?period=daily` | 单周期榜单；`period` 可为 `daily` / `weekly` / `monthly` / `quarterly` / `yearly`；不传则保留旧版 `by_period` 全量返回 |
| POST | `/knology-news/api/update` | 触发全量更新；同一时间只跑一次（否则 409），两次间隔至少 `UPDATE_MIN_INTERVAL` 秒（默认 900，否则 429 并带 `Retry-After`）；配置了 `UPDATE_TOKEN` 时需头 `X-Update-Token` |
| GET | `/knology-news/api/auth/status` | 登录/注册开关状态；兼容旧 `LOGIN_PASSWORD` 口令模式 |
| GET | `/knology-news/api/auth/me` | 当前会话用户 |
| POST | `/knology-news/api/auth/register` | JSON `{"username":"…","password":"…"}`，注册成功后设置会话 Cookie |
| POST | `/knology-news/api/auth/login` | JSON `{"username":"…","password":"…"}`，校验通过后设置会话 Cookie；留空 `username` 可兼容旧口令模式 |
| POST | `/knology-news/api/auth/logout` | 清除会话 Cookie |

## 自定义信源

编辑 **`app/rss_sources.py`** 中 `RSS_FEEDS`：每条需含 `id`（英文标识）、`label`（界面显示）、`region`（`domestic` 或 `international`）、`url`（RSS 地址），可选 `max_items`、`alt_urls`（备用地址）、`pubdate_tz`（源站把本地时间错标为 GMT 时按该时区重新解释，如 InfoQ 中文）。修改时间规则后可运行 `python scripts/renormalize_times.py` 重算已入库数据。GitHub 趋势在更新脚本中会抓取 **日/周/月**（trending 页）及 **季/年**（Search API，可选 `GITHUB_TOKEN`）；基础 URL 见 **`app/config.py`** 中 `GITHUB_TRENDING_BASE`。

量子位官方 RSS 若被 CDN 拦截，会自动用 `QBITAI_API_URL` 指向的 WordPress REST API 补齐。

默认国内信源包括量子位、36氪、雷锋网、IT之家、爱范儿、钛媒体、少数派、InfoQ 中文、阮一峰周刊、Phodal、小众软件、极客公园、美团技术团队、云风的 BLOG、HelloGitHub、开源中国。列表接口只会返回当前启用信源的数据，已移除信源的历史数据不会在页面中呈现。

默认国际信源按“主流科技媒体 + 权威 AI/芯片官方来源 + 热门开发者/AI 资讯”维护，当前包括 OpenAI、Microsoft AI、NVIDIA AI、MIT Technology Review、WIRED、TechCrunch AI、VentureBeat AI、The Decoder、IEEE Spectrum、Ars Technica、Techmeme、The New Stack、InfoWorld、Stack Overflow Blog、Slashdot、The Verge。当前生产网络持续不可抓取的来源不放入默认清单。

### 抓取诊断

```bash
python scripts/check_sources.py
python scripts/check_sources.py --only qbitai dbanotes
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

诊断脚本只读请求源站并输出 HTTP 状态、最终地址和有效条目数，不写数据库。应同时在本机和生产网络运行，再结合定时任务日志判断；单次超时或 429 不代表源站失效。备用 RSS 地址会在主地址请求失败、返回 HTML 或没有有效条目时继续尝试。清理依据见 [2026-10-03 信源诊断记录](docs/source-audit-2026-10-03.md) 和 [2026-12-07 复查](docs/source-audit-2026-12-07.md)。

## 说明

- 公开部署时建议设置 `UPDATE_TOKEN`：设置后页面对访客隐藏「同步」按钮，持有口令的人可以这样触发：`curl -X POST -H "X-Update-Token: <口令>" https://<域名>/knology-news/api/update`。
- 列表按发布时间倒序（无发布时间时用链接中的日期或首次入库时间）；保留期按「最近一次仍出现在 RSS 中」计算，更新频率低的博客也不会被清空。
- GitHub 页面结构可能变更，若解析失败请检查 `app/services/fetch_github.py` 中的选择器。
- 请遵守各站点 robots / 使用条款；RSS 优先于整站爬取。

## 安全措施

- 服务只监听 `127.0.0.1`，由 nginx 对外；nginx 给页面与静态资源加 CSP（脚本、样式只允许同源，页面不含内联脚本和样式）、`X-Frame-Options`、`X-Content-Type-Options`、`Referrer-Policy`。
- 登录每个来源 IP 5 分钟内最多 10 次，注册每小时最多 5 次，超出返回 429。来源 IP 只在请求来自本机反代时才取 `X-Real-IP`。
- 会话 Cookie 为 `HttpOnly`、`SameSite=Lax`，HTTPS 下带 `Secure`；库里只存会话令牌的哈希，密码用 PBKDF2-SHA256。
- 跨站只开放只读的 GET 接口；手动更新同一时间只跑一次，并有最短间隔。
- 前端插入的第三方 RSS 标题和链接都转义，链接只放行 http(s)。

## 许可

[MIT](LICENSE)
