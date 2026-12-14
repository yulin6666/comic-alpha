// Same-origin fragment only. The admin forms and their CSRF fields never move.
(() => {
  const status = document.querySelector('#admin-live-status');
  const refresh = document.querySelector('#admin-refresh');
  const reauth = document.querySelector('#admin-reauth');
  let dashboard = document.querySelector('.admin-dashboard');
  const interval = 30000;
  const idle = '看板每 30 秒自动刷新';
  let timer, active, expired = false;

  function replaceDashboard(html) {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const next = doc.querySelector('body > .admin-dashboard');
    if (!next || !next.querySelector('.admin-metrics')) throw new Error('Invalid dashboard');
    const focused = document.activeElement.closest('details')?.id;
    for (const section of dashboard.querySelectorAll('details[open]')) {
      const replacement = doc.getElementById(section.id);
      if (replacement) replacement.open = true;
    }
    const offsets = [...dashboard.querySelectorAll('.table-scroll')].map(node => node.scrollLeft);
    dashboard.replaceWith(next);
    dashboard = next;
    dashboard.querySelectorAll('.table-scroll').forEach((node, i) => node.scrollLeft = offsets[i] || 0);
    if (focused) dashboard.querySelector('#' + focused + ' summary')?.focus({preventScroll: true});
  }

  async function update() {
    if (expired || active || document.hidden) return;
    clearTimeout(timer);
    const controller = new AbortController();
    active = controller;
    const timeout = setTimeout(() => controller.abort(), 12000);
    status.textContent = '正在刷新看板…';
    try {
      const response = await fetch('/admin/dashboard', {
        headers: {'X-Admin-Dashboard': '1'}, signal: controller.signal,
        credentials: 'same-origin', mode: 'same-origin', cache: 'no-store', redirect: 'error'
      });
      if (response.status === 401) {
        expired = true;
        status.textContent = '登录已过期，已停止刷新';
        refresh.hidden = true;
        reauth.hidden = false;
        return;
      }
      if (!response.ok) throw new Error('Refresh unavailable');
      const html = await response.text();
      if (active !== controller) return;
      replaceDashboard(html);
      status.textContent = idle;
    } catch {
      if (active === controller) status.textContent = '刷新失败，保留上次数据。30 秒后重试';
    } finally {
      clearTimeout(timeout);
      if (active === controller) {
        active = null;
        if (!expired && !document.hidden) timer = setTimeout(update, interval);
      }
    }
  }

  function pause() {
    clearTimeout(timer);
    active?.abort();
    active = null;
    if (!expired) status.textContent = '已暂停自动刷新';
  }
  refresh.addEventListener('click', event => {event.preventDefault(); update();});
  document.addEventListener('visibilitychange', () => document.hidden ? pause() : update());
  window.addEventListener('pagehide', pause);
  window.addEventListener('pageshow', event => { if (event.persisted) update(); });
  if (document.hidden) pause();
  else {
    status.textContent = idle;
    timer = setTimeout(update, interval);
  }
})();
