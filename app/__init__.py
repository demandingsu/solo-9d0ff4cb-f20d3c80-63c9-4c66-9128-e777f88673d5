"""Flask 应用工厂与 HTTP 路由。

页面：
    GET /            首页（功能入口 + 当前剧目状态）
    GET /setup       舞监录入/编辑剧目
    GET /rehearse    互动试排台
    GET /help        规则与算法说明

API（JSON）：
    GET  /api/health
    GET  /api/samples
    GET  /api/samples/<key>
    GET  /api/show
    POST /api/show            保存剧目（结构校验失败返回 422）
    POST /api/analyze         对尚未保存的剧目做规划分析
    GET  /api/rehearsal       当前版本匹配的试排会话
    POST /api/rehearsal/start
    GET  /api/rehearsal/<sid>
    POST /api/rehearsal/<sid>/nodes/<nid>/apply
    POST /api/rehearsal/<sid>/nodes/<nid>/choose
    POST /api/rehearsal/<sid>/nodes/<nid>/undo
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request

from .planner import analyze_model
from .rehearsal import (
    RehearsalError,
    apply_hint,
    choose_next,
    get_session_or_404,
    path_to_root,
    start_session,
    undo_node,
)
from .store import Store, ValidationError

ROOT_DIR = Path(__file__).resolve().parent.parent


def create_app(config: dict[str, Any] | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).resolve().parent / "templates"),
        static_folder=str(Path(__file__).resolve().parent / "static"),
    )
    app.config["JSON_AS_ASCII"] = False
    app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False

    cfg = config or {}
    data_dir = cfg.get("DATA_DIR") or os.environ.get(
        "THEATER_DATA_DIR", str(ROOT_DIR / "data")
    )
    samples_dir = cfg.get("SAMPLES_DIR") or os.environ.get(
        "THEATER_SAMPLES_DIR", str(ROOT_DIR / "samples")
    )
    app.extensions["store"] = Store(data_dir, samples_dir)

    # -- 页面 ---------------------------------------------------------------

    @app.get("/")
    def page_index():
        return render_template("index.html")

    @app.get("/setup")
    def page_setup():
        return render_template("setup.html")

    @app.get("/rehearse")
    def page_rehearse():
        return render_template("rehearse.html")

    @app.get("/help")
    def page_help():
        return render_template("help.html")

    # -- 通用 API -----------------------------------------------------------

    @app.get("/api/health")
    def api_health():
        return jsonify({"ok": True, "service": "theater-dress-console"})

    @app.get("/api/samples")
    def api_samples():
        store: Store = app.extensions["store"]
        return jsonify({"ok": True, "samples": store.list_samples()})

    @app.get("/api/samples/<key>")
    def api_sample(key: str):
        store: Store = app.extensions["store"]
        model = store.get_sample(key)
        if model is None:
            return jsonify({"ok": False, "error": "示例不存在。"}), 404
        return jsonify({"ok": True, "model": model})

    @app.get("/api/show")
    def api_get_show():
        store: Store = app.extensions["store"]
        wrapper = store.get_show()
        result = analyze_model(wrapper.get("model", {}))
        return jsonify(
            {
                "ok": True,
                "model": wrapper.get("model"),
                "saved_at": wrapper.get("saved_at"),
                "version": wrapper.get("version"),
                **result,
            }
        )

    @app.post("/api/show")
    def api_save_show():
        payload = request.get_json(silent=True)
        model = payload.get("model") if isinstance(payload, dict) else payload
        if model is None:
            return jsonify({"ok": False, "errors": ["请求体需要包含剧目 model。"]}), 400
        store: Store = app.extensions["store"]
        try:
            wrapper = store.save_show(model)
        except ValidationError as exc:
            return jsonify({"ok": False, "errors": exc.errors}), 422
        result = analyze_model(wrapper["model"])
        return jsonify(
            {
                "ok": True,
                "wrapper": {
                    "version": wrapper["version"],
                    "saved_at": wrapper["saved_at"],
                },
                "model": wrapper["model"],
                **result,
            }
        )

    @app.post("/api/analyze")
    def api_analyze():
        payload = request.get_json(silent=True)
        model = payload.get("model") if isinstance(payload, dict) else payload
        if model is None:
            return jsonify({"ok": False, "errors": ["请求体需要包含剧目 model。"]}), 400
        return jsonify({"ok": True, **analyze_model(model)})

    # -- 试排会话 -----------------------------------------------------------

    @app.get("/api/rehearsal")
    def api_get_rehearsal_current():
        store: Store = app.extensions["store"]
        session = store.get_rehearsal()
        show = store.get_show()
        if session is None:
            return jsonify({"active": False, "reason": "no_session"})
        if session.get("show_version") != show.get("version"):
            return jsonify(
                {
                    "active": False,
                    "reason": "show_changed",
                    "session_id": session.get("id"),
                    "session_version": session.get("show_version"),
                    "show_version": show.get("version"),
                }
            )
        return jsonify({"active": True, "session": session})

    @app.post("/api/rehearsal/start")
    def api_start_rehearsal():
        store: Store = app.extensions["store"]
        payload = request.get_json(silent=True) or {}
        reset = bool(payload.get("reset", False))
        try:
            session = start_session(store, reset=reset)
        except RehearsalError as exc:
            return jsonify({"ok": False, "error": exc.message, "code": exc.code}), exc.status
        return jsonify({"ok": True, "session": session})

    @app.get("/api/rehearsal/<sid>")
    def api_get_rehearsal(sid: str):
        store: Store = app.extensions["store"]
        try:
            session = get_session_or_404(store, sid)
        except RehearsalError as exc:
            return jsonify({"ok": False, "error": exc.message}), exc.status
        return jsonify({"ok": True, "session": session})

    @app.post("/api/rehearsal/<sid>/nodes/<nid>/apply")
    def api_apply_node(sid: str, nid: str):
        store: Store = app.extensions["store"]
        with store.lock:
            try:
                session = get_session_or_404(store, sid)
                node = apply_hint(session, nid)
            except RehearsalError as exc:
                return jsonify({"ok": False, "error": exc.message, "code": exc.code}), exc.status
            store.save_rehearsal(session)
        return jsonify({"ok": True, "session": session, "node": node})

    @app.post("/api/rehearsal/<sid>/nodes/<nid>/choose")
    def api_choose_next(sid: str, nid: str):
        store: Store = app.extensions["store"]
        payload = request.get_json(silent=True) or {}
        next_scene_id = str(payload.get("next_scene_id", "")).strip()
        if not next_scene_id:
            return jsonify({"ok": False, "error": "缺少 next_scene_id。"}), 400
        with store.lock:
            try:
                session = get_session_or_404(store, sid)
                child_id = choose_next(session, nid, next_scene_id)
            except RehearsalError as exc:
                return jsonify({"ok": False, "error": exc.message, "code": exc.code}), exc.status
            store.save_rehearsal(session)
        return jsonify(
            {"ok": True, "session": session, "current_node_id": child_id}
        )

    @app.post("/api/rehearsal/<sid>/nodes/<nid>/undo")
    def api_undo_node(sid: str, nid: str):
        store: Store = app.extensions["store"]
        with store.lock:
            try:
                session = get_session_or_404(store, sid)
                node = undo_node(session, nid)
            except RehearsalError as exc:
                return jsonify({"ok": False, "error": exc.message, "code": exc.code}), exc.status
            store.save_rehearsal(session)
        return jsonify({"ok": True, "session": session, "node": node})

    @app.get("/api/rehearsal/<sid>/nodes/<nid>/path")
    def api_node_path(sid: str, nid: str):
        store: Store = app.extensions["store"]
        try:
            session = get_session_or_404(store, sid)
            chain = path_to_root(session, nid)
        except RehearsalError as exc:
            return jsonify({"ok": False, "error": exc.message}), exc.status
        return jsonify({"ok": True, "path": [n["id"] for n in chain]})

    # -- 错误处理 -----------------------------------------------------------

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "接口不存在。"}), 404
        return render_template("index.html"), 404

    @app.errorhandler(500)
    def server_error(err):
        app.logger.exception("服务器错误: %s", err)
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "服务器内部错误，请查看日志。"}), 500
        return "服务器内部错误", 500

    return app


app = create_app()
