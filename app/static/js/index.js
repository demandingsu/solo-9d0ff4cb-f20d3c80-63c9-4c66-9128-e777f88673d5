/* 首页：读取当前剧目与规划结论，渲染状态条 */
(function () {
  "use strict";
  const { esc, api } = window.Theater;
  const box = document.getElementById("show-status");
  if (!box) return;

  function render(data) {
    const a = data.analysis;
    const meta = [
      `${data.model?.actors?.length || 0} 名演员`,
      `${data.model?.scenes?.length || 0} 个场次`,
      `${data.model?.edges?.length || 0} 条接场`,
    ].join(" · ");

    let badge = '<span class="badge badge-warn">结构有问题</span>';
    let cue = "";
    if (data.errors && data.errors.length) {
      badge = '<span class="badge badge-bad">录入待修正</span>';
      cue = `<div class="status-meta">${esc(data.errors[0])}</div>`;
    } else if (a) {
      if (a.feasible) {
        const h = a.root_hint;
        badge = '<span class="badge badge-ok">✓ 可全程接演</span>';
        if (h.status === "change") {
          cue = `<div class="status-meta">首场提示：${esc(h.action.actor_name)}
            「${esc(h.action.from)} → ${esc(h.action.to)}」 · 共 ${a.path_count} 条接场路径</div>`;
        } else if (h.status === "noop") {
          cue = `<div class="status-meta">首场无需换装即可覆盖全部接场 · 共 ${a.path_count} 条接场路径</div>`;
        } else {
          cue = `<div class="status-meta">单场剧目，开场服装已满足登台要求</div>`;
        }
      } else {
        badge = '<span class="badge badge-bad">✗ 当前无解 · 提示已撤下</span>';
        const c0 = (a.conflicts || [])[0];
        cue = `<div class="status-meta">${c0 ? esc(c0.message) : "存在无法满足的服装要求"}
          （${a.conflicts.length} 条冲突）</div>`;
      }
    }

    box.dataset.loading = "0";
    box.innerHTML = `
      <div class="status-card">
        <div class="status-main">
          <span class="show-name">🎬 ${esc(data.model?.name || "未命名剧目")}</span>
          <span class="status-meta">${meta}${data.saved_at ? " · 保存于 " + esc(data.saved_at.replace("T", " ")) : ""}</span>
          ${cue}
        </div>
        ${badge}
        <div class="status-actions">
          <a class="btn btn-primary" href="/rehearse">进入试排台</a>
          <a class="btn" href="/setup">修改录入</a>
        </div>
      </div>`;
  }

  api("/api/show")
    .then(render)
    .catch((err) => {
      box.innerHTML = `<div class="status-card"><span class="badge badge-bad">无法读取剧目</span>
        <span class="status-meta">${esc(err.message)}</span>
        <div class="status-actions"><a class="btn btn-primary" href="/setup">去录入</a></div></div>`;
    });
})();
