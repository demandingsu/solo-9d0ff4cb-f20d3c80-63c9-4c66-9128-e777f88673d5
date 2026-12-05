"""互动剧场换装台 —— 纯 Python 领域模型与规划引擎（不依赖 Flask）。

核心规则（来自任务描述）：

* 最多四名演员，每名演员有一套开场服装。
* 每个场次规定若干登台演员及其必须穿着的服装。
* 场次之间的接场关系构成有向无环图（DAG），有且仅有一个首场。
* 每场至多给出一次换装提示，且只能由“本场未登台”的演员换装；
  换装在本场进行，结果对之后的接场生效。
* 观众在场末才选择下一场；同一条换装提示必须让该场的每一种接场
  （以及接场之后的所有分支）都能继续演完。

规划用记忆化的全称量词递归 ``W(sid, C)`` 判定：

    W(s, C) = 入场服装 C 满足 s 的登台要求，且
              （s 是终场，或）
              存在一个本场换装动作 h（允许“不换装”），使得
              对 s 的每一条出边 t，都有 W(t, apply(h, C))。

注意 h 在分支选择之前一次性确定，而进入各分支后可以按当时状态
重新给出各自的提示 —— 这正是“同一条提示覆盖每种接场”的形式化。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Optional

ACTOR_LIMIT = 4
MAX_SCENES = 60
MAX_CONFLICTS = 24
MAX_DILEMMAS = 8


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Scene:
    id: str
    name: str
    # actor_id -> 该场要求的服装
    req: dict[str, str]


@dataclass(frozen=True)
class Show:
    name: str
    first_id: str
    actor_ids: tuple[str, ...]
    actor_names: dict[str, str]
    opening: dict[str, str]
    scenes: dict[str, Scene]
    scene_order: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]
    succ: dict[str, tuple[str, ...]]
    pred: dict[str, tuple[str, ...]]
    topo: tuple[str, ...]

    def scene_name(self, sid: str) -> str:
        return self.scenes[sid].name


@dataclass
class ValidationReport:
    errors: list[str]
    warnings: list[str]
    show: Optional[Show] = None

    @property
    def ok(self) -> bool:
        return not self.errors and self.show is not None


# ---------------------------------------------------------------------------
# 解析与校验
# ---------------------------------------------------------------------------


def _s(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def parse_model(raw: Any) -> ValidationReport:
    """把网页提交的原始 JSON 校验并规范化为 :class:`Show`。"""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(raw, dict):
        return ValidationReport(["剧目数据必须是 JSON 对象。"], [])

    name = _s(raw.get("name")) or "未命名剧目"
    first_id = _s(raw.get("first_scene_id"))

    raw_actors = raw.get("actors")
    if not isinstance(raw_actors, list) or not raw_actors:
        errors.append("至少需要录入 1 名演员（最多 4 名）。")
        raw_actors = []
    if len(raw_actors) > ACTOR_LIMIT:
        errors.append(f"演员最多 {ACTOR_LIMIT} 名，当前录入了 {len(raw_actors)} 名。")

    actor_ids: list[str] = []
    actor_names: dict[str, str] = {}
    seen_actor_ids: set[str] = set()
    seen_actor_names: set[str] = set()
    for i, a in enumerate(raw_actors):
        if not isinstance(a, dict):
            errors.append(f"第 {i + 1} 名演员的数据格式不正确。")
            continue
        aid = _s(a.get("id")) or f"a{i + 1}"
        aname = _s(a.get("name"))
        if not aname:
            errors.append(f"第 {i + 1} 名演员缺少姓名。")
            continue
        if aid in seen_actor_ids:
            errors.append(f"演员 ID 重复：{aid}。")
        if aname in seen_actor_names:
            errors.append(f"演员姓名重复：“{aname}”，请使用不同姓名以便区分。")
        seen_actor_ids.add(aid)
        seen_actor_names.add(aname)
        actor_ids.append(aid)
        actor_names[aid] = aname

    opening_raw = raw.get("opening")
    opening: dict[str, str] = {}
    if not isinstance(opening_raw, dict):
        opening_raw = {}
        if actor_ids:
            errors.append("缺少每名演员的开场服装（opening）。")
    for aid in actor_ids:
        costume = _s(opening_raw.get(aid))
        if not costume:
            errors.append(f"演员“{actor_names.get(aid, aid)}”缺少开场服装。")
        opening[aid] = costume

    raw_scenes = raw.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        errors.append("至少需要录入 1 个场次。")
        raw_scenes = []
    if len(raw_scenes) > MAX_SCENES:
        errors.append(f"场次最多 {MAX_SCENES} 个，当前 {len(raw_scenes)} 个。")

    scenes: dict[str, Scene] = {}
    scene_order: list[str] = []
    seen_scene_ids: set[str] = set()
    for i, sc in enumerate(raw_scenes):
        if not isinstance(sc, dict):
            errors.append(f"第 {i + 1} 个场次的数据格式不正确。")
            continue
        sid = _s(sc.get("id")) or f"s{i + 1}"
        sname = _s(sc.get("name")) or f"第{i + 1}场"
        if sid in seen_scene_ids:
            errors.append(f"场次 ID 重复：{sid}。")
            continue
        seen_scene_ids.add(sid)
        req: dict[str, str] = {}
        reqs = sc.get("requirements")
        if not isinstance(reqs, list):
            reqs = []
        for j, rq in enumerate(reqs):
            if not isinstance(rq, dict):
                errors.append(f"场次“{sname}”第 {j + 1} 条服装要求格式不正确。")
                continue
            aid = _s(rq.get("actor"))
            costume = _s(rq.get("costume"))
            if aid not in actor_names:
                errors.append(f"场次“{sname}”的登台演员 {aid or '(空)'} 不在演员名单中。")
                continue
            if not costume:
                errors.append(f"场次“{sname}”中演员“{actor_names[aid]}”缺少所需服装。")
                continue
            if aid in req:
                errors.append(f"场次“{sname}”中演员“{actor_names[aid]}”重复登记了服装要求。")
                continue
            req[aid] = costume
        scenes[sid] = Scene(id=sid, name=sname, req=req)
        scene_order.append(sid)

    if not first_id:
        errors.append("请指定首场。")
    elif first_id not in scenes:
        errors.append(f"指定的首场（{first_id}）不在场次列表中。")

    raw_edges = raw.get("edges")
    if not isinstance(raw_edges, list):
        raw_edges = []
    edges: list[tuple[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    for i, e in enumerate(raw_edges):
        if not isinstance(e, dict):
            errors.append(f"第 {i + 1} 条接场关系格式不正确。")
            continue
        u = _s(e.get("from")) or _s(e.get("source"))
        v = _s(e.get("to")) or _s(e.get("target"))
        if u not in scenes:
            errors.append(f"第 {i + 1} 条接场关系的起点场次不存在：{u or '(空)'}。")
            continue
        if v not in scenes:
            errors.append(f"第 {i + 1} 条接场关系的终点场次不存在：{v or '(空)'}。")
            continue
        if u == v:
            errors.append(f"接场关系不能自环：《{scenes[u].name}》→ 自身。")
            continue
        if (u, v) in seen_edges:
            errors.append(f"接场关系重复：《{scenes[u].name}》→《{scenes[v].name}》。")
            continue
        seen_edges.add((u, v))
        edges.append((u, v))

    # 建图 + 环检测（Kahn）
    succ: dict[str, list[str]] = {sid: [] for sid in scene_order}
    pred: dict[str, list[str]] = {sid: [] for sid in scene_order}
    for u, v in edges:
        succ[u].append(v)
        pred[v].append(u)
    for sid in succ:
        succ[sid].sort(key=lambda x: scenes[x].name)
        pred[sid].sort(key=lambda x: scenes[x].name)

    indeg = {sid: len(pred[sid]) for sid in scene_order}
    queue = [sid for sid in scene_order if indeg[sid] == 0]
    topo: list[str] = []
    while queue:
        # 稳定顺序，便于测试与展示
        queue.sort(key=lambda x: scene_order.index(x))
        sid = queue.pop(0)
        topo.append(sid)
        for v in succ[sid]:
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    if len(topo) != len(scene_order):
        cycle_nodes = [sid for sid in scene_order if indeg[sid] > 0]
        names = " → ".join(scenes[s].name for s in cycle_nodes[:6])
        errors.append(f"接场关系必须不成环，但检测到环（涉及：{names}）。")

    # 从首场可达性
    reachable: set[str] = set()
    if first_id in scenes:
        stack = [first_id]
        while stack:
            sid = stack.pop()
            if sid in reachable:
                continue
            reachable.add(sid)
            stack.extend(succ.get(sid, []))
        for sid in scene_order:
            if sid not in reachable:
                warnings.append(
                    f"场次《{scenes[sid].name}》从首场不可达，试排不会走到它；"
                    "如确属正剧请补充接场关系。"
                )

    if errors:
        return ValidationReport(errors=errors, warnings=warnings, show=None)

    show = Show(
        name=name,
        first_id=first_id,
        actor_ids=tuple(actor_ids),
        actor_names=actor_names,
        opening=opening,
        scenes=scenes,
        scene_order=tuple(scene_order),
        edges=tuple(edges),
        succ={k: tuple(v) for k, v in succ.items()},
        pred={k: tuple(v) for k, v in pred.items()},
        topo=tuple(topo),
    )
    return ValidationReport(errors=[], warnings=warnings, show=show)


# ---------------------------------------------------------------------------
# 规划引擎
# ---------------------------------------------------------------------------


class Planner:
    """对单个已校验剧目做状态空间规划与冲突诊断。"""

    def __init__(self, show: Show):
        self.show = show
        self.costumes: list[str] = sorted(
            set(show.opening.values())
            | {c for sc in show.scenes.values() for c in sc.req.values()}
        )
        self._actor_index = {aid: i for i, aid in enumerate(show.actor_ids)}
        self._descendants = self._build_descendants()
        self._targets = self._build_targets()
        self._memo: dict[tuple[str, tuple[str, ...]], tuple[bool, Optional[dict]]] = {}

    # -- 图与目标服装 -------------------------------------------------------

    def _build_descendants(self) -> dict[str, set[str]]:
        desc: dict[str, set[str]] = {sid: set() for sid in self.show.scene_order}
        for sid in reversed(self.show.topo):
            for t in self.show.succ.get(sid, ()):  # type: ignore[arg-type]
                desc[sid].add(t)
                desc[sid] |= desc[t]
        return desc

    def _build_targets(self) -> dict[str, dict[str, set[str]]]:
        """每场中，某演员在所有下游场次被要求的服装集合。"""
        targets: dict[str, dict[str, set[str]]] = {
            sid: {aid: set() for aid in self.show.actor_ids}
            for sid in self.show.scene_order
        }
        for sid in self.show.scene_order:
            for d in self._descendants[sid]:
                for aid, costume in self.show.scenes[d].req.items():
                    targets[sid][aid].add(costume)
        return targets

    # -- 状态编解码 ---------------------------------------------------------

    def encode(self, costumes: dict[str, str]) -> tuple[str, ...]:
        return tuple(costumes.get(aid, "") for aid in self.show.actor_ids)

    def decode(self, state: tuple[str, ...]) -> dict[str, str]:
        return {aid: state[i] for i, aid in enumerate(self.show.actor_ids)}

    def apply_action(
        self, state: tuple[str, ...], action: Optional[dict[str, str]]
    ) -> tuple[str, ...]:
        if action is None:
            return state
        i = self._actor_index[action["actor_id"]]
        nxt = list(state)
        nxt[i] = action["to"]
        return tuple(nxt)

    # -- 入场检查与候选动作 -------------------------------------------------

    def entry_violations(
        self, sid: str, state: tuple[str, ...]
    ) -> list[dict[str, str]]:
        sc = self.show.scenes[sid]
        out: list[dict[str, str]] = []
        for aid, required in sc.req.items():
            current = state[self._actor_index[aid]]
            if current != required:
                out.append(
                    {
                        "actor_id": aid,
                        "actor_name": self.show.actor_names.get(aid, aid),
                        "required": required,
                        "current": current,
                    }
                )
        return out

    def candidate_actions(
        self, sid: str, state: tuple[str, ...]
    ) -> list[Optional[dict[str, str]]]:
        """候选提示，``None`` 表示“本场不换装”，始终排在最前（优先最简方案）。"""
        actions: list[Optional[dict[str, str]]] = [None]
        on_stage = self.show.scenes[sid].req
        for aid in self.show.actor_ids:
            if aid in on_stage:
                # 本场登台的演员不能在本场换装。
                continue
            current = state[self._actor_index[aid]]
            for to in sorted(self._targets[sid].get(aid, set())):
                if to == current:
                    continue
                actions.append(
                    {"actor_id": aid, "from": current, "to": to}
                )
        return actions

    # -- 核心递归 -----------------------------------------------------------

    def solve_state(
        self, sid: str, state: tuple[str, ...]
    ) -> tuple[bool, Optional[dict[str, str]]]:
        """返回 ``(是否可演完, 本场采用的提示动作)``。

        动作 ``None`` 表示选择“不换装”；终场只要入场合法即成功。
        """
        key = (sid, state)
        cached = self._memo.get(key)
        if cached is not None:
            return cached

        if self.entry_violations(sid, state):
            result: tuple[bool, Optional[dict[str, str]]] = (False, None)
            self._memo[key] = result
            return result

        successors = self.show.succ.get(sid, ())
        if not successors:
            result = (True, None)
            self._memo[key] = result
            return result

        result = (False, None)
        for action in self.candidate_actions(sid, state):
            next_state = self.apply_action(state, action)
            covers_all = True
            for t in successors:
                ok, _ = self.solve_state(t, next_state)
                if not ok:
                    covers_all = False
                    break
            if covers_all:
                result = (True, action)
                break

        self._memo[key] = result
        return result

    # -- 给网页的提示 DTO ---------------------------------------------------

    def _action_dto(self, action: dict[str, str]) -> dict[str, Any]:
        aid = action["actor_id"]
        return {
            "actor_id": aid,
            "actor_name": self.show.actor_names.get(aid, aid),
            "from": action["from"],
            "to": action["to"],
        }

    def hint_for(self, sid: str, costumes: dict[str, str]) -> dict[str, Any]:
        state = self.encode(costumes)
        violations = self.entry_violations(sid, state)
        if violations:
            conflicts, dilemmas = self.diagnose(sid, state)
            return {
                "status": "conflict",
                "message": "当前服装无法满足本场登台要求，且登台演员不能在本场换装。",
                "conflicts": conflicts,
                "dilemmas": dilemmas,
            }

        successors = self.show.succ.get(sid, ())
        if not successors:
            return {
                "status": "terminal",
                "action": None,
                "message": f"《{self.show.scenes[sid].name}》是终场，演员已按要求登场，演完即结束，无需再换装。",
                "coverage": [],
            }

        ok, witness = self.solve_state(sid, state)
        if not ok:
            conflicts, dilemmas = self.diagnose(sid, state)
            return {
                "status": "conflict",
                "action": None,
                "message": "不存在一条能同时覆盖所有接场的换装提示，已撤下提示。",
                "conflicts": conflicts,
                "dilemmas": dilemmas,
                "coverage": [],
            }

        coverage: list[dict[str, Any]] = []
        after = self.apply_action(state, witness)
        for t in successors:
            tok, tw = self.solve_state(t, after)
            brief = None
            if tok and tw is not None:
                brief = self._action_dto(tw)
            elif tok:
                brief = {"noop": True}
            coverage.append(
                {
                    "scene_id": t,
                    "scene_name": self.show.scenes[t].name,
                    "feasible": bool(tok),
                    "next_hint": brief,
                }
            )

        if witness is None:
            return {
                "status": "noop",
                "action": None,
                "message": "按当前服装，本场不需要换装：不换装也能让每一种接场继续演完。",
                "coverage": coverage,
            }
        dto = self._action_dto(witness)
        return {
            "status": "change",
            "action": dto,
            "message": (
                f"请 {dto['actor_name']}（本场未登台）把服装从“{dto['from']}”"
                f"换成“{dto['to']}”。这一条提示对本场全部 {len(successors)} 种接场都成立。"
            ),
            "coverage": coverage,
        }

    # -- 冲突诊断 -----------------------------------------------------------

    def _conflict_entry(
        self,
        sid: str,
        item: dict[str, str],
        trail: tuple[str, ...],
    ) -> dict[str, Any]:
        trail_names = [self.show.scenes[x].name for x in trail if x in self.show.scenes]
        return {
            "code": "costume_requirement",
            "scene_id": sid,
            "scene_name": self.show.scenes[sid].name,
            "actor_id": item["actor_id"],
            "actor_name": item["actor_name"],
            "required": item["required"],
            "current": item["current"],
            "trail": trail_names,
            "message": (
                f"《{self.show.scenes[sid].name}》要求{item['actor_name']}登台穿"
                f"“{item['required']}”，当前却是“{item['current']}”；"
                f"{item['actor_name']}在该场登台，规则上不能在本场换装。"
            ),
        }

    @staticmethod
    def _merge_conflicts(
        conflicts: list[dict[str, Any]],
        order_index: dict[str, int],
    ) -> list[dict[str, Any]]:
        """按 (场次, 演员, 所需服装) 合流冲突。

        同一条冲突可能经多条失败复现路线到达，对应的“错误入场服装”不同；
        这里把所有观测到的 ``current`` 并入 ``current_options``。注意递归的
        每一层都会合流一次，父层绝不能用首个 ``current`` 覆盖子层已经合并好的
        ``current_options``（报幕前缀样板曾因此漏掉变体）。
        """
        deduped: dict[tuple[str, str, str], dict[str, Any]] = {}
        for c in conflicts:
            key = (c["scene_id"], c["actor_id"], c["required"])
            incoming_opts = list(
                c.get("current_options") or [c.get("current")]
            )
            if key not in deduped:
                opts: list[str] = []
                for cur in incoming_opts:
                    if cur and cur not in opts:
                        opts.append(cur)
                if c.get("current") and c["current"] not in opts:
                    opts.insert(0, c["current"])
                c["current_options"] = opts
                deduped[key] = c
                continue

            rep = deduped[key]
            opts = rep.setdefault(
                "current_options", [rep.get("current")]
            )
            for cur in incoming_opts:
                if cur and cur not in opts:
                    opts.append(cur)
            if not rep.get("current") and c.get("current"):
                rep["current"] = c["current"]

        merged = list(deduped.values())
        merged.sort(
            key=lambda c: (order_index.get(c["scene_id"], 999), c["actor_id"])
        )
        return merged

    def _finalize_conflicts(
        self, conflicts: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        order_index = {sid: i for i, sid in enumerate(self.show.scene_order)}
        return self._merge_conflicts(conflicts, order_index)[:MAX_CONFLICTS]

    def diagnose(
        self,
        sid: str,
        state: tuple[str, ...],
        trail: tuple[str, ...] = (),
        seen: Optional[set[tuple[str, tuple[str, ...]]]] = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """递归找出导致无解的具体场次/服装要求，以及“一条提示顾不全”的两难。"""
        if seen is None:
            seen = set()
        conflicts: list[dict[str, Any]] = []
        dilemmas: list[dict[str, Any]] = []

        violations = self.entry_violations(sid, state)
        if violations:
            for item in violations:
                conflicts.append(self._conflict_entry(sid, item, trail))
            return self._finalize_conflicts(conflicts), dilemmas

        successors = self.show.succ.get(sid, ())
        if not successors:
            return conflicts, dilemmas

        for action in self.candidate_actions(sid, state):
            next_state = self.apply_action(state, action)
            blocked = [
                t for t in successors if not self.solve_state(t, next_state)[0]
            ]
            if not blocked:
                continue

            if action is None:
                label = "本场不换装"
                hint_dto = None
            else:
                d = self._action_dto(action)
                label = f"{d['actor_name']}：“{d['from']}”→“{d['to']}”"
                hint_dto = d
            dilemmas.append(
                {
                    "code": "shared_hint_cannot_cover_all_branches",
                    "scene_id": sid,
                    "scene_name": self.show.scenes[sid].name,
                    "hint": hint_dto,
                    "hint_label": label,
                    "blocked_branches": [
                        {"scene_id": t, "scene_name": self.show.scenes[t].name}
                        for t in blocked
                    ],
                    "message": (
                        f"在《{self.show.scenes[sid].name}》采用提示「{label}」后，"
                        f"以下接场无法继续演完："
                        + "、".join(f"《{self.show.scenes[t].name}》" for t in blocked)
                        + "。"
                    ),
                }
            )

            for t in blocked:
                mark = (t, next_state)
                if mark in seen:
                    continue
                seen.add(mark)
                c_sub, d_sub = self.diagnose(
                    t, next_state, trail + (sid,), seen
                )
                conflicts.extend(c_sub)
                dilemmas.extend(d_sub)

        # 合流去重：同一场次同一演员同一要求只保留一条，
        # 并把各条失败路线上的错误入场服装全部并入 current_options。
        conflicts = self._finalize_conflicts(conflicts)

        # 按场次顺序稳定输出
        order_index = {sid: i for i, sid in enumerate(self.show.scene_order)}
        dilemmas.sort(key=lambda d: order_index.get(d["scene_id"], 999))
        return conflicts, dilemmas[:MAX_DILEMMAS]

    # -- 最短复现路线 -------------------------------------------------------

    ROUTE_RULE_TEXT = (
        "逐场沿用规划器候选动作（不换装 / 一名本场未登台演员的一次换装），"
        "执行该动作后只进入仍无解的接场；按场次数 BFS 取最少路线，"
        "同长度时按候选动作与接场的稳定顺序取第一条。"
    )

    def _violation_match(
        self,
        sid: str,
        state: tuple[str, ...],
        target_actor_id: str,
        target_required: Optional[str],
        target_current: Optional[str],
    ) -> Optional[dict[str, str]]:
        for item in self.entry_violations(sid, state):
            if item["actor_id"] != target_actor_id:
                continue
            if target_required is not None and item["required"] != target_required:
                continue
            if target_current is not None and item["current"] != target_current:
                continue
            return item
        return None

    def shortest_reproduction(
        self,
        start_sid: str,
        start_costumes: dict[str, str] | tuple[str, ...],
        target_scene_id: str,
        target_actor_id: str,
        target_required: Optional[str] = None,
        target_current: Optional[str] = None,
        max_states: int = 20000,
    ) -> Optional[dict[str, Any]]:
        """从本次分析起点 ``(start_sid, start_costumes)`` 求到目标冲突变体的
        **经过场次最少**的复现路线。

        图上的每次转移严格按诊断递归的规则构造：

        1. 在当前场次用 :meth:`candidate_actions` 枚举候选动作（``None`` 为
           “不换装”，顺序与规划器一致）；
        2. 应用动作得到下一状态；
        3. 对该场每条接场边 ``u→t``，仅当 ``solve_state(t, 下一状态)``
           仍为无解时才沿该接场前进。

        BFS 按“场次数”分层，首次命中目标
        ``(target_scene_id, target_actor_id, required, current)`` 的路线即
        最短路线；同长度命中顺序由候选排序决定，结果稳定。起点本身就是冲突场
        时返回只含一场的路线。找不到时返回 ``None``。
        """
        if start_sid not in self.show.scenes:
            return None
        if target_scene_id not in self.show.scenes:
            return None
        if target_actor_id not in self.show.actor_ids:
            return None

        if isinstance(start_costumes, dict):
            start_state = self.encode(start_costumes)
        else:
            start_state = tuple(start_costumes)

        start_key: tuple[str, tuple[str, ...]] = (start_sid, start_state)
        # parent[key] = (上一个 key, 在上一场采用的候选动作)；起点为 None。
        parent: dict[
            tuple[str, tuple[str, ...]],
            Optional[tuple[tuple[str, tuple[str, ...]], Optional[dict[str, str]]]],
        ] = {start_key: None}
        queue: deque[tuple[str, tuple[str, ...]]] = deque([start_key])

        found_key: Optional[tuple[str, tuple[str, ...]]] = None
        found_hit: Optional[dict[str, str]] = None

        while queue:
            key = queue.popleft()
            sid, state = key
            hit = self._violation_match(
                sid, state, target_actor_id, target_required, target_current
            )
            if hit is not None:
                found_key = key
                found_hit = hit
                break
            # 到达一个入场即冲突、但不是目标变体的场次：复现链在此终止
            # （diagnose 遇到入场违规也会立即返回，不再继续选动作）。
            if self.entry_violations(sid, state):
                continue
            successors = self.show.succ.get(sid, ())
            if not successors:
                continue

            for action in self.candidate_actions(sid, state):
                next_state = self.apply_action(state, action)
                for t in successors:  # 接场顺序与规划器一致（按场次名稳定排序）
                    if self.solve_state(t, next_state)[0]:
                        # 执行该动作后此接场仍可演完 -> 不属于失败复现链
                        continue
                    nkey = (t, next_state)
                    if nkey in parent:
                        continue
                    if len(parent) >= max_states:
                        return None
                    parent[nkey] = (key, action)
                    queue.append(nkey)

        if found_key is None or found_hit is None:
            return None

        # 回溯按键链
        chain: list[tuple[str, tuple[str, ...]]] = []
        cur: Optional[tuple[str, tuple[str, ...]]] = found_key
        while cur is not None:
            chain.append(cur)
            link = parent[cur]
            if link is None:
                break
            cur = link[0]
        chain.reverse()

        steps: list[dict[str, Any]] = []
        for i, (sid, state) in enumerate(chain):
            scene = self.show.scenes[sid]
            is_last = i == len(chain) - 1
            step: dict[str, Any] = {
                "index": i,
                "scene_id": sid,
                "scene_name": scene.name,
                "entry_costumes": self.decode(state),
                "action": None,
                "action_kind": "endpoint" if is_last else "noop",
                "action_label": "",
            }
            if is_last:
                step["conflict"] = found_hit
                step["action_label"] = (
                    f"冲突场：{found_hit['actor_name']} 本场登台，须穿"
                    f"“{found_hit['required']}”，入场实际却是“{found_hit['current']}”，"
                    "登台演员不能在本场换装。"
                )
            else:
                _prev_key, action = parent[chain[i + 1]]  # type: ignore[index]
                if action is None:
                    step["action_kind"] = "noop"
                    step["action_label"] = "本场不换装（沿用候选动作“不换装”，沿仍无解的接场继续）"
                else:
                    dto = self._action_dto(action)
                    step["action"] = dto
                    step["action_kind"] = "change"
                    step["action_label"] = (
                        f"{dto['actor_name']}（本场未登台）在本场把服装从"
                        f"“{dto['from']}”换成“{dto['to']}”，随后沿仍无解的接场继续。"
                    )
            steps.append(step)

        start_scene = self.show.scenes[start_sid]
        return {
            "start": {
                "scene_id": start_sid,
                "scene_name": start_scene.name,
                "costumes": self.decode(start_state),
            },
            "target": {
                "scene_id": target_scene_id,
                "scene_name": self.show.scenes[target_scene_id].name,
                "actor_id": target_actor_id,
                "actor_name": self.show.actor_names.get(
                    target_actor_id, target_actor_id
                ),
                "required": found_hit["required"],
                "current": found_hit["current"],
            },
            "scene_count": len(steps),
            "change_count": sum(s["action_kind"] == "change" for s in steps),
            "steps": steps,
            "rule": self.ROUTE_RULE_TEXT,
        }


# ---------------------------------------------------------------------------
# 路径统计与整剧分析
# ---------------------------------------------------------------------------


def enumerate_paths(show: Show) -> list[list[str]]:
    """枚举从首场到终场（无出边）的所有接场路径。"""
    paths: list[list[str]] = []

    def walk(sid: str, trail: list[str]) -> None:
        nxt = show.succ.get(sid, ())
        if not nxt:
            paths.append(trail[:])
            return
        for t in nxt:
            walk(t, trail + [t])

    walk(show.first_id, [show.first_id])
    return paths


def analyze_model(raw: Any) -> dict[str, Any]:
    """供 /api/analyze 与页面使用的整剧分析结果。"""
    report = parse_model(raw)
    base: dict[str, Any] = {
        "ok": report.ok,
        "errors": report.errors,
        "warnings": report.warnings,
    }
    if not report.ok or report.show is None:
        base["analysis"] = None
        return base

    show = report.show
    planner = Planner(show)
    root_hint = planner.hint_for(show.first_id, dict(show.opening))
    conflicts = root_hint.get("conflicts", [])
    dilemmas = root_hint.get("dilemmas", [])
    feasible = root_hint["status"] in ("change", "noop", "terminal")

    paths = enumerate_paths(show)
    base["analysis"] = {
        "feasible": feasible,
        "root_hint": root_hint,
        "conflicts": conflicts,
        "dilemmas": dilemmas,
        "path_count": len(paths),
        "paths": [
            [show.scenes[s].name for s in p] for p in paths[:20]
        ],
        "actor_count": len(show.actor_ids),
        "scene_count": len(show.scene_order),
        "edge_count": len(show.edges),
        "costume_count": len(planner.costumes),
    }
    return base


def verify_policy_on_all_paths(show: Show) -> list[dict[str, Any]]:
    """测试/自检用：沿每条接场路径严格按求解器给出的提示走一遍。

    返回每条路径的逐场记录；任何入场不满足或无解都会在记录中暴露。
    """
    planner = Planner(show)
    reports: list[dict[str, Any]] = []
    for path in enumerate_paths(show):
        state = planner.encode(dict(show.opening))
        steps: list[dict[str, Any]] = []
        ok = True
        for i, sid in enumerate(path):
            violations = planner.entry_violations(sid, state)
            if violations:
                ok = False
                steps.append({"scene_id": sid, "ok": False, "violations": violations})
                break
            feasible, witness = planner.solve_state(sid, state)
            if not feasible:
                ok = False
                steps.append({"scene_id": sid, "ok": False, "reason": "no_witness"})
                break
            dto = planner._action_dto(witness) if witness else None
            steps.append(
                {
                    "scene_id": sid,
                    "scene_name": show.scenes[sid].name,
                    "ok": True,
                    "hint": dto,
                    "terminal": not show.succ.get(sid),
                }
            )
            state = planner.apply_action(state, witness)
        reports.append({"path": [show.scenes[s].name for s in path], "ok": ok, "steps": steps})
    return reports
