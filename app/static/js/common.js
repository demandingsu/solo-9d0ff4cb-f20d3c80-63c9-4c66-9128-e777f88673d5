/* 公共工具：API 封装、Toast、HTML 转义、冲突清单与最短复现路线弹窗 */
(function () {
  "use strict";

  function esc(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  let toastTimer = null;
  function toast(message, kind) {
    const el = document.getElementById("toast");
    if (!el) {
      alert(message);
      return;
    }
    el.textContent = message;
    el.className = "toast show" + (kind ? " toast-" + kind : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.className = "toast";
    }, 3600);
  }

  async function api(path, options) {
    const opts = options || {};
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    let resp;
    try {
      resp = await fetch(path, init);
    } catch (networkErr) {
      throw new Error("网络请求失败：" + networkErr.message);
    }
    let data = null;
    const text = await resp.text();
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = { raw: text }; }
    }
    if (!resp.ok) {
      const err = new Error((data && (data.error || (data.errors && data.errors.join("；")))) || "请求失败（HTTP " + resp.status + "）");
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function loading(show) {
    const mask = document.getElementById("loadingMask");
    if (mask) mask.hidden = !show;
  }

  // ------------------------------------------------------------- 冲突清单

  /**
   * 渲染合流后的冲突清单。每条冲突列出全部错误入场服装，
   * 每个服装变体是一个可点击按钮（data-route-target），
   * 由各页面自己的事件委托调用对应的路线接口。
   */
  function conflictListHTML(conflicts) {
    if (!conflicts || !conflicts.length) return "";
    let html = '<div class="conflict-list">';
    conflicts.forEach((c) => {
      const currents =
        c.current_options && c.current_options.length
          ? c.current_options
          : [c.current];
      const variantButtons = currents
        .map((cur) => `
          <button type="button"
                  class="costume-chip chip-current chip-variant"
                  data-route-target
                  data-scene-id="${esc(c.scene_id)}"
                  data-scene-name="${esc(c.scene_name)}"
                  data-actor-id="${esc(c.actor_id)}"
                  data-actor-name="${esc(c.actor_name)}"
                  data-required="${esc(c.required)}"
                  data-current="${esc(cur)}"
                  title="查看从本次分析起点到《${esc(c.scene_name)}》、入场服装为“${esc(cur)}”的场次最少复现路线">
            当前：${esc(cur)}<span class="rv-icon" aria-hidden="true">🧭</span>
          </button>`)
        .join("");
      html += `
        <div class="conflict-item">
          <div class="ci-title">🎬 《${esc(c.scene_name)}》 · ${esc(c.actor_name)}</div>
          <div class="ci-row">
            <span class="costume-chip chip-required">需要：${esc(c.required)}</span>
          </div>
          <div class="ci-variant-row">
            <span class="ci-variant-label">全部错误入场服装（点击任一种，查看场次最少的复现路线）：</span>
            ${variantButtons}
          </div>
          <p class="ci-msg">${esc(c.message)}</p>
        </div>`;
    });
    return html + "</div>";
  }

  // ------------------------------------------------------- 复现路线弹窗

  let routeModalEl = null;
  let routeBodyEl = null;
  let routeSubEl = null;

  function ensureRouteModal() {
    if (routeModalEl) return;
    routeModalEl = document.createElement("div");
    routeModalEl.id = "routeModal";
    routeModalEl.className = "route-modal-overlay";
    routeModalEl.hidden = true;
    routeModalEl.innerHTML = `
      <div class="route-modal" role="dialog" aria-modal="true" aria-labelledby="routeModalTitle">
        <div class="rm-head">
          <div class="rm-titles">
            <h3 id="routeModalTitle">🧭 最短复现路线</h3>
            <p class="rm-sub" id="routeModalSub"></p>
          </div>
          <button type="button" class="icon-btn rm-close" aria-label="关闭复现路线窗口" title="关闭（Esc）">✕</button>
        </div>
        <div class="rm-body" id="routeModalBody"></div>
      </div>`;
    document.body.appendChild(routeModalEl);
    routeBodyEl = routeModalEl.querySelector("#routeModalBody");
    routeSubEl = routeModalEl.querySelector("#routeModalSub");
    routeModalEl.addEventListener("click", (ev) => {
      if (ev.target === routeModalEl) closeRouteModal();
    });
    routeModalEl.querySelector(".rm-close").addEventListener("click", closeRouteModal);
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && routeModalEl && !routeModalEl.hidden) closeRouteModal();
    });
  }

  function routeStepHTML(step) {
    const isEnd = step.action_kind === "endpoint";
    const actionClass =
      step.action_kind === "change"
        ? "rt-change"
        : isEnd
          ? "rt-endpoint"
          : "rt-noop";
    const costumeChips = Object.entries(step.entry_costumes || {})
      .map(([, costume]) => `<span class="rt-costume">${esc(costume || "（未设置）")}</span>`)
      .join("");

    let detail;
    if (isEnd && step.conflict) {
      const cf = step.conflict;
      detail = `<div class="rt-conflict-box">✗ ${esc(cf.actor_name)} 入场穿着“${esc(cf.current)}”，
        本场登台却须穿“${esc(cf.required)}”；该演员本场登台，规则上不能在本场换装。</div>`;
    } else {
      const icon = step.action_kind === "change" ? "💡" : "○";
      detail = `<div class="rt-action ${actionClass}"><span aria-hidden="true">${icon}</span> ${esc(step.action_label || "")}</div>`;
    }

    return `
      <li class="rt-step${isEnd ? " rt-step-end" : ""}">
        <div class="rt-rail"><span class="rt-dot ${actionClass}">${step.index + 1}</span></div>
        <div class="rt-card">
          <div class="rt-scene">🎬 《${esc(step.scene_name)}》<span class="rt-scene-id">${esc(step.scene_id)}</span></div>
          <div class="rt-entry"><span class="rt-entry-label">入场服装：</span>${costumeChips}</div>
          ${detail}
        </div>
      </li>`;
  }

  function routeContentHTML(route) {
    if (!route) {
      return `<div class="route-empty">未找到符合该错误服装变体的复现路线。
        如果录入草稿在检查后被改动，请重新点击「检查方案」后再打开。</div>`;
    }
    const steps = (route.steps || []).map(routeStepHTML).join("");
    return `
      <div class="rm-meta">
        <span class="rm-pill">经过 ${route.scene_count} 场（场次最少）</span>
        <span class="rm-pill ${route.change_count ? "rm-pill-change" : "rm-pill-plain"}">沿途换装 ${route.change_count} 次</span>
        <span class="rm-pill">起点《${esc(route.start?.scene_name || "")}》</span>
        <span class="rm-pill rm-pill-bad">冲突场《${esc(route.target?.scene_name || "")}》</span>
      </div>
      <ol class="route-timeline">${steps}</ol>
      <p class="rm-rule">${esc(route.rule || "")}</p>`;
  }

  function openRoute(route, subtitle) {
    ensureRouteModal();
    routeSubEl.textContent = subtitle || "";
    routeBodyEl.innerHTML = routeContentHTML(route);
    routeModalEl.hidden = false;
    document.body.classList.add("route-modal-open");
  }

  function openRouteLoading(label) {
    ensureRouteModal();
    routeSubEl.textContent = label || "";
    routeBodyEl.innerHTML = `
      <div class="route-loading">
        <div class="spinner"></div>
        <span>正在沿用规划器候选动作，搜索场次最少的复现路线…</span>
      </div>`;
    routeModalEl.hidden = false;
    document.body.classList.add("route-modal-open");
  }

  function openRouteError(message) {
    ensureRouteModal();
    routeSubEl.textContent = "";
    routeBodyEl.innerHTML = `
      <div class="route-empty route-error">路线加载失败：${esc(message)}</div>
      <div class="rm-actions"><button type="button" class="btn btn-small" id="routeErrorClose">关闭</button></div>`;
    const btn = routeModalEl.querySelector("#routeErrorClose");
    if (btn) btn.addEventListener("click", closeRouteModal);
    routeModalEl.hidden = false;
    document.body.classList.add("route-modal-open");
  }

  function closeRouteModal() {
    if (routeModalEl) routeModalEl.hidden = true;
    document.body.classList.remove("route-modal-open");
  }

  window.Theater = {
    esc,
    toast,
    api,
    loading,
    conflictListHTML,
    openRoute,
    openRouteLoading,
    openRouteError,
    closeRouteModal,
  };
})();
