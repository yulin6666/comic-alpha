const error = new URLSearchParams(location.search).get("error");
const errorElement = document.getElementById("login-error");
if (error && errorElement) {
  errorElement.hidden = false;
  errorElement.textContent = error === "registration_closed"
    ? "注册暂未开放，请使用已有账号或联系管理员。"
    : "登录未完成，请重新登录。";
}
