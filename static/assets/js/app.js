// 与 nginx 子路径、app/config.py 的 URL_PREFIX 一致
const APP_PREFIX = "/knology-news";

const $ = (id) => document.getElementById(id);

const PAGE_SIZE = 36;
const GH_PERIODS = ["daily", "weekly", "monthly", "quarterly", "yearly"];
const GH_PERIOD_LABEL = {
  daily: "日榜",
  weekly: "周榜",
  monthly: "月榜",
  quarterly: "季度榜",
  yearly: "年榜",
};
const GH_PERIOD_HINT = {
  quarterly: "口径：近 90 天新建仓库，按总星标排序。",
  yearly: "口径：近 365 天新建仓库，按总星标排序。",
};

const manifest = { domestic: [], international: [] };
const newsCache = new Map();
const githubCache = new Map();

let megaTab = "domestic";
let sourceId = "";
let githubPeriod = "daily";
let loadingMore = false;

function apiUrl(path) {
  const base = APP_PREFIX;
  const p = path.startsWith("/") ? path : "/" + path;
  return base ? base + p : p;
}

function setAssetLinks() {
  const base = APP_PREFIX;
  const login = $("navLogin");
  if (login) login.href = (base || "") + "/login";
}

async function loadAuthState() {
  const login = $("navLogin");
  const logout = $("btnLogout");
  const badge = $("userBadge");
  try {
    const r = await fetch(apiUrl("/api/auth/me"), { credentials: "same-origin" });
    if (!r.ok) return;
    const data = await r.json();
    if (data.authenticated && data.user) {
      badge.textContent = data.user.username;
      badge.hidden = false;
      login.hidden = true;
      logout.hidden = false;
    } else {
      badge.hidden = true;
      login.hidden = false;
      logout.hidden = true;
    }
  } catch {
    badge.hidden = true;
  }
}

