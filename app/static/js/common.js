/* 公共工具：API 封装、Toast、HTML 转义 */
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

  window.Theater = { esc, toast, api, loading };
})();
