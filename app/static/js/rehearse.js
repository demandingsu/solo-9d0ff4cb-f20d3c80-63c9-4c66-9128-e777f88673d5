/* 互动试排台：节点树驱动的逐场提示、执行换装、场末选场与退回另选 */
(function () {
  "use strict";
  const {
    esc,
    toast,
    api,
    loading,
    conflictListHTML,
    openRoute,
    openRouteLoading,
    openRouteError,
  } = window.Theater;

  let session = null;
  let currentNid = null;

  const $ = (sel) => document.querySelector(sel);
  const els = {
    showTitle: $("#showTitle"),
    versionBanner: $("#versionBanner"),
    startPanel: $("#startPanel"),
    rehearseApp: $("#rehearseApp"),
    breadcrumb: $("#breadcrumb"),
    sceneTitle: $("#sceneTitle"),
    sceneTag: $("#sceneTag"),
    stageChecks: $("#stageChecks"),
    costumeBoard: $("#costumeBoard"),
    costumeNote: $("#costumeNote"),
    cueBody: $("#cueBody"),
    endingHint: $("#endingHint"),
    nextChoices: $("#nextChoices"),
    treeView: $("#treeView"),
  };

  // ---------------------------------------------------------------- 工具

  function model() { return session ? session.model : null; }
  function sceneById(sid) { return model()?.scenes.find((s) => s.id === sid); }
  function actorName(aid) {
    return model()?.actors.find((a) => a.id === aid)?.name || aid;
  }
  function currentNode() {
    if (!session) return null;
    return session.nodes[currentNid] || session.nodes[session.root_node_id];
  }
  function rootNode() { return session.nodes[session.root_node_id]; }

  function parseHashNode() {
    const m = location.hash.match(/^#\/node\/([\w-]+)$/);
    return m ? m[1] : null;
  }
  function gotoNode(nid) {
    location.hash = `#/node/${nid}`;
  }

  function conflictHTML(conflicts, dilemmas) {
    let html = "";
    if (dilemmas && dilemmas.length) {
      html += '<div class="cue-coverage"><h4>为什么一条提示顾不全</h4>';
      dilemmas.forEach((d) => {
        html += `<div class="dilemma-item">
          <div class="dl-label">《${esc(d.scene_name)}》提示「${esc(d.hint_label)}」</div>
          <p>${esc(d.message)}</p></div>`;
      });
      html += "</div>";
    }
    if (conflicts && conflicts.length) {
      html += '<p class="hint-text" style="margin:2px 0 0">每条冲突已合流列出全部错误入场服装；点击任一服装，按当前会话快照（本节点入场服装）显示场次最少的复现路线。</p>';
      html += conflictListHTML(conflicts);
    }
    return html;
  }

  async function openSnapshotRoute(btn) {
    if (!session) return;
    const node = currentNode();
    const target = {
      scene_id: btn.dataset.sceneId,
      actor_id: btn.dataset.actorId,
      required: btn.dataset.required || "",
      current: btn.dataset.current || "",
    };
    const label = `《${btn.dataset.sceneName || target.scene_id}》· ${btn.dataset.actorName || target.actor_id} · 错误入场“${target.current}”（会话节点《${sceneById(node.scene_id)?.name || node.scene_id}》入场状态）`;
    openRouteLoading(label);
    try {
      const data = await api(
        `/api/rehearsal/${session.id}/nodes/${node.id}/route`,
        { method: "POST", body: { target } }
      );
      openRoute(data.route, label);
    } catch (err) {
      openRouteError(err.message);
    }
  }

  function coverageHTML(coverage) {
    if (!coverage || !coverage.length) return "";
    let html = '<div class="cue-coverage"><h4>同一条提示对每种接场的保障</h4><div class="mini-coverage">';
    coverage.forEach((c) => {
      let next = "";
      const nh = c.next_hint;
      if (nh && nh.actor_id) next = `下一场提示：${esc(nh.actor_name)}「${esc(nh.from)}→${esc(nh.to)}」`;
      else if (nh && nh.noop) next = "下一场无需换装";
      html += `<div class="mini-branch">
        <span class="${c.feasible ? "dot-ok" : "dot-bad"}">${c.feasible ? "✓" : "✗"}</span>
        <span>《${esc(c.scene_name)}》${c.feasible ? "可继续演完" : "无法继续"}</span>
        ${next ? `<span class="muted">${next}</span>` : ""}
      </div>`;
    });
    return html + "</div></div>";
  }

  // ---------------------------------------------------------------- 渲染

  function render() {
    if (!session) return;
    const node = currentNode();
    currentNid = node.id;
    els.showTitle.textContent = `🎬 ${model().name} · 会话 ${session.id.slice(-6)}`;

    renderBreadcrumb(node);
    renderStage(node);
    renderCue(node);
    renderEnding(node);
    renderTree(node);
  }

  function renderBreadcrumb(node) {
    const chain = [];
    let cur = node;
    while (cur) {
      chain.unshift(cur);
      cur = cur.parent_id ? session.nodes[cur.parent_id] : null;
    }
    const backBtn = node.parent_id
      ? `<button type="button" class="btn btn-small" data-goto="${esc(node.parent_id)}"
           style="margin-right:8px">← 退回《${esc(sceneById(session.nodes[node.parent_id].scene_id)?.name || "上场")}》场末另选</button>`
      : "";
    els.breadcrumb.innerHTML = backBtn + chain
      .map((n, i) => {
        const name = sceneById(n.scene_id)?.name || n.scene_id;
        const cls = n.id === node.id ? "crumb-chip current" : "crumb-chip";
        const chip = `<button type="button" class="${cls}" data-goto="${esc(n.id)}">${i === 0 ? "🏠 " : ""}${esc(name)}</button>`;
        return chip + (i < chain.length - 1 ? '<span class="crumb-sep">›</span>' : "");
      })
      .join("");
  }

  function renderStage(node) {
    const scene = sceneById(node.scene_id);
    els.sceneTitle.textContent = `《${scene?.name || node.scene_id}》`;
    const isFirst = !node.parent_id;
    const hasOut = model().edges.some((e) => e.from === node.scene_id);
    els.sceneTag.textContent = isFirst ? "首场" : hasOut ? "演出场次" : "终场";

    const reqs = scene?.requirements || [];
    if (!reqs.length) {
      els.stageChecks.innerHTML = '<div class="stage-check ok"><span class="check-mark">·</span><span>本场无登台服装要求（全体演员均在后台）。</span></div>';
    } else {
      els.stageChecks.innerHTML = reqs
        .map((r) => {
          const cur = node.entry_costumes[r.actor];
          const ok = cur === r.costume;
          return `<div class="stage-check ${ok ? "ok" : "bad"}">
            <span class="check-mark">${ok ? "✓" : "✗"}</span>
            <span class="sc-actor">${esc(actorName(r.actor))}</span>
            <span class="sc-req">登台须穿 <b>“${esc(r.costume)}”</b><br>入场时：“${esc(cur || "（未设置）")}”</span>
          </div>`;
        })
        .join("");
    }

    const after = node.applied ? node.costumes_after || node.entry_costumes : node.entry_costumes;
    const change = node.applied && node.applied_action?.kind === "change" ? node.applied_action : null;
    els.costumeBoard.innerHTML = model().actors
      .map((a) => {
        const onStage = reqs.some((r) => r.actor === a.id);
        const costume = after[a.id] || "（未设置）";
        const isChanged = change && change.actor_id === a.id;
        return `<div class="costume-tile ${isChanged ? "changed" : ""}">
          <div class="ct-actor">${esc(a.name || a.id)}
            <span class="ct-flag ${onStage ? "flag-onstage" : "flag-offstage"}">${onStage ? "本场登台" : "本场未登台"}</span>
          </div>
          <div class="ct-costume">${esc(costume)}</div>
          ${isChanged ? `<div class="ct-delta"><span class="old">${esc(change.from)}</span> ➜ ${esc(change.to)}（本场已换装）</div>` : ""}
        </div>`;
      })
      .join("");
    els.costumeNote.textContent = node.applied
      ? "服装板显示本场换装后的结果；该结果会随本场节点保留，并作为各接场分支的入场服装。"
      : "服装板显示进入本场时的当前服装；提示即依据这些服装计算。";
  }

  function renderCue(node) {
    const hint = node.hint || {};
    const body = els.cueBody;

    if (node.applied) {
      const act = node.applied_action;
      let resultLine;
      if (act && act.kind === "change") {
        resultLine = `✓ 换装结果已保留：${esc(act.actor_name || actorName(act.actor_id))} 「${esc(act.from)} → ${esc(act.to)}」`;
      } else if (act && act.kind === "terminal") {
        resultLine = "✓ 终场确认：本场演出完成。";
      } else {
        resultLine = "✓ 已确认本场不换装，当前服装结果已保留。";
      }
      body.innerHTML = `
        <div class="cue-applied">${resultLine}
          <span class="spacer"></span>
          <button type="button" class="btn btn-small btn-danger-ghost" data-action="undo">↩ 撤销本场换装</button>
        </div>
        ${coverageHTML(hint.coverage)}
        <p class="hint-text">退回本场场末另选接场时，不会清空这条换装结果；若撤销，则其下已探索的分支会一并清除。</p>`;
      return;
    }

    if (hint.status === "conflict") {
      body.innerHTML = `
        <div class="cue-status conflict">
          <strong>✗ 本场无解，换装提示已撤下。</strong>
          <p style="margin:8px 0 0">${esc(hint.message || "")}</p>
        </div>
        ${conflictHTML(hint.conflicts, hint.dilemmas)}
        <div class="cue-actions">
          <a class="btn btn-primary" href="/setup">✎ 返回录入修改</a>
          <button type="button" class="btn" data-action="restart">↻ 重新试排</button>
        </div>`;
      return;
    }

    if (hint.status === "terminal") {
      body.innerHTML = `
        <div class="cue-status terminal">${esc(hint.message)}</div>
        <div class="cue-actions">
          <button type="button" class="btn btn-gold btn-lg" data-action="apply-terminal">确认本场演完 🎭</button>
        </div>`;
      return;
    }

    if (hint.status === "noop") {
      body.innerHTML = `
        <div class="cue-status noop">${esc(hint.message)}</div>
        ${coverageHTML(hint.coverage)}
        <div class="cue-actions">
          <button type="button" class="btn btn-primary btn-lg" data-action="apply-noop">确认：本场不换装</button>
        </div>`;
      return;
    }

    // change
    const a = hint.action;
    body.innerHTML = `
      <div class="cue-hero">
        <div class="cue-kicker">COSTUME CUE · 按当前服装计算</div>
        <div class="cue-change-line">
          <span class="actor-name">${esc(a.actor_name)}</span>
          <span class="cue-from">${esc(a.from)}</span>
          <span class="cue-arrow">➜</span>
          <span class="cue-to">${esc(a.to)}</span>
        </div>
        <p class="cue-why">${esc(hint.message)}</p>
      </div>
      ${coverageHTML(hint.coverage)}
      <div class="cue-actions">
        <button type="button" class="btn btn-gold btn-lg" data-action="apply-change">💡 执行换装并保留结果</button>
      </div>`;
  }

  function renderEnding(node) {
    const successors = model().edges.filter((e) => e.from === node.scene_id);
    const conflict = node.hint?.status === "conflict";

    if (conflict) {
      els.endingHint.textContent = "无解状态下不能选择接场";
      els.nextChoices.innerHTML = '<p class="ending-locked">换装提示已撤下，请先修改冲突的服装要求或接场关系，再重新试排。</p>';
      return;
    }

    if (!successors.length) {
      els.endingHint.textContent = "没有下一场";
      if (node.applied) {
        const depth = (() => {
          let d = 1, cur = node;
          while (cur.parent_id) { d++; cur = session.nodes[cur.parent_id]; }
          return d;
        })();
        els.nextChoices.innerHTML = `
          <div class="ending-terminal" style="grid-column:1/-1">
            <div class="et-title">🎭 全剧终 · 这条接场路径共 ${depth} 场</div>
            <p class="muted" style="margin:6px 0 14px">所有登台服装均满足要求，同条提示的分支保障已兑现。</p>
            <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap">
              <button type="button" class="btn btn-primary" data-action="restart">↻ 换个开场/分支重新试排</button>
              ${node.parent_id ? `<button type="button" class="btn" data-goto="${esc(node.parent_id)}">← 退回上场场末另选</button>` : ""}
            </div>
          </div>`;
      } else {
        els.nextChoices.innerHTML = '<p class="ending-locked">这是终场，请先在上方确认本场演出。</p>';
      }
      return;
    }

    if (!node.applied) {
      els.endingHint.textContent = "请先处理换装提示，再接场";
    } else {
      els.endingHint.textContent = `观众可在本场末选择 ${successors.length} 种接场（换装结果已保留，选择后进入下一场）`;
    }

    const childMap = new Map(node.children.map((c) => [c.scene_id, c.node_id]));
    els.nextChoices.innerHTML = successors
      .map((e) => {
        const target = sceneById(e.to);
        const childId = childMap.get(e.to);
        const child = childId ? session.nodes[childId] : null;
        const badge = child
          ? (child.hint?.status === "conflict"
              ? '<span class="nc-badge" style="background:rgba(239,111,108,.18);color:var(--bad);border-color:rgba(239,111,108,.45)">已探索·无解</span>'
              : child.applied
                ? '<span class="nc-badge">已探索·结果保留</span>'
                : '<span class="nc-badge" style="background:rgba(246,236,217,.1);color:var(--muted);border-color:rgba(246,236,217,.25)">已到达</span>')
          : "";
        return `<button type="button" class="next-choice" data-choose="${esc(e.to)}" ${node.applied ? "" : "disabled"}>
          <span class="nc-label">${badge} 接往《${esc(target?.name || e.to)}》</span>
          <span class="nc-meta">${node.applied ? "观众在场末选择此场" : "先执行/确认本场换装"}</span>
        </button>`;
      })
      .join("");
  }

  function renderTree(node) {
    const rows = [];
    const visit = (nid, depth) => {
      const n = session.nodes[nid];
      if (!n) return;
      const name = sceneById(n.scene_id)?.name || n.scene_id;
      let pill;
      if (n.hint?.status === "conflict") pill = '<span class="status-pill pill-conflict">无解</span>';
      else if (n.applied && n.applied_action?.kind === "change") pill = '<span class="status-pill pill-applied">已换装</span>';
      else if (n.applied) pill = '<span class="status-pill pill-applied">已确认</span>';
      else if (!session.nodes[nid].children?.length && n.hint?.status === "terminal") pill = '<span class="status-pill pill-terminal">终场</span>';
      else pill = '<span class="status-pill pill-pending">待处理</span>';
      rows.push(`<div class="tree-node ${n.id === node.id ? "current" : ""}" data-goto="${esc(n.id)}" style="padding-left:${12 + depth * 22}px">
        ${depth > 0 ? '<span class="tn-indent"></span>' : ""}
        <span>🎬 ${esc(name)}</span>${pill}
      </div>`);
      (n.children || []).forEach((c) => visit(c.node_id, depth + 1));
    };
    visit(session.root_node_id, 0);
    els.treeView.innerHTML = rows.join("");
  }

  // ---------------------------------------------------------------- 动作

  async function startSession(reset) {
    loading(true);
    try {
      const data = await api("/api/rehearsal/start", { method: "POST", body: { reset: !!reset } });
      session = data.session;
      currentNid = session.root_node_id;
      history.replaceState(null, "", "#/node/" + session.root_node_id);
      els.startPanel.hidden = true;
      els.rehearseApp.hidden = false;
      render();
      checkVersionBanner();
    } catch (err) {
      toast(err.message, "error");
      els.startPanel.hidden = false;
      els.rehearseApp.hidden = true;
    } finally {
      loading(false);
    }
  }

  async function applyCurrent() {
    const node = currentNode();
    loading(true);
    try {
      const data = await api(`/api/rehearsal/${session.id}/nodes/${node.id}/apply`, { method: "POST" });
      session = data.session;
      render();
      toast(node.hint?.status === "change" ? "换装已执行，结果已保留" : "已确认");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      loading(false);
    }
  }

  async function chooseScene(nextSceneId) {
    const node = currentNode();
    loading(true);
    try {
      const data = await api(`/api/rehearsal/${session.id}/nodes/${node.id}/choose`, {
        method: "POST",
        body: { next_scene_id: nextSceneId },
      });
      session = data.session;
      currentNid = data.current_node_id;
      gotoNode(data.current_node_id);
      render();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      loading(false);
    }
  }

  async function undoCurrent() {
    const node = currentNode();
    if (!confirm("撤销本场换装结果？该场之下已探索的分支将被清除（场次提示保留）。")) return;
    loading(true);
    try {
      const data = await api(`/api/rehearsal/${session.id}/nodes/${node.id}/undo`, { method: "POST" });
      session = data.session;
      render();
      toast("已撤销本场换装，可重新处理提示");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      loading(false);
    }
  }

  async function checkVersionBanner() {
    try {
      const show = await api("/api/show");
      if (session && show.version !== session.show_version) {
        els.versionBanner.hidden = false;
        els.versionBanner.innerHTML = `⚠️ 当前试排基于剧目 v${session.show_version} 的快照，而录入页已保存 v${show.version}
          （开场服装或要求可能已修改）。<button type="button" class="btn btn-small btn-gold" id="bannerRestart">按最新剧目重新试排</button>`;
        $("#bannerRestart")?.addEventListener("click", () => restart());
      } else {
        els.versionBanner.hidden = true;
      }
    } catch (e) { /* 忽略版本检查失败 */ }
  }

  function restart() {
    if (!confirm("将丢弃当前试排树与换装结果，按当前已保存剧目（含最新开场服装）从头试排。继续？")) return;
    startSession(true);
  }

  // ---------------------------------------------------------------- 事件委托

  document.addEventListener("click", (ev) => {
    const routeBtn = ev.target.closest("[data-route-target]");
    if (routeBtn) {
      openSnapshotRoute(routeBtn);
      return;
    }
    const gotoBtn = ev.target.closest("[data-goto]");
    if (gotoBtn) {
      gotoNode(gotoBtn.dataset.goto);
      return;
    }
    const chooseBtn = ev.target.closest("[data-choose]");
    if (chooseBtn && !chooseBtn.disabled) {
      chooseScene(chooseBtn.dataset.choose);
      return;
    }
    const actionBtn = ev.target.closest("[data-action]");
    if (!actionBtn) return;
    const action = actionBtn.dataset.action;
    if (action === "apply-change" || action === "apply-noop" || action === "apply-terminal") {
      applyCurrent();
    } else if (action === "undo") {
      undoCurrent();
    } else if (action === "restart") {
      restart();
    }
  });

  window.addEventListener("hashchange", () => {
    if (!session) return;
    const nid = parseHashNode();
    currentNid = nid && session.nodes[nid] ? nid : session.root_node_id;
    if (!session.nodes[currentNid]) currentNid = session.root_node_id;
    render();
  });

  $("#startBtn").addEventListener("click", () => startSession(false));
  $("#restartBtn").addEventListener("click", restart);

  // ---------------------------------------------------------------- 初始化

  async function init() {
    const params = new URLSearchParams(location.search);
    const forceNew = params.get("new") === "1";
    if (forceNew) history.replaceState(null, "", location.pathname);

    let active = null;
    let rehearsalData = null;
    try {
      rehearsalData = await api("/api/rehearsal");
      if (rehearsalData.active) active = rehearsalData.session;
    } catch (err) {
      toast("读取试排会话失败：" + err.message, "error");
    }

    if (active && !forceNew) {
      session = active;
      els.startPanel.hidden = true;
      els.rehearseApp.hidden = false;
      const hashNid = parseHashNode();
      currentNid = hashNid && session.nodes[hashNid] ? hashNid : session.root_node_id;
      if (!parseHashNode()) history.replaceState(null, "", "#/node/" + currentNid);
      render();
      checkVersionBanner();
    } else if (forceNew) {
      await startSession(true);
    } else {
      els.startPanel.hidden = false;
      els.rehearseApp.hidden = true;
      if (rehearsalData && rehearsalData.reason === "show_changed") {
        els.versionBanner.hidden = false;
        els.versionBanner.innerHTML =
          "⚠️ 已保存的剧目（可能修改了开场服装或要求）比当前试排快照更新。" +
          '<button type="button" class="btn btn-small btn-gold" id="startFreshBtn">按最新剧目开始新试排</button>';
        $("#startFreshBtn")?.addEventListener("click", () => startSession(true));
      }
    }
  }

  init();
})();
