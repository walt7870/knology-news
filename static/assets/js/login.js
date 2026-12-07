const $ = (id) => document.getElementById(id);
const base = "/knology-news";
const apiUrl = (path) => (base || "") + (path.startsWith("/") ? path : "/" + path);

let mode = "login";
$("linkHome").href = (base || "") + "/";

function setMode(next) {
  mode = next;
  $("tabLogin").setAttribute("aria-selected", mode === "login" ? "true" : "false");
  $("tabRegister").setAttribute("aria-selected", mode === "register" ? "true" : "false");
  $("btnSubmit").textContent = mode === "login" ? "登录" : "创建账号";
  $("password").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("modeHint").textContent =
    mode === "login"
      ? "也兼容旧口令模式：留空用户名，仅输入服务器配置的 LOGIN_PASSWORD。"
      : "注册成功后会自动登录。用户名可包含字母、数字、下划线、点和短横线。";
  $("formErr").textContent = "";
}

$("tabLogin").addEventListener("click", () => setMode("login"));
$("tabRegister").addEventListener("click", () => setMode("register"));

$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = $("username").value.trim();
  const password = $("password").value;
  const err = $("formErr");
  err.textContent = "";

  if (mode === "register" && !username) {
    err.textContent = "注册需要填写用户名。";
    return;
  }
  if (!password) {
    err.textContent = "请输入密码。";
    return;
  }
  if (mode === "register" && password.length < 8) {
    err.textContent = "密码至少需要 8 位。";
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
    if (r.status === 409) {
      err.textContent = "用户名已存在，请换一个。";
      return;
    }
    if (r.status === 400) {
      const j = await r.json().catch(() => ({}));
      err.textContent = j.detail || "用户名或密码格式不正确。";
      return;
    }
    if (r.status === 401) {
      err.textContent = "用户名或密码不正确。";
      return;
    }
    if (!r.ok) {
      err.textContent = "操作失败，请稍后重试。";
      return;
    }
    window.location.href = $("linkHome").href;
  } catch {
    err.textContent = "网络错误，请检查连接后重试。";
  } finally {
    $("btnSubmit").disabled = false;
  }
});
