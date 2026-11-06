const form = document.getElementById("login-form");
const usernameInput = document.getElementById("username");
const passwordInput = document.getElementById("password");
const errorText = document.getElementById("login-error");
const submitButton = document.getElementById("login-submit");

function setBusy(busy) {
  submitButton.disabled = busy;
  submitButton.textContent = busy ? "登录中…" : "登录";
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorText.textContent = "";

  if (!usernameInput.value.trim() || !passwordInput.value) {
    errorText.textContent = "请填写用户名和口令。";
    return;
  }

  setBusy(true);
  try {
    const response = await fetch("/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: usernameInput.value.trim(),
        password: passwordInput.value,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || `登录失败（HTTP ${response.status}）`);
    }
    // 用 replace：登录页不该留在后退栈里，否则退出后按返回又跳回来。
    window.location.replace("/admin");
  } catch (error) {
    errorText.textContent = error.message || "登录失败，请重试。";
    passwordInput.select();
    setBusy(false);
  }
});
