/* 在首屏绘制前判断是否像已登录：已登录时隐藏登录卡片，避免切换页面闪现登录页。 */
(function () {
  "use strict";
  var signedIn = false;
  try {
    signedIn = document.cookie.split("; ").some(function (part) {
      return part.indexOf("fridgechef_csrf=") === 0;
    });
    if (!signedIn) {
      signedIn = Boolean(
        localStorage.getItem("fridgechef_token") || localStorage.getItem("fridgechef_refresh_token")
      );
    }
  } catch (_error) {
    signedIn = false;
  }
  if (!signedIn) return;
  document.documentElement.classList.add("auth-boot-pending");
  if (document.body) document.body.classList.add("is-authenticated");
  // 病例录入只在医疗健康对话中可访问；它的预取由 app-nav.js 按当前方向判断。
  for (const href of ["/ui/health", "/ui/fitness", "/ui/recipes", "/ui/tools", "/ui/settings"]) {
    const link = document.createElement("link");
    link.rel = "prefetch";
    link.href = href;
    document.head.appendChild(link);
  }
})();
