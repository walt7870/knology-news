import logging
import os
import hashlib
import hmac
import re
import secrets
import threading
from collections import defaultdict, deque
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

from fastapi import APIRouter, Cookie, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import BASE_DIR, LOGIN_PASSWORD, UPDATE_MIN_INTERVAL, UPDATE_TOKEN, URL_PREFIX
from app.repositories.db import (
    create_user,
    create_user_session,
    delete_user_session,
    fetch_github_rows,
    get_repo_guides,
    fetch_news_page,
    fetch_user_by_session,
    find_user_by_username,
    init_db,
    mark_user_login,
    prune_expired_sessions,
    stats,
)
from app.rss_sources import source_ids_for_region, sources_manifest_for_api
from app.services.repo_guide import repo_key
from app.services.time_display import enrich_github_item, enrich_news_item, enrich_stats, format_shenzhen
from app.services.update_data import run_all

GITHUB_UI_PERIODS = (
    "daily",
    "weekly",
    "monthly",
    "quarterly",
    "yearly",
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


# 注意：不要在此设置 root_path。nginx 把完整路径传到后端时，用 include_router(prefix=) 即可；
# 若再设 root_path，Starlette 会先剥掉前缀再匹配，会导致 404。
app = FastAPI(
    title="资讯汇览",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    # 只读资讯接口允许跨站读取；写操作与登录不开放跨站
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_credentials=False,
)

STATIC_DIR = BASE_DIR / "static"
app.mount(
    f"{URL_PREFIX}/assets",
    StaticFiles(directory=STATIC_DIR / "assets"),
    name="assets",
)
router = APIRouter()

SESSION_COOKIE = "knology_session"
SESSION_MAX_AGE = 7 * 24 * 3600


class LoginBody(BaseModel):
    username: str = ""
    password: str = ""


class RegisterBody(BaseModel):
    username: str = ""
    password: str = ""


USERNAME_RE = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{2,31}$")
PASSWORD_SCHEME = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 260_000


def _utc_now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _utc_string(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        PASSWORD_ITERATIONS,
    ).hex()
    return f"{PASSWORD_SCHEME}${PASSWORD_ITERATIONS}${salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations_s, salt, digest = stored.split("$", 3)
        if scheme != PASSWORD_SCHEME:
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("ascii"),
            int(iterations_s),
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _legacy_session_value() -> str:
    """旧口令模式的会话值由口令派生，客户端无法伪造；改口令即令旧会话失效。"""
    sig = hmac.new(LOGIN_PASSWORD.encode("utf-8"), b"knology-legacy-session", "sha256").hexdigest()
    return "legacy." + sig


def _is_legacy_session(value: str) -> bool:
    return bool(LOGIN_PASSWORD) and hmac.compare_digest(value.encode("utf-8"), _legacy_session_value().encode("utf-8"))


def _public_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "created_at": user.get("created_at"),
        "last_login_at": user.get("last_login_at"),
    }


class _RateLimiter:
    """进程内滑动窗口限流（单 worker 部署足够；多 worker 需换成共享存储）。"""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> int:
        """未超限返回 0 并记一次；超限返回需等待的秒数。"""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, int(q[0] + self.window - now))
            q.append(now)
            if len(self._hits) > 10_000:
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return 0


_login_limiter = _RateLimiter(limit=10, window_seconds=300)
_register_limiter = _RateLimiter(limit=5, window_seconds=3600)
_TRUSTED_PROXIES = {"127.0.0.1", "::1"}


def _client_ip(request: Request) -> str:
    """仅当请求来自本机反代时才信任 X-Real-IP（nginx 用 $remote_addr 覆盖，客户端无法伪造）。"""
    peer = request.client.host if request.client else ""
    if peer in _TRUSTED_PROXIES:
        real = request.headers.get("x-real-ip", "").strip()
        if real:
            return real
    return peer or "unknown"


def _enforce(limiter: _RateLimiter, request: Request) -> None:
    wait = limiter.check(_client_ip(request))
    if wait:
        raise HTTPException(429, "too many attempts", headers={"Retry-After": str(wait)})


