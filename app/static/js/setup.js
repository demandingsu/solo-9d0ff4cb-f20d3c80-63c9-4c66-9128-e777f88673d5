/* 舞监录入台：剧目模型编辑、校验/分析结果渲染、保存与示例载入 */
(function () {
  "use strict";
  const {
    esc,
    toast,
    api,
    conflictListHTML,
    openRoute,
    openRouteLoading,
    openRouteError,
  } = window.Theater;

  // checkedModel 始终是最近一次「检查方案 / 保存」所对应的草稿快照，
  // 复现路线接口只取这份本次检查的草稿（而非编辑器里可能已再改动的内容）。
  const state = { model: null, checkedModel: null };

  const $ = (sel) => document.querySelector(sel);
  const els = {
    name: $("#showName"),
    first: $("#firstSceneSelect"),
    actorList: $("#actorList"),
    actorCount: $("#actorCount"),
    sceneList: $("#sceneList"),
    edgeList: $("#edgeList"),
    analysisBody: $("#analysisBody"),
    saveMeta: $("#saveMeta"),
  };

  // ------------------------------------------------------------------ 模型

  function blankModel() {
    return {
      name: "",
      first_scene_id: "s1",
      actors: [
        { id: "a1", name: "" },
        { id: "a2", name: "" },
      ],
      opening: { a1: "", a2: "" },
      scenes: [
        { id: "s1", name: "第一场", requirements: [] },
        { id: "s2", name: "第二场", requirements: [] },
      ],
      edges: [{ from: "s1", to: "s2" }],
    };
  }

  function clone(m) {
    return JSON.parse(JSON.stringify(m));
  }

  function nextId(prefix, existing) {
    let max = 0;
    existing.forEach((id) => {
      const n = parseInt(String(id).replace(/\D/g, ""), 10);
      if (!Number.isNaN(n)) max = Math.max(max, n);
    });
    return `${prefix}${max + 1}`;
  }

  function reqOf(scene, actorId) {
    return (scene.requirements || []).find((r) => r.actor === actorId);
  }

  // ------------------------------------------------------------------ 渲染

  function renderAll() {
    renderName();
    renderFirstSelect();
    renderActors();
    renderScenes();
    renderEdges();
  }

  function renderName() {
    if (document.activeElement !== els.name) els.name.value = state.model.name || "";
  }

  function renderFirstSelect() {
    const m = state.model;
    const opts = m.scenes
      .map((s) => `<option value="${esc(s.id)}"${s.id === m.first_scene_id ? " selected" : ""}>${esc(s.name || s.id)}</option>`)
      .join("");
    els.first.innerHTML = opts || '<option value="">（暂无场次）</option>';
    if (m.first_scene_id && !m.scenes.some((s) => s.id === m.first_scene_id)) {
      m.first_scene_id = m.scenes[0] ? m.scenes[0].id : "";
      els.first.value = m.first_scene_id;
    }
  }

  function renderActors() {
    const m = state.model;
    els.actorCount.textContent = `${m.actors.length}/4`;
    els.actorList.innerHTML = m.actors
      .map((a, i) => {
        const opening = m.opening[a.id] || "";
        return `
        <div class="actor-row" data-actor-row="${esc(a.id)}">
          <div>
            <label class="field-label">演员姓名（第 ${i + 1} 位）</label>
            <input type="text" maxlength="20" placeholder="例如：林夏"
              data-actor-id="${esc(a.id)}" data-field="actor-name" value="${esc(a.name)}">
          </div>
          <div>
            <label class="field-label">开场服装</label>
            <input type="text" maxlength="40" placeholder="例如：校服"
              data-actor-id="${esc(a.id)}" data-field="opening" value="${esc(opening)}">
          </div>
          <button type="button" class="icon-btn" data-action="remove-actor" data-id="${esc(a.id)}"
            title="删除该演员" aria-label="删除演员">✕</button>
        </div>`;
      })
      .join("");
  }

  function renderScenes() {
    const m = state.model;
    els.sceneList.innerHTML = m.scenes
      .map((s, si) => {
        const castRows = m.actors
          .map((a) => {
            const rq = reqOf(s, a.id);
            const checked = !!rq;
            const costume = rq ? rq.costume : "";
            return `
            <div class="cast-row ${checked ? "" : "is-off"}" data-cast-row="${esc(s.id)}-${esc(a.id)}">
              <label class="cast-check">
                <input type="checkbox" data-scene-id="${esc(s.id)}" data-actor-id="${esc(a.id)}"
                  data-field="cast" ${checked ? "checked" : ""}>
                <span>${esc(a.name || a.id)}</span>
              </label>
              <span></span>
              <div class="cast-costume">
                <input type="text" maxlength="40" placeholder="本场所需服装"
                  data-scene-id="${esc(s.id)}" data-actor-id="${esc(a.id)}" data-field="costume"
                  value="${esc(costume)}" ${checked ? "" : "disabled"}>
              </div>
            </div>`;
          })
          .join("");
        return `
        <div class="scene-card" data-scene-card="${esc(s.id)}">
          <div class="scene-card-head">
            <span class="scene-index">${si + 1}</span>
            <input type="text" maxlength="40" placeholder="场次名称，例如：第一场·站台"
              data-scene-id="${esc(s.id)}" data-field="scene-name" value="${esc(s.name)}">
            <button type="button" class="icon-btn scene-remove" data-action="remove-scene" data-id="${esc(s.id)}"
              title="删除该场次" aria-label="删除场次">✕</button>
          </div>
          <div class="scene-body">
            <div class="cast-grid">${castRows}</div>
          </div>
        </div>`;
      })
      .join("") || '<p class="muted">还没有场次，点击「＋ 添加场次」。</p>';
  }

  function sceneOptions(selectedId) {
    return state.model.scenes
      .map((s) => `<option value="${esc(s.id)}"${s.id === selectedId ? " selected" : ""}>${esc(s.name || s.id)}</option>`)
      .join("");
  }

  function renderEdges() {
    const m = state.model;
    if (!m.edges.length) {
      els.edgeList.innerHTML = '<p class="edge-empty">暂无接场关系。单场剧目可不添加；多场剧目请登记“场末 → 下一场”。</p>';
      return;
    }
    els.edgeList.innerHTML = m.edges
      .map((e, i) => `
      <div class="edge-row" data-edge-row="${i}">
        <select data-edge-i="${i}" data-side="from" aria-label="接场起点">${sceneOptions(e.from)}</select>
        <span class="edge-arrow">➜</span>
        <select data-edge-i="${i}" data-side="to" aria-label="接场终点">${sceneOptions(e.to)}</select>
        <button type="button" class="icon-btn" data-action="remove-edge" data-index="${i}" title="删除接场">✕</button>
      </div>`)
      .join("");
  }

  // ------------------------------------------------------------------ 分析结果

  function hintBrief(h) {
    if (!h) return "";
    if (h.status === "change" && h.action) {
      return `${h.action.actor_name}：${h.action.from} → ${h.action.to}`;
    }
    if (h.status === "noop") return "本场不换装";
    if (h.status === "terminal") return "终场";
    return h.status;
  }

  function renderAnalysis(payload) {
    const errors = payload.errors || [];
    const warnings = payload.warnings || [];
    const a = payload.analysis;
    let html = "";

    if (errors.length) {
      html += `<div class="alert alert-error"><strong>结构校验未通过（保存会被拒绝）：</strong>
        <ul>${errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>`;
    }
    if (warnings.length) {
      html += `<div class="alert alert-warn"><strong>提醒：</strong>
        <ul>${warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>`;
    }

    if (!a) {
      if (!errors.length) html += '<p class="muted">暂无分析结果。</p>';
      els.analysisBody.innerHTML = html;
      return;
    }

    if (a.feasible) {
      const h = a.root_hint || {};
      html += `<div class="alert alert-ok"><strong>✓ 存在稳健换装方案</strong>
        —— 首场提示可覆盖全部 ${a.path_count} 条接场路径（${a.scene_count} 场 / ${a.actor_count} 演员 / ${a.edge_count} 接场）。</div>`;
      html += `<div class="root-cue">
        <div class="cue-kicker" style="font-size:.72rem;letter-spacing:.24em;color:var(--gold)">首场换装提示（按开场服装计算）</div>
        <div class="cue-arrow-line" style="margin-top:6px">${esc(h.message || hintBrief(h))}</div>`;
      if (h.status === "change" && h.action) {
        html += `<div style="margin-top:8px">
          <span class="cue-from">${esc(h.action.from)}</span><span class="cue-arrow">➜</span>
          <span class="cue-to">${esc(h.action.to)}</span>
          <span class="muted" style="margin-left:8px">${esc(h.action.actor_name)} 本场未登台</span></div>`;
      }
      if (h.coverage && h.coverage.length) {
        html += '<div class="mini-coverage">';
        h.coverage.forEach((c) => {
          html += `<div class="mini-branch">
            <span class="${c.feasible ? "dot-ok" : "dot-bad"}">${c.feasible ? "✓" : "✗"}</span>
            <span>接往《${esc(c.scene_name)}》可继续演完</span>
            <span class="muted">（下一场提示：${esc(hintBrief(c.next_hint))}）</span></div>`;
        });
        html += "</div>";
      }
      html += "</div>";
      if (a.paths && a.paths.length) {
        html += '<details class="muted" style="margin-top:6px"><summary>查看全部接场路径</summary><ul style="padding-left:18px;margin:8px 0 0">';
        a.paths.forEach((p) => { html += `<li>${p.map(esc).join(" → ")}</li>`; });
        html += "</ul></details>";
      }
    } else {
      html += `<div class="alert alert-error"><strong>✗ 无解：已撤下换装提示</strong>
        —— 不存在一条能同时覆盖所有接场的首场提示。共 ${(a.conflicts || []).length} 条冲突要求、
        ${(a.dilemmas || []).length} 个分支两难。请按下列场次与服装要求调整录入。</div>`;

      if (a.dilemmas && a.dilemmas.length) {
        html += "<h3 class='block-title' style='margin-top:4px'>同条提示的分支两难</h3>";
        a.dilemmas.forEach((d) => {
          html += `<div class="dilemma-item">
            <div class="dl-label">《${esc(d.scene_name)}》提示「${esc(d.hint_label)}」</div>
            <p>${esc(d.message)}</p></div>`;
        });
      }
      if (a.conflicts && a.conflicts.length) {
        html += "<h3 class='block-title'>冲突的场次与服装要求（每条已列全错误入场服装）</h3>";
        html += '<p class="hint-text" style="margin:0 0 4px">同一条“需要服装”可能在不同失败路线上以不同的错误入场服装出现；点击任一错误服装，查看从本次检查草稿起点出发、经过场次最少的复现路线与沿途换装标注。</p>';
        html += conflictListHTML(a.conflicts);
      }
    }
    els.analysisBody.innerHTML = html;
  }

  // ------------------------------------------------------------------ 事件

  els.name.addEventListener("input", () => { state.model.name = els.name.value; });
  els.first.addEventListener("change", () => { state.model.first_scene_id = els.first.value; });

  els.actorList.addEventListener("input", (ev) => {
    const t = ev.target;
    const id = t.dataset.actorId;
    const field = t.dataset.field;
    if (!id || !field) return;
    const actor = state.model.actors.find((a) => a.id === id);
    if (!actor) return;
    if (field === "actor-name") actor.name = t.value;
    if (field === "opening") state.model.opening[id] = t.value;
  });

  els.actorList.addEventListener("click", (ev) => {
    const btn = ev.target.closest('button[data-action="remove-actor"]');
    if (!btn) return;
    const id = btn.dataset.id;
    const actor = state.model.actors.find((a) => a.id === id);
    if (!confirm(`删除演员“${actor?.name || id}”？其开场服装与所有场次中的登台要求也会一并移除。`)) return;
    state.model.actors = state.model.actors.filter((a) => a.id !== id);
    delete state.model.opening[id];
    state.model.scenes.forEach((s) => {
      s.requirements = (s.requirements || []).filter((r) => r.actor !== id);
    });
    renderAll();
    toast("已删除演员");
  });

  $("#addActorBtn").addEventListener("click", () => {
    if (state.model.actors.length >= 4) { toast("最多只能录入 4 名演员。", "error"); return; }
    const id = nextId("a", state.model.actors.map((a) => a.id));
    state.model.actors.push({ id, name: "" });
    state.model.opening[id] = "";
    renderActors();
    const rows = els.actorList.querySelectorAll(".actor-row");
    const last = rows[rows.length - 1];
    last && last.querySelector('input[data-field="actor-name"]')?.focus();
  });

  els.sceneList.addEventListener("input", (ev) => {
    const t = ev.target;
    const sid = t.dataset.sceneId;
    const field = t.dataset.field;
    if (!sid || !field) return;
    const scene = state.model.scenes.find((s) => s.id === sid);
    if (!scene) return;
    if (field === "scene-name") {
      scene.name = t.value;
      renderFirstSelect();
      renderEdges(); // 下拉中的场次名同步
    } else if (field === "costume") {
      const aid = t.dataset.actorId;
      const rq = reqOf(scene, aid);
      if (rq) rq.costume = t.value;
    }
  });

  els.sceneList.addEventListener("change", (ev) => {
    const t = ev.target;
    if (t.dataset.field !== "cast") return;
    const sid = t.dataset.sceneId;
    const aid = t.dataset.actorId;
    const scene = state.model.scenes.find((s) => s.id === sid);
    if (!scene) return;
    const row = t.closest(".cast-row");
    const costumeInput = row?.querySelector('input[data-field="costume"]');
    if (t.checked) {
      scene.requirements = scene.requirements || [];
      if (!reqOf(scene, aid)) {
        scene.requirements.push({ actor: aid, costume: costumeInput?.value || "" });
      }
      row?.classList.remove("is-off");
      if (costumeInput) { costumeInput.disabled = false; costumeInput.focus(); }
    } else {
      scene.requirements = (scene.requirements || []).filter((r) => r.actor !== aid);
      row?.classList.add("is-off");
      if (costumeInput) { costumeInput.disabled = true; }
    }
  });

  els.sceneList.addEventListener("click", (ev) => {
    const btn = ev.target.closest('button[data-action="remove-scene"]');
    if (!btn) return;
    const id = btn.dataset.id;
    const scene = state.model.scenes.find((s) => s.id === id);
    if (!confirm(`删除场次《${scene?.name || id}》？相关接场关系也会移除。`)) return;
    state.model.scenes = state.model.scenes.filter((s) => s.id !== id);
    state.model.edges = state.model.edges.filter((e) => e.from !== id && e.to !== id);
    if (state.model.first_scene_id === id) {
      state.model.first_scene_id = state.model.scenes[0] ? state.model.scenes[0].id : "";
    }
    renderAll();
    toast("已删除场次");
  });

  $("#addSceneBtn").addEventListener("click", () => {
    if (state.model.scenes.length >= 60) { toast("场次数量已达上限。", "error"); return; }
    const id = nextId("s", state.model.scenes.map((s) => s.id));
    state.model.scenes.push({ id, name: `新场次 ${state.model.scenes.length + 1}`, requirements: [] });
    if (!state.model.first_scene_id) state.model.first_scene_id = id;
    renderAll();
    const card = els.sceneList.querySelector(`[data-scene-card="${id}"] input`);
    card && card.focus();
  });

  els.edgeList.addEventListener("change", (ev) => {
    const t = ev.target;
    const i = Number(t.dataset.edgeI);
    const side = t.dataset.side;
    if (!Number.isInteger(i) || !state.model.edges[i]) return;
    state.model.edges[i][side] = t.value;
  });

  els.edgeList.addEventListener("click", (ev) => {
    const btn = ev.target.closest('button[data-action="remove-edge"]');
    if (!btn) return;
    const i = Number(btn.dataset.index);
    state.model.edges.splice(i, 1);
    renderEdges();
  });

  $("#addEdgeBtn").addEventListener("click", () => {
    if (state.model.scenes.length < 2) { toast("至少需要两个场次才能添加接场。", "error"); return; }
    const first = state.model.first_scene_id || state.model.scenes[0].id;
    const other = state.model.scenes.find((s) => s.id !== first) || state.model.scenes[0];
    state.model.edges.push({ from: first, to: other.id });
    renderEdges();
  });

  $("#blankBtn").addEventListener("click", () => {
    if (!confirm("清空当前编辑器内容并载入空白模板？（已保存的剧目不受影响，直到你再次保存。）")) return;
    state.model = blankModel();
    renderAll();
    els.analysisBody.innerHTML = '<p class="muted">已载入空白模板，请填写演员姓名、开场服装与各场要求。</p>';
    toast("已载入空白模板");
  });

  $("#sampleBar").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("button[data-sample]");
    if (!btn) return;
    await loadSample(btn.dataset.sample);
  });

  async function loadSample(key, autoCheck) {
    try {
      const data = await api(`/api/samples/${encodeURIComponent(key)}`);
      state.model = clone(data.model);
      renderAll();
      toast(`已载入示例：${state.model.name}`);
      if (autoCheck !== false) runCheck();
    } catch (err) {
      toast("载入示例失败：" + err.message, "error");
    }
  }

  async function runCheck() {
    if (!state.model) return;
    state.checkedModel = clone(state.model); // 本次检查的草稿快照
    window.Theater.loading(true);
    try {
      const payload = await api("/api/analyze", { method: "POST", body: { model: state.checkedModel } });
      renderAnalysis(payload);
    } catch (err) {
      els.analysisBody.innerHTML = `<div class="alert alert-error">检查失败：${esc(err.message)}</div>`;
    } finally {
      window.Theater.loading(false);
    }
  }

  async function openDraftRoute(btn) {
    const target = {
      scene_id: btn.dataset.sceneId,
      actor_id: btn.dataset.actorId,
      required: btn.dataset.required || "",
      current: btn.dataset.current || "",
    };
    const label = `《${btn.dataset.sceneName || target.scene_id}》· ${btn.dataset.actorName || target.actor_id} · 错误入场“${target.current}”`;
    openRouteLoading(label);
    try {
      const model = state.checkedModel || state.model;
      const data = await api("/api/analyze/route", { method: "POST", body: { model, target } });
      openRoute(data.route, label);
    } catch (err) {
      openRouteError(err.message);
    }
  }

  // 冲突变体芯片点击（事件委托，分析面板每次重渲染都生效）
  els.analysisBody.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-route-target]");
    if (btn) openDraftRoute(btn);
  });

  async function saveModel(andRehearse) {
    state.checkedModel = clone(state.model); // 本次保存/检查对应的草稿
    window.Theater.loading(true);
    try {
      const payload = await api("/api/show", { method: "POST", body: { model: state.model } });
      renderAnalysis(payload);
      els.saveMeta.textContent = `✓ 已保存（版本 v${payload.wrapper.version}，${payload.wrapper.saved_at.replace("T", " ")}）`;
      toast("剧目已保存");
      if (andRehearse) window.location.href = "/rehearse?new=1";
    } catch (err) {
      if (err.data && err.data.errors) {
        renderAnalysis({ errors: err.data.errors, warnings: [], analysis: null });
      } else {
        els.analysisBody.innerHTML = `<div class="alert alert-error">保存失败：${esc(err.message)}</div>`;
      }
      toast(err.message || "保存失败", "error");
    } finally {
      window.Theater.loading(false);
    }
  }

  $("#checkBtn").addEventListener("click", runCheck);
  $("#saveBtn").addEventListener("click", () => saveModel(false));
  $("#saveRehearseBtn").addEventListener("click", () => saveModel(true));

  // ------------------------------------------------------------------ 初始化

  async function init() {
    const params = new URLSearchParams(location.search);
    const sampleKey = params.get("sample");
    if (sampleKey) {
      await loadSample(sampleKey);
      return;
    }
    try {
      const data = await api("/api/show");
      state.model = clone(data.model || blankModel());
      state.checkedModel = clone(state.model); // 首屏分析即基于已保存草稿
      renderAll();
      renderAnalysis({ errors: data.errors || [], warnings: data.warnings || [], analysis: data.analysis });
      els.saveMeta.textContent = `当前已保存版本 v${data.version || 1}${data.saved_at ? "（" + data.saved_at.replace("T", " ") + "）" : ""}`;
    } catch (err) {
      state.model = blankModel();
      renderAll();
      toast("读取已保存剧目失败，已载入空白模板：" + err.message, "error");
    }
  }

  init();
})();
