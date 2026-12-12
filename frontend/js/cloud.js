/* Public hosting boundary. Local and desktop fetch behavior stays unchanged. */
(function () {
  const runtime = window.COMIC_RUNTIME;
  if (runtime?.mode !== "cloud") return;
  const nativeFetch = window.fetch.bind(window);
  const terminal = new Set(["succeeded", "failed", "uncertain", "cancelled"]);
  const escape = value => String(value ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[c]);
  const state = { credits: null, jobs: [], error: "", loading: true };
  const labels = { queued: "排队中", running: "生成中", succeeded: "已完成", failed: "未完成", uncertain: "待核对", cancelled: "已取消" };
  async function refresh() {
    try {
      const [me, jobs] = await Promise.all([nativeFetch("/api/me", { cache: "no-store" }), nativeFetch("/api/jobs", { cache: "no-store" })]);
      if (me.status === 401) { location.assign("/login"); return; }
      if (!me.ok || !jobs.ok) throw new Error("账号信息暂时不可用，请稍后刷新。");
      state.credits = (await me.json()).credits;
      state.jobs = (await jobs.json()).jobs;
      state.error = "";
    } catch (error) { state.error = error.message; }
    state.loading = false;
    if (window.app?.route()[0] === "workspace") window.app.render();
  }
  async function waitForJob(id, signal) {
    let delay = 1500;
    while (true) {
      if (signal?.aborted) throw new DOMException("请求已取消，后台任务仍会保留。", "AbortError");
      const response = await nativeFetch("/api/jobs/" + encodeURIComponent(id), { signal, cache: "no-store" });
      if (!response.ok) return response;
      const job = await response.json();
      if (terminal.has(job.status)) {
        refresh();
        return new Response(JSON.stringify(job.result || { error: "任务未返回结果。" }), {
          status: job.http_status || 500, headers: { "Content-Type": "application/json" }
        });
      }
      await new Promise(resolve => setTimeout(resolve, delay));
      delay = Math.min(5000, delay + 500);
    }
  }
  window.fetch = async function (input, init = {}) {
    const url = new URL(typeof input === "string" || input instanceof URL ? input : input.url, location.href);
    if (url.origin !== location.origin || !(url.pathname.startsWith("/api/") || url.pathname === "/auth/logout"))
      return nativeFetch(input, init);
    const method = (init.method || input?.method || "GET").toUpperCase();
    const headers = new Headers(init.headers || input?.headers);
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      headers.set("X-CSRF-Token", runtime.csrfToken);
      if (!headers.has("Idempotency-Key")) headers.set("Idempotency-Key", crypto.randomUUID());
    }
    const response = await nativeFetch(input, { ...init, headers, credentials: "same-origin" });
    if (response.status === 401) { location.assign("/login"); return response; }
    if (response.status === 202) {
      const result = await response.clone().json();
      if (result.job_id) return waitForJob(result.job_id, init.signal);
    }
    return response;
  };
  async function resultDialog(id) {
    const job = state.jobs.find(j => j.id === id);
    if (!job) return;
    const response = await window.fetch("/api/jobs/" + encodeURIComponent(id), { cache: "no-store" });
    if (!response.ok) throw new Error("任务结果暂时无法读取，请重试。");
    const stored = await response.json();
    const dialog = document.createElement("dialog");
    dialog.className = "cloud-result";
    const title = document.createElement("h2");
    title.textContent = "任务结果";
    const close = document.createElement("button");
    close.className = "button"; close.textContent = "关闭";
    close.addEventListener("click", () => { dialog.close(); dialog.remove(); });
    const result = stored.result || {};
    if (typeof result.image_url === "string" && /^\/(?:backend\/)?static\/images\/[\w.-]+$/.test(result.image_url)) {
      const img = document.createElement("img");
      img.src = result.image_url; img.alt = "本次任务生成的漫画";
      dialog.append(img);
      const download = document.createElement("a");
      download.href = result.image_url; download.download = "comic.png"; download.className = "button"; download.textContent = "下载图片";
      dialog.append(download);
    }
    const copy = document.createElement("pre");
    copy.textContent = JSON.stringify(result, null, 2);
    const note = document.createElement("p");
    note.textContent = "刷新页面不会丢失任务结果。可以在这里下载图片或复制内容。";
    dialog.prepend(title, note); dialog.append(copy, close); document.body.append(dialog);
    dialog.showModal(); close.focus();
  }
  async function logout() {
    try {
      if (window.app?.store?.dirty?.size) await window.app.store.flushAll();
      const response = await window.fetch("/auth/logout", { method: "POST" });
      if (!response.ok) throw new Error("退出未完成，请重试。");
      for (const key of Object.keys(localStorage)) if (key.includes(runtime.workspaceId)) localStorage.removeItem(key);
      location.assign("/login");
    } catch (error) { window.app?.notify(error.message); }
  }
  window.CloudHost = {
    state, refresh,
    view() {
      return '<div class="workspace-manager"><div class="page-heading"><div><h1>我的账号与创作空间</h1><p class="subtitle">作品、参考图和创作记忆保存在你的独立空间。</p></div><button class="button" data-cloud-action="logout">退出登录</button></div>' +
        (state.error ? '<p class="connection-status error" role="alert">' + escape(state.error) + '</p>' : "") +
        '<section class="workspace-summary"><h2>' + escape(runtime.workspace.name) + '</h2><p>' + escape(runtime.user.name) + '</p><p>可用额度：<strong>' + (state.credits ?? "正在读取") +
        '</strong> · 文字任务至少 1 点，图片与定稿任务 5 点</p><p class="hint">账号编号：' + escape(runtime.user.id) +
        '</p><div class="inline-actions"><a class="button" href="/api/workspace/export" download>导出全部作品</a><button class="button" data-cloud-action="refresh">刷新状态</button></div></section>' +
        '<section class="studio-section"><div class="section-header"><h2>最近生成任务</h2></div>' +
        (state.loading ? '<p role="status">正在读取…</p>' : !state.jobs.length ? '<p>开始创作后，可以在这里查看生成进度与结果。</p>' :
        state.jobs.map(job => '<div class="cloud-job"><div><strong>' + escape(labels[job.status] || job.status) +
          '</strong><p class="hint">' + escape(new Date(job.created_at * 1000).toLocaleString("zh-CN")) + ' · ' + job.units + ' 点</p></div>' +
          (job.has_result || job.result ? '<button class="button" data-cloud-result="' + escape(job.id) + '">查看结果</button>' : "") +
          (job.status === "queued" ? '<button class="text-button" data-cloud-cancel="' + escape(job.id) + '">取消排队</button>' : "") + '</div>').join("")) +
        '</section><p class="hint">生成时空间暂时只读，避免多窗口修改相互覆盖。中断且用量不明的任务需要管理员核对。</p></div>';
    },
    settings() {
      return '<div class="settings-surface"><div class="page-heading"><div><h1>创作设置</h1><p class="subtitle">生成服务由平台统一配置，账号无需填写 API 密钥。</p></div></div>' +
        '<section class="workspace-summary"><h2>当前生成服务</h2><p>文字：' + escape(runtime.textModel) + '</p><p>图片：' +
        escape(runtime.imageModel) + '</p><p>图片使用中等质量、竖版画布。</p><a class="text-link" href="#workspace">查看账号额度与任务</a></section></div>';
    }
  };
  document.addEventListener("click", async event => {
    const control = event.target.closest("[data-cloud-action], [data-cloud-result], [data-cloud-cancel]");
    if (!control) return;
    try {
      if (control.dataset.cloudResult) { await resultDialog(control.dataset.cloudResult); return; }
      if (control.dataset.cloudCancel) {
        const response = await window.fetch("/api/jobs/" + encodeURIComponent(control.dataset.cloudCancel) + "/cancel", { method: "POST" });
        if (!response.ok) window.app?.notify((await response.json()).error);
        await refresh();
      } else if (control.dataset.cloudAction === "logout") await logout();
      else await refresh();
    } catch (error) { window.app?.notify(error.message); }
  });
  window.addEventListener("DOMContentLoaded", () => {
    const subtitle = document.querySelector(".workspace-identity small");
    if (subtitle) subtitle.textContent = "云端账号与额度";
    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, 20000);
  });
})();