def _is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    peer = request.client.host if request.client else ""
    return peer in _TRUSTED_PROXIES and request.headers.get("x-forwarded-proto", "") == "https"


def _issue_session_response(user: dict, secure: bool) -> JSONResponse:
    prune_expired_sessions()
    token = secrets.token_urlsafe(32)
    expires_at = _utc_now_dt() + timedelta(seconds=SESSION_MAX_AGE)
    create_user_session(user["id"], _token_hash(token), _utc_string(expires_at))
    mark_user_login(user["id"])
    r = JSONResponse({"ok": True, "user": _public_user(user)})
    r.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path=URL_PREFIX,
    )
    return r


@router.get("/api/health")
def health():
    return {"ok": True}


@router.get("/api/auth/status")
def api_auth_status():
    return {
        "login_enabled": True,
        "register_enabled": True,
        "legacy_password_enabled": bool(LOGIN_PASSWORD),
        "sync_requires_token": bool(UPDATE_TOKEN),
    }


@router.get("/api/auth/me")
def api_auth_me(knology_session: str | None = Cookie(None, alias=SESSION_COOKIE)):
    if not knology_session:
        return {"authenticated": False, "user": None}
    if _is_legacy_session(knology_session):
        return {"authenticated": True, "user": {"id": 0, "username": "legacy"}}
    user = fetch_user_by_session(_token_hash(knology_session))
    if not user:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": _public_user(user)}


@router.post("/api/auth/register")
def api_auth_register(body: RegisterBody, request: Request):
    _enforce(_register_limiter, request)
    username = body.username.strip()
    password = body.password
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(400, "username must be 3-32 characters: letters, numbers, _, ., -")
    if len(password) < 8:
        raise HTTPException(400, "password must be at least 8 characters")
    try:
        user = create_user(username, _hash_password(password))
    except ValueError:
        raise HTTPException(409, "username already exists") from None
    return _issue_session_response(user, _is_https(request))


@router.post("/api/auth/login")
def api_auth_login(body: LoginBody, request: Request):
    _enforce(_login_limiter, request)
    username = body.username.strip()
    password = body.password
    if username:
        user = find_user_by_username(username)
        if not user or not _verify_password(password, user["password_hash"]):
            raise HTTPException(401, "invalid username or password")
        return _issue_session_response(user, _is_https(request))

    if LOGIN_PASSWORD and hmac.compare_digest(password.encode("utf-8"), LOGIN_PASSWORD.encode("utf-8")):
        r = JSONResponse({"ok": True, "user": {"id": 0, "username": "legacy"}})
        r.set_cookie(
            SESSION_COOKIE,
            _legacy_session_value(),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            secure=_is_https(request),
            samesite="lax",
            path=URL_PREFIX,
        )
        return r
    raise HTTPException(401, "invalid username or password")


@router.post("/api/auth/logout")
def api_auth_logout(knology_session: str | None = Cookie(None, alias=SESSION_COOKIE)):
    r = JSONResponse({"ok": True})
    if knology_session and not knology_session.startswith("legacy"):
        delete_user_session(_token_hash(knology_session))
    r.delete_cookie(SESSION_COOKIE, path=URL_PREFIX)
    return r


@router.get("/api/stats")
def api_stats():
    return enrich_stats(stats())


@router.get("/api/sources")
def api_sources():
    """信源清单（供前端子标签），不含 RSS URL。"""
    return sources_manifest_for_api()


@router.get("/api/news")
def api_news(
    region: str = Query(..., description="domestic | international"),
    source_id: str | None = Query(None, description="信源 id，不传则该大区全部"),
    page: int = Query(1, ge=1),
    page_size: int = Query(36, ge=1, le=100),
):
    if region not in ("domestic", "international"):
        raise HTTPException(400, "region must be domestic or international")
    active_source_ids = source_ids_for_region(region)
    if source_id and source_id not in active_source_ids:
        raise HTTPException(404, "source_id not found")
    result = fetch_news_page(
        region,
        page,
        page_size,
        source_id or None,
        allowed_source_ids=active_source_ids,
    )
    result["items"] = [enrich_news_item(r) for r in result["items"]]
    return result