function esc(s) {
  if (s == null) return "";
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// 链接来自第三方 RSS，只放行 http(s)，避免 javascript: 等协议。
function safeUrl(u) {
  try {
    const url = new URL(String(u || ""), location.href);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : "#";
  } catch {
    return "#";
  }
}

function showInfo(t) {
  $("msg").innerHTML = '<p class="notice" role="status">' + esc(t) + "</p>";
}

// 错误常驻显示；传入 retry 时给出「重试」按钮
function showErr(t, retry) {
  $("msg").innerHTML =
    '<div class="notice err" role="alert"><span>' + esc(t) + "</span>" +
    (retry ? '<button type="button" class="btn" id="btnRetry">重试</button>' : "") + "</div>";
  if (retry) $("btnRetry").addEventListener("click", () => { clearMsg(); retry(); });
}

// 时间都按北京时间显示（接口给的 *_display 已是 Asia/Shanghai）
const SH_DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" });

function itemTime(it) {
  return it.published_at_display || it.fetched_at_display || "";
}

function dayLabel(disp) {
  if (!disp) return "时间未知";
  const day = disp.slice(0, 10);
  const today = SH_DAY.format(new Date());
  const yesterday = SH_DAY.format(new Date(Date.now() - 86400000));
  const md = Number(day.slice(5, 7)) + "月" + Number(day.slice(8, 10)) + "日";
  if (day === today) return "今天 · " + md;
  if (day === yesterday) return "昨天 · " + md;
  return md;
}

function relTime(disp) {
  if (!disp) return "";
  const t = Date.parse(disp.replace(" ", "T") + ":00+08:00");
  if (Number.isNaN(t)) return "";
  const m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return "刚刚";
  if (m < 60) return m + " 分钟前";
  if (m < 1440) return Math.floor(m / 60) + " 小时前";
  return Math.floor(m / 1440) + " 天前";
}

function clearMsg() {
  $("msg").innerHTML = "";
}

function newsKey() {
  return megaTab + ":" + (sourceId || "all");
}

function emptyNewsState() {
  return { items: [], total: 0, page: 0, hasMore: true, loaded: false };
}

function getNewsState() {
  const key = newsKey();
  if (!newsCache.has(key)) newsCache.set(key, emptyNewsState());
  return newsCache.get(key);
}

function parseHash() {
  const h = (location.hash || "").replace(/^#/, "");
  if (!h) return { mega: "domestic", source: "", ghPeriod: "daily" };
  const i = h.indexOf(":");
  const mega = i === -1 ? h : h.slice(0, i);
  const rest = i === -1 ? "" : h.slice(i + 1);
  if (mega === "github") {
    return { mega, source: "", ghPeriod: GH_PERIODS.includes(rest) ? rest : "daily" };
  }
  if (mega === "domestic" || mega === "international") {
    return { mega, source: rest || "", ghPeriod: "daily" };
  }
  return { mega: "domestic", source: "", ghPeriod: "daily" };
}

function normalizeStateFromHash() {
  const parsed = parseHash();
  megaTab = parsed.mega;
  githubPeriod = parsed.mega === "github" ? parsed.ghPeriod : "daily";
  sourceId = parsed.mega === "github" ? "" : parsed.source;
  if (megaTab !== "github" && sourceId) {
    const list = megaTab === "domestic" ? manifest.domestic : manifest.international;
    if (!list.some((s) => s.id === sourceId)) sourceId = "";
  }
}

function pushHash() {
  if (!history.replaceState) return;
  const base = window.location.pathname + window.location.search;
  let frag = "#" + megaTab;
  if (megaTab === "github" && githubPeriod !== "daily") frag += ":" + githubPeriod;
  if (megaTab !== "github" && sourceId) frag += ":" + sourceId;
  history.replaceState(null, "", base + frag);
}

function selectedSourceLabel() {
  if (megaTab === "github") return GH_PERIOD_LABEL[githubPeriod] || "日榜";
  if (!sourceId) return "全部信源";
  const list = megaTab === "domestic" ? manifest.domestic : manifest.international;
  const found = list.find((s) => s.id === sourceId);
  return found ? found.label : "全部信源";
}

// 每个信源固定一个色相，同一信源在标签和胶囊上颜色一致（CSSOM 设置变量，不违反 CSP）
const HUES = [190, 265, 325, 150, 35, 215, 290, 5, 170, 240, 50, 120, 345, 200, 275, 95];
const sourceHue = new Map();
function hueOf(key) {
  if (sourceHue.has(key)) return sourceHue.get(key);
  let h = 0;
  for (const c of String(key || "")) h = (h * 31 + c.codePointAt(0)) >>> 0;
  return HUES[h % HUES.length];
}

function updateHead() {
  const section = megaTab === "domestic" ? "国内资讯" : megaTab === "international" ? "国际资讯" : "GitHub 趋势";
  $("sectionKicker").textContent = section;
  $("panelHeading").textContent = selectedSourceLabel();
}

function buildSubTabs() {
  const el = $("subSourceTabs");
  el.innerHTML = "";
  $("filterTitle").textContent = megaTab === "github" ? "周期" : "信源";

  if (megaTab === "github") {
    GH_PERIODS.forEach((pid) => {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("role", "tab");
      b.textContent = GH_PERIOD_LABEL[pid] || pid;
      b.dataset.ghPeriod = pid;
      b.setAttribute("aria-selected", githubPeriod === pid ? "true" : "false");
      b.addEventListener("click", () => {
        githubPeriod = pid;
        syncTabState();
        updateHead();
        renderCurrentView();
        loadGithubPeriod();
        pushHash();
      });
      el.appendChild(b);
    });
    return;
  }

  const list = megaTab === "domestic" ? manifest.domestic : manifest.international;
  addSourceTab("", "全部");
  list.forEach((s) => addSourceTab(s.id, s.label));
}

function addSourceTab(id, label) {
  const b = document.createElement("button");
  b.type = "button";
  b.setAttribute("role", "tab");
  if (id) {
    const dot = document.createElement("span");
    dot.className = "dot";
    dot.style.setProperty("--h", hueOf(id));
    b.appendChild(dot);
  }
  b.appendChild(document.createTextNode(label));
  b.dataset.sourceId = id;
  b.setAttribute("aria-selected", sourceId === id ? "true" : "false");
  b.addEventListener("click", () => selectSource(id));
  $("subSourceTabs").appendChild(b);
}

function selectSource(id) {
  sourceId = id;
  syncTabState();
  updateHead();
  renderCurrentView();
  loadNewsPage(true);
  pushHash();
}

function syncTabState() {
  document.querySelectorAll(".primary-tabs [data-mega]").forEach((btn) => {
    btn.setAttribute("aria-selected", btn.dataset.mega === megaTab ? "true" : "false");
  });
  document.querySelectorAll("[data-source-id]").forEach((btn) => {
    const on = (btn.dataset.sourceId || "") === sourceId;
    btn.setAttribute("aria-selected", on ? "true" : "false");
    // 窄屏胶囊横向滚动时，把选中的信源滚进视野
    if (on && sourceId) btn.scrollIntoView({ block: "nearest", inline: "center" });
  });
  document.querySelectorAll("[data-gh-period]").forEach((btn) => {
    btn.setAttribute("aria-selected", btn.dataset.ghPeriod === githubPeriod ? "true" : "false");
  });
}

function setLoading(message) {
  $("placeholder").style.display = "block";
  $("placeholder").textContent = message || "加载中…";
  $("resultMeta").textContent = "";
  $("listNews").hidden = true;
  $("wrapGh").hidden = true;
  $("pager").hidden = true;
}

function renderNewsList(state) {
  const el = $("listNews");
  $("placeholder").style.display = "none";
  $("wrapGh").hidden = true;
  el.hidden = false;
  el.innerHTML = "";

  $("resultMeta").textContent = state.total ? state.items.length + " / " + state.total + " 条" : "";

  if (!state.items.length) {
    el.innerHTML =
      '<li><p class="state-msg">' +
      (sourceId ? "这个信源最近几天没有新内容。" : "暂时没有内容，稍后再来看看。") +
      (sourceId ? ' <button type="button" class="btn" id="btnAllSources">看全部信源</button>' : "") +
      "</p></li>";
    if (sourceId) $("btnAllSources").addEventListener("click", () => selectSource(""));
  } else {
    const frag = document.createDocumentFragment();
    let lastDay = null;
    // 平均每天不到两条（如更新慢的博客）时不分组，时间列直接写日期，避免一条一个日期标题
    const days = new Set(state.items.map((it) => itemTime(it).slice(0, 10))).size;
    const grouped = state.items.length >= days * 2;
    state.items.forEach((it) => {
      const disp = itemTime(it);
      const label = dayLabel(disp);
      if (grouped && label !== lastDay) {
        const h = document.createElement("li");
        h.className = "day";
        h.textContent = label;
        frag.appendChild(h);
        lastDay = label;
      }
      const li = document.createElement("li");
      // 已选单个信源时不再逐行重复信源名
      const source = sourceId ? "" : it.source || it.source_id || "";
      li.innerHTML =
        '<a class="row-link" href="' + esc(safeUrl(it.url)) + '" target="_blank" rel="noopener noreferrer">' +
        '<span class="time">' + esc(grouped ? disp.slice(11, 16) : disp.slice(5, 10)) + "</span>" +
        '<span class="row-title">' + esc(it.title) + "</span>" +
        '<span class="meta-line"><span class="src">' + esc(source) + "</span>" +
        '<span class="ago">' + esc(relTime(disp)) + "</span></span></a>";
      if (source) li.querySelector(".src").style.setProperty("--h", hueOf(it.source_id || source));
      frag.appendChild(li);
    });
    el.appendChild(frag);
  }

  $("pager").hidden = !state.hasMore;
  $("btnMore").disabled = loadingMore;
  $("btnMore").textContent = loadingMore ? "加载中…" : "加载更多";
}

// 仓库用法解读：由服务端调用大模型根据 README 整理，全部按纯文本转义后展示
function guideHtml(g) {
  if (!g) return "";
  const list = (arr, tag) =>
    arr && arr.length ? "<" + tag + ">" + arr.map((x) => "<li>" + esc(x) + "</li>").join("") + "</" + tag + ">" : "";
  const sec = (title, body) => (body ? '<div class="guide-sec"><h4>' + title + "</h4>" + body + "</div>" : "");
  const code = (arr) => (arr && arr.length ? arr.map((c) => "<pre><code>" + esc(c) + "</code></pre>").join("") : "");
  return (
    '<details class="guide"><summary>怎么用</summary><div class="guide-body">' +
    sec("适合", g.audience ? "<p>" + esc(g.audience) + "</p>" : "") +
    sec("安装", code(g.install)) +
    sec("上手", list(g.usage, "ol")) +
    sec("示例", g.example ? "<pre><code>" + esc(g.example) + "</code></pre>" : "") +
    sec("注意", list(g.notes, "ul")) +
    '<p class="guide-foot">许可证 ' + esc(g.license || "未声明") +
    " · AI 根据 README 整理" + (g.generated_at_display ? "于 " + esc(g.generated_at_display.slice(0, 10)) : "") +
    "，执行命令前请核对原仓库</p></div></details>"
  );
}

function renderGithub(items) {
  const el = $("listGh");
  $("listNews").hidden = true;
  $("wrapGh").hidden = false;
  $("placeholder").style.display = "none";
  $("pager").hidden = true;
  $("resultMeta").textContent = items.length ? items.length + " 个仓库" : "";
  el.innerHTML = "";

  const note = $("ghBatchNote");
  const hint = GH_PERIOD_HINT[githubPeriod] || "";
  const updated = items[0] && items[0].batch_id_display ? "更新于 " + items[0].batch_id_display : "";
  note.textContent = [updated, hint].filter(Boolean).join(" · ");
  note.hidden = !note.textContent;

  if (!items.length) {
    el.innerHTML = '<li><p class="state-msg">这个榜单暂时没有数据，下次定时更新后再来看看。</p></li>';
    return;
  }

  const frag = document.createDocumentFragment();
  items.forEach((it) => {
    const li = document.createElement("li");
    li.innerHTML =
      '<div class="gh-row"><div class="gh-rank">' +
      esc(it.rank) +
      '</div><div class="gh-body"><a class="gh-title" href="' +
      esc(safeUrl(it.url)) +
      '" target="_blank" rel="noopener noreferrer">' +
      esc(it.repo_name) +
      "</a>" +
      (it.guide && it.guide.one_liner ? '<p class="gh-desc">' + esc(it.guide.one_liner) + "</p>" : "") +
      (it.description ? '<p class="gh-desc' + (it.guide ? " gh-desc-en" : "") + '">' + esc(it.description) + "</p>" : "") +
      '<div class="gh-meta">' +
      (it.language ? '<span class="lang">' + esc(it.language) + "</span>" : "") +
      (it.stars_today ? '<span class="stars">★ ' + esc(it.stars_today) + "</span>" : "") +
      "</div>" +
      guideHtml(it.guide) +
      "</div></div>";
    const lang = li.querySelector(".lang");
    if (lang) lang.style.setProperty("--h", hueOf(it.language));
    frag.appendChild(li);
  });
  el.appendChild(frag);
}

function renderCurrentView() {
  clearMsg();
  updateHead();
  syncTabState();
  if (megaTab === "github") {
    if (githubCache.has(githubPeriod)) renderGithub(githubCache.get(githubPeriod));
    else setLoading("加载 GitHub 趋势...");
    return;
  }
  const state = getNewsState();
  if (state.loaded) renderNewsList(state);
  else setLoading("加载资讯...");
}

async function loadSourcesAndStats() {
  const [rs, st] = await Promise.all([fetch(apiUrl("/api/sources")), fetch(apiUrl("/api/stats"))]);
  if (!rs.ok) throw new Error("信源加载失败。");
  const ms = await rs.json();
  manifest.domestic = ms.domestic || [];
  manifest.international = ms.international || [];
  // 按列表顺序分配色相，同一区内的信源颜色互不重复
  [manifest.domestic, manifest.international].forEach((list) =>
    list.forEach((src, i) => {
      const hue = HUES[i % HUES.length];
      sourceHue.set(src.id, hue);
      if (src.label) sourceHue.set(src.label, hue);
    })
  );

  if (st.ok) {
    const s = await st.json();
    const t = s.latest_github_batch_display ? " · 更新于 " + s.latest_github_batch_display.slice(5) : "";
    $("statLine").textContent = "共 " + s.news_count + " 条" + t;
  }
}

async function loadNewsPage(reset) {
  if (megaTab === "github") return;
  const state = getNewsState();
  if (reset && state.loaded) {
    renderNewsList(state);
    return;
  }

  const nextPage = reset ? 1 : state.page + 1;
  loadingMore = !reset;
  if (reset) setLoading("加载资讯...");
  else renderNewsList(state);

  try {
    const params = new URLSearchParams({
      region: megaTab,
      page: String(nextPage),
      page_size: String(PAGE_SIZE),
    });
    if (sourceId) params.set("source_id", sourceId);
    const r = await fetch(apiUrl("/api/news?" + params.toString()));
    if (!r.ok) throw new Error("资讯加载失败。");
    const data = await r.json();
    const target = getNewsState();
    target.items = nextPage === 1 ? data.items || [] : target.items.concat(data.items || []);
    target.total = data.total || 0;
    target.page = data.page || nextPage;
    target.hasMore = !!data.has_more;
    target.loaded = true;
    renderNewsList(target);
  } catch (e) {
    const page1 = nextPage === 1;
    if (page1) $("placeholder").style.display = "none";
    showErr(page1 ? "资讯没有加载出来，请检查网络后重试。" : "下一页没有加载出来。", () => loadNewsPage(page1));
  } finally {
    loadingMore = false;
    const latest = getNewsState();
    if (latest.loaded) renderNewsList(latest);
  }
}

async function loadGithubPeriod() {
  if (megaTab !== "github") return;
  if (githubCache.has(githubPeriod)) {
    renderGithub(githubCache.get(githubPeriod));
    return;
  }
  setLoading("加载 GitHub 趋势...");
  try {
    const r = await fetch(apiUrl("/api/github/trending?period=" + encodeURIComponent(githubPeriod)));
    if (!r.ok) throw new Error("GitHub 趋势加载失败。");
    const data = await r.json();
    githubCache.set(githubPeriod, data.items || []);
    renderGithub(githubCache.get(githubPeriod));
  } catch (e) {
    $("placeholder").style.display = "none";
    showErr("GitHub 趋势没有加载出来，请检查网络后重试。", loadGithubPeriod);
  }
}

document.querySelectorAll(".primary-tabs [data-mega]").forEach((btn) => {
  btn.addEventListener("click", () => {
    megaTab = btn.dataset.mega || "domestic";
    sourceId = "";
    githubPeriod = megaTab === "github" ? githubPeriod : "daily";
    buildSubTabs();
    renderCurrentView();
    if (megaTab === "github") loadGithubPeriod();
    else loadNewsPage(true);
    pushHash();
  });
});

window.addEventListener("hashchange", () => {
  normalizeStateFromHash();
  buildSubTabs();
  renderCurrentView();
  if (megaTab === "github") loadGithubPeriod();
  else loadNewsPage(true);
});

$("btnMore").addEventListener("click", () => loadNewsPage(false));

$("btnLogout").addEventListener("click", async () => {
  try {
    await fetch(apiUrl("/api/auth/logout"), {
      method: "POST",
      credentials: "same-origin",
    });
  } finally {
    await loadAuthState();
  }
});

const SYNC_COOLDOWN_MS = 30 * 60 * 1000;
const LS_LAST_SYNC = "knologyNewsLastManualSync";
let syncInFlight = false;

function syncCooldownRemainingMs() {
  const last = parseInt(localStorage.getItem(LS_LAST_SYNC) || "0", 10);
  return last ? Math.max(0, SYNC_COOLDOWN_MS - (Date.now() - last)) : 0;
}

function syncCooldownHuman(remMs) {
  return Math.max(1, Math.ceil(remMs / 60000)) + " 分钟";
}

function updateSyncButton() {
  const btn = $("btnSync");
  const label = $("syncLabel");
  if (syncInFlight) {
    btn.disabled = true;
    label.textContent = "同步中";
    return;
  }
  const rem = syncCooldownRemainingMs();
  if (rem > 0) {
    btn.disabled = true;
    label.textContent = syncCooldownHuman(rem);
  } else {
    btn.disabled = false;
    label.textContent = "同步";
  }
}

$("btnSync").addEventListener("click", async () => {
  const rem = syncCooldownRemainingMs();
  if (rem > 0) {
    showErr("同步过于频繁，请约 " + syncCooldownHuman(rem) + " 后再试。");
    return;
  }
  syncInFlight = true;
  updateSyncButton();
  try {
    const r = await fetch(apiUrl("/api/update"), {
      method: "POST",
      headers: { "X-Update-Token": localStorage.getItem("updateToken") || "" },
    });
    if (r.status === 401) {
      const t = prompt("如需同步，请输入访问口令：");
      if (t) localStorage.setItem("updateToken", t);
      const r2 = await fetch(apiUrl("/api/update"), {
        method: "POST",
        headers: { "X-Update-Token": localStorage.getItem("updateToken") || "" },
      });
      if (!r2.ok) throw new Error("同步未授权或失败。");
    } else if (r.status === 409) {
      throw new Error("服务器正在同步，请稍后刷新。");
    } else if (r.status === 429) {
      const wait = parseInt(r.headers.get("Retry-After") || "0", 10);
      throw new Error("服务器刚同步过" + (wait ? "，约 " + syncCooldownHuman(wait * 1000) + "后可再次同步" : "") + "。");
    } else if (!r.ok) {
      throw new Error("同步失败。");
    }
    localStorage.setItem(LS_LAST_SYNC, String(Date.now()));
    newsCache.clear();
    githubCache.clear();
    await loadSourcesAndStats();
    buildSubTabs();
    if (megaTab === "github") await loadGithubPeriod();
    else await loadNewsPage(true);
    showInfo("已开始后台同步，约 3 分钟后刷新页面可看到最新内容。");
  } catch (e) {
    showErr(e.message || String(e));
  } finally {
    syncInFlight = false;
    updateSyncButton();
  }
});

// 服务器要求同步口令时，没有保存口令的访客看不到同步按钮（定时任务仍会自动更新）。
async function applySyncAvailability() {
  try {
    const r = await fetch(apiUrl("/api/auth/status"));
    const st = await r.json();
    $("btnSync").hidden = Boolean(st.sync_requires_token) && !localStorage.getItem("updateToken");
    $("btnSync").title = "让服务器立即抓取一次最新内容";
  } catch {
    /* 拿不到状态时保持按钮，点击后由服务端判定 */
  }
}

async function init() {
  setAssetLinks();
  loadAuthState();
  applySyncAvailability();
  try {
    await loadSourcesAndStats();
    normalizeStateFromHash();
    buildSubTabs();
    renderCurrentView();
    if (megaTab === "github") await loadGithubPeriod();
    else await loadNewsPage(true);
  } catch (e) {
    $("placeholder").style.display = "none";
    showErr("页面没有加载出来，请检查网络后重试。", () => location.reload());
  }
  updateSyncButton();
  setInterval(updateSyncButton, 30000);
}

init();
