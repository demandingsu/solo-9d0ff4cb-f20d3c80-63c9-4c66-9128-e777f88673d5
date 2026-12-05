"""试排会话：以“场次节点树”保留每场的换装结果与分支探索。

每个节点对应一次进入某场次的状态：

* ``entry_costumes`` —— 进入该场时的服装（首场即开场服装）；
* ``hint``           —— 规划器在该状态下给出的同条稳健提示；
* ``applied`` / ``applied_action`` / ``costumes_after``
                      —— 舞监在该场执行（或确认不换装）后保留的结果；
* ``children``        —— 在场末选择过的下一场（同一场次只建一个子节点，
                         退回该场另选时直接复用，换装结果不丢）。
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from .planner import Planner, parse_model
from .store import Store, now_iso


class RehearsalError(Exception):
    def __init__(self, message: str, status: int = 409, code: str = "rehearsal_error"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _new_session_id() -> str:
    return "rs_" + uuid.uuid4().hex[:10]


def start_session(store: Store, reset: bool = False) -> dict[str, Any]:
    """从当前已保存剧目的开场服装创建（或重置）试排会话。"""
    with store.lock:
        if not reset:
            existing = store.get_rehearsal()
            show = store.get_show()
            if existing and existing.get("show_version") == show.get("version"):
                return existing

        wrapper = store.get_show()
        model = wrapper["model"]
        report = parse_model(model)
        if report.errors or report.show is None:
            raise RehearsalError(
                "当前剧目存在结构问题，无法开始试排：" + "；".join(report.errors[:5]),
                status=422,
                code="invalid_show",
            )
        show = report.show
        planner = Planner(show)
        root_hint = planner.hint_for(show.first_id, dict(show.opening))

        root: dict[str, Any] = {
            "id": "n1",
            "scene_id": show.first_id,
            "parent_id": None,
            "via_edge": None,
            "entry_costumes": dict(show.opening),
            "hint": root_hint,
            "applied": False,
            "applied_action": None,
            "costumes_after": None,
            "children": [],
            "created_at": now_iso(),
        }
        session = {
            "id": _new_session_id(),
            "show_version": wrapper.get("version", 1),
            "model": model,
            "created_at": now_iso(),
            "saved_at": now_iso(),
            "root_node_id": "n1",
            "seq": 1,
            "nodes": {"n1": root},
        }
        store.save_rehearsal(session)
        return session


def get_session_or_404(store: Store, sid: str) -> dict[str, Any]:
    session = store.get_rehearsal()
    if session is None or session.get("id") != sid:
        raise RehearsalError("试排会话不存在或已被重置，请重新开始试排。", 404, "no_session")
    return session


def get_node(session: dict[str, Any], nid: str) -> dict[str, Any]:
    node = session.get("nodes", {}).get(nid)
    if node is None:
        raise RehearsalError(f"场次节点 {nid} 不存在。", 404, "no_node")
    return node


def apply_hint(session: dict[str, Any], nid: str) -> dict[str, Any]:
    """执行节点上的提示（change）或确认不换装（noop/terminal）。幂等。"""
    node = get_node(session, nid)
    if node.get("applied"):
        return node

    hint = node.get("hint") or {}
    status = hint.get("status")
    entry = dict(node["entry_costumes"])

    if status == "conflict":
        raise RehearsalError(
            "该场次没有可覆盖所有接场的换装提示，提示已撤下，不能执行换装。"
            "请返回录入页修改服装要求或接场关系后重新试排。",
            409,
            "hint_conflict",
        )

    if status == "change":
        action = hint.get("action")
        if not action or not action.get("actor_id"):
            raise RehearsalError("换装提示数据不完整。", 409, "bad_hint")
        after = dict(entry)
        after[action["actor_id"]] = action["to"]
        node["applied_action"] = {
            "actor_id": action["actor_id"],
            "actor_name": action.get("actor_name"),
            "from": action["from"],
            "to": action["to"],
            "kind": "change",
        }
        node["costumes_after"] = after
    elif status in ("noop", "terminal"):
        node["applied_action"] = {"kind": status, "label": hint.get("message", "")}
        node["costumes_after"] = dict(entry)
    else:
        raise RehearsalError(f"未知的提示状态：{status!r}。", 409, "bad_hint")

    node["applied"] = True
    node["applied_at"] = now_iso()
    return node


def choose_next(session: dict[str, Any], nid: str, next_scene_id: str) -> str:
    """在场末选择下一场；返回（新建或已存在的）子节点 id。"""
    node = get_node(session, nid)
    if not node.get("applied"):
        raise RehearsalError(
            "请先按当前服装处理本场换装提示（执行换装或确认不换装），再选择下一场。",
            409,
            "hint_not_applied",
        )

    report = parse_model(session["model"])
    if report.errors or report.show is None:
        raise RehearsalError("会话中的剧目快照已损坏。", 422, "bad_snapshot")
    show = report.show

    if next_scene_id not in show.scenes:
        raise RehearsalError("下一场不存在。", 400, "bad_scene")
    if (node["scene_id"], next_scene_id) not in show.edges:
        raise RehearsalError(
            f"《{show.scene_name(node['scene_id'])}》到《{show.scene_name(next_scene_id)}》"
            "没有登记接场关系，观众不能这样选场。",
            400,
            "bad_edge",
        )

    # 同一场次已探索过则复用节点 —— 保留此前该分支的换装结果。
    for child in node.get("children", []):
        if child["scene_id"] == next_scene_id:
            return child["node_id"]

    session["seq"] = int(session.get("seq", 1)) + 1
    child_id = f"n{session['seq']}"
    entry = dict(node["costumes_after"] or node["entry_costumes"])
    planner = Planner(show)
    child_hint = planner.hint_for(next_scene_id, entry)

    child = {
        "id": child_id,
        "scene_id": next_scene_id,
        "parent_id": nid,
        "via_edge": {"from": node["scene_id"], "to": next_scene_id},
        "entry_costumes": entry,
        "hint": child_hint,
        "applied": False,
        "applied_action": None,
        "costumes_after": None,
        "children": [],
        "created_at": now_iso(),
    }
    session["nodes"][child_id] = child
    node.setdefault("children", []).append(
        {"scene_id": next_scene_id, "node_id": child_id}
    )
    return child_id


def undo_node(session: dict[str, Any], nid: str) -> dict[str, Any]:
    """撤销某场的换装结果，并清掉其下已探索的分支树（该场本身保留）。"""
    node = get_node(session, nid)

    doomed: list[str] = []
    stack = [nid]
    while stack:
        cur_id = stack.pop()
        cur = session["nodes"].get(cur_id)
        if not cur:
            continue
        for ch in cur.get("children", []):
            cid = ch["node_id"]
            if cid not in doomed and cid != nid:
                doomed.append(cid)
                stack.append(cid)

    for cid in doomed:
        session["nodes"].pop(cid, None)

    node["children"] = []
    node["applied"] = False
    node["applied_action"] = None
    node["costumes_after"] = None
    node.pop("applied_at", None)
    return node


def path_to_root(session: dict[str, Any], nid: str) -> list[dict[str, Any]]:
    """从根到指定节点的节点列表（面包屑用）。"""
    chain: list[dict[str, Any]] = []
    cur_id: Optional[str] = nid
    while cur_id:
        node = session["nodes"].get(cur_id)
        if not node:
            break
        chain.append(node)
        cur_id = node.get("parent_id")
    chain.reverse()
    return chain
