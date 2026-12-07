const $ = (id) => document.getElementById(id);
const base = "/knology-news";
const apiUrl = (path) => base + (path.startsWith("/") ? path : "/" + path);

let mode = "login";
let legacyEnabled = false;

const SERVER_MSG = {
  "username must be 3-32 characters: letters, numbers, _, ., -": "用户名需 3-32 位，可用字母、数字、下划线、点和短横线。",
  "password must be at least 8 characters": "密码至少需要 8 位。",
};

function setMode(next) {
  mode = next;
  $("tabLogin").setAttribute("aria-selected", mode === "login" ? "true" : "false");
  $("tabRegister").setAttribute("aria-selected", mode === "register" ? "true" : "false");
  $("btnSubmit").textContent = mode === "login" ? "登录" : "创建账号";
  $("password").autocomplete = mode === "login" ? "current-password" : "new-password";
  const hint =
    mode === "register"
      ? "注册成功后自动登录。"
      : legacyEnabled
        ? "也可以只填写站点口令、用户名留空登录。"
        : "";
  $("modeHint").textContent = hint;
  $("modeHint").hidden = !hint;
  $("formErr").textContent = "";
}

$("tabLogin").addEventListener("click", () => setMode("login"));
$("tabRegister").addEventListener("click", () => setMode("register"));

fetch(apiUrl("/api/auth/status"))
  .then((r) => (r.ok ? r.json() : {}))
  .then((st) => {
    legacyEnabled = Boolean(st.legacy_password_enabled);
    setMode(mode);
  })
  .catch(() => {});

$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = $("username").value.trim();
  const password = $("password").value;
  const err = $("formErr");
  err.textContent = "";

  if (!username && !(mode === "login" && legacyEnabled)) {
    err.textContent = "请填写用户名。";
    $("username").focus();
    return;
  }
  if (!password) {
    err.textContent = "请填写密码。";
    $("password").focus();
    return;
  }
  if (mode === "register" && password.length < 8) {
    err.textContent = "密码至少需要 8 位。";
    $("password").focus();
    return;
  }

  $("btnSubmit").disabled = true;
  try {
    const r = await fetch(apiUrl(mode === "login" ? "/api/auth/login" : "/api/auth/register"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ username, password }),
    });
    if (r.ok) {
      window.location.href = base + "/";
      return;
    }
    if (r.status === 409) err.textContent = "这个用户名已被注册，换一个试试。";
    else if (r.status === 401) err.textContent = "用户名或密码不正确。";
    else if (r.status === 429) {
      const wait = parseInt(r.headers.get("Retry-After") || "0", 10);
      err.textContent = "尝试次数过多，请" + (wait ? " " + Math.max(1, Math.ceil(wait / 60)) + " 分钟后" : "稍后") + "再试。";
    } else if (r.status === 400) {
      const j = await r.json().catch(() => ({}));
      err.textContent = SERVER_MSG[j.detail] || "用户名或密码格式不正确。";
    } else err.textContent = "暂时无法完成，请稍后重试。";
  } catch {
    err.textContent = "网络连接失败，请检查网络后重试。";
  } finally {
    $("btnSubmit").disabled = false;
  }
});