def _github_items(rows: list[dict]) -> list[dict]:
    """附上已生成的中文用法解读（没有则不带 guide 字段）。"""
    items = [enrich_github_item(r) for r in rows]
    keys = [repo_key(it.get("url") or "") for it in items]
    guides = get_repo_guides([k for k in keys if k])
    for it, k in zip(items, keys):
        g = guides.get(k or "")
        if g:
            g = dict(g)
            g.pop("pushed_at", None)
            g["generated_at_display"] = format_shenzhen(g.pop("generated_at", None))
            it["guide"] = g
    return items


@router.get("/api/github/trending")
def api_github(period: str | None = Query(None, description="daily | weekly | monthly | quarterly | yearly")):
    if period:
        if period not in GITHUB_UI_PERIODS:
            raise HTTPException(400, "invalid period")
        rows = fetch_github_rows(period)
        items = _github_items(rows)
        return {
            "period": period,
            "items": items,
            "by_period": {period: {"items": items}},
        }

    by_period: dict[str, dict] = {}
    for p in GITHUB_UI_PERIODS:
        rows = fetch_github_rows(p)
        by_period[p] = {"items": _github_items(rows)}
    daily_items = by_period.get("daily", {}).get("items", [])
    return {
        "by_period": by_period,
        "items": daily_items,
    }


_update_lock = threading.Lock()
_last_update_started = 0.0


def _run_update_in_background() -> None:
    try:
        run_all()
    except Exception:
        log.exception("API update failed")
    finally:
        _update_lock.release()


@router.post("/api/update", status_code=202)
def api_update(x_update_token: str | None = Header(None, alias="X-Update-Token")):
    """在后台触发全量抓取（约 2-3 分钟，超过 nginx 默认 60s 读超时，故不等待结果）。

    一次只跑一个（409）；两次之间至少间隔 UPDATE_MIN_INTERVAL 秒（429）。
    """
    global _last_update_started
    if UPDATE_TOKEN and not hmac.compare_digest((x_update_token or "").encode("utf-8"), UPDATE_TOKEN.encode("utf-8")):
        raise HTTPException(401, "invalid or missing X-Update-Token")
    if not _update_lock.acquire(blocking=False):
        raise HTTPException(409, "update already running")
    wait = int(_last_update_started + UPDATE_MIN_INTERVAL - time.monotonic())
    if _last_update_started and wait > 0:
        _update_lock.release()
        raise HTTPException(429, "update ran recently", headers={"Retry-After": str(wait)})
    _last_update_started = time.monotonic()
    threading.Thread(target=_run_update_in_background, name="knology-update", daemon=True).start()
    return {"ok": True, "started": True}


def _read_static_html(name: str) -> str:
    path = STATIC_DIR / name
    if not path.is_file():
        raise HTTPException(500, f"static/{name} missing")
    return path.read_text(encoding="utf-8")


@router.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def index():
    return HTMLResponse(_read_static_html("index.html"), media_type="text/html; charset=utf-8")


@router.api_route("/login", methods=["GET", "HEAD"], response_class=HTMLResponse)
def login_page():
    return HTMLResponse(_read_static_html("login.html"), media_type="text/html; charset=utf-8")


@app.api_route(URL_PREFIX, methods=["GET", "HEAD"], include_in_schema=False)
def redirect_trailing_slash():
    return RedirectResponse(url=f"{URL_PREFIX}/", status_code=307)


app.include_router(router, prefix=URL_PREFIX)


@app.get("/", include_in_schema=False)
def root_redirect():
    """根路径无挂载路由时 404；重定向到实际应用前缀。"""
    return RedirectResponse(url=f"{URL_PREFIX}/", status_code=307)


@app.get("/favicon.ico", include_in_schema=False)
def favicon_placeholder():
    """避免浏览器请求根站 favicon 时刷 404 日志。"""
    return Response(status_code=204)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
    )
