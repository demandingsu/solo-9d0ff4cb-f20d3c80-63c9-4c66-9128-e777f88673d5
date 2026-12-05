"""规划引擎测试：样板求解、全路径策略验证、冲突诊断与模型校验。"""

import json
import random
import unittest
from pathlib import Path

from app.planner import (
    Planner,
    analyze_model,
    enumerate_paths,
    parse_model,
    verify_policy_on_all_paths,
)

SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples"


def load_sample(key: str) -> dict:
    return json.loads((SAMPLES_DIR / f"{key}.json").read_text(encoding="utf-8"))


class SampleSolvableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = load_sample("demo_solvable")
        cls.report = parse_model(cls.raw)
        assert cls.report.ok, cls.report.errors
        cls.show = cls.report.show
        cls.analysis = analyze_model(cls.raw)["analysis"]

    def test_validation_and_paths(self):
        self.assertEqual(self.report.errors, [])
        self.assertEqual(len(self.show.actor_ids), 4)
        self.assertEqual(self.show.first_id, "s1")
        paths = enumerate_paths(self.show)
        self.assertEqual(
            [[s for s in p] for p in paths],
            [["s1", "s2", "s4", "s6"], ["s1", "s3", "s5", "s6"]],
        )

    def test_root_hint_is_shared_change(self):
        self.assertTrue(self.analysis["feasible"])
        h = self.analysis["root_hint"]
        self.assertEqual(h["status"], "change")
        self.assertEqual(h["action"]["actor_id"], "a3")
        self.assertEqual(h["action"]["actor_name"], "苏晚")
        self.assertEqual(h["action"]["from"], "白纱裙")
        self.assertEqual(h["action"]["to"], "红舞裙")
        # 两种接场的保障都为真，且各有后续提示
        self.assertEqual(len(h["coverage"]), 2)
        self.assertTrue(all(c["feasible"] for c in h["coverage"]))

    def test_every_path_follows_hints_to_terminal(self):
        reports = verify_policy_on_all_paths(self.show)
        self.assertEqual(len(reports), 2)
        for rep in reports:
            self.assertTrue(rep["ok"], rep)
        # 路径 A 的提示序列（场次 -> 动作）
        path_a = reports[0]["steps"]
        self.assertEqual([s["scene_id"] for s in path_a], ["s1", "s2", "s4", "s6"])
        # 关键提示动作序列
        hints_a = [(s["scene_id"], (s["hint"] or {}).get("actor_id"),
                    (s["hint"] or {}).get("to")) for s in path_a]
        self.assertIn(("s1", "a3", "红舞裙"), hints_a)
        self.assertIn(("s2", "a4", "礼服"), hints_a)
        self.assertIn(("s4", "a2", "西装"), hints_a)
        self.assertTrue(path_a[-1]["terminal"])

        path_b = reports[1]["steps"]
        hints_b = [(s["scene_id"], (s["hint"] or {}).get("actor_id"),
                    (s["hint"] or {}).get("to")) for s in path_b]
        self.assertIn(("s1", "a3", "红舞裙"), hints_b)
        self.assertIn(("s3", "a2", "西装"), hints_b)
        self.assertIn(("s5", "a4", "礼服"), hints_b)

    def test_node_hints_match_design(self):
        """直接抽查各节点求解出的提示，锁定关键调度。"""
        p = Planner(self.show)
        c0 = p.encode(dict(self.show.opening))
        ok, w1 = p.solve_state("s1", c0)
        self.assertTrue(ok)
        self.assertEqual((w1["actor_id"], w1["to"]), ("a3", "红舞裙"))

        c1 = p.apply_action(c0, w1)
        ok, w2 = p.solve_state("s2", c1)
        self.assertTrue(ok)
        self.assertEqual((w2["actor_id"], w2["to"]), ("a4", "礼服"))

        c2 = p.apply_action(c1, w2)
        ok, w4 = p.solve_state("s4", c2)
        self.assertTrue(ok)
        self.assertEqual((w4["actor_id"], w4["to"]), ("a2", "西装"))

        ok, w3 = p.solve_state("s3", c1)
        self.assertTrue(ok)
        self.assertEqual((w3["actor_id"], w3["to"]), ("a2", "西装"))

        c3 = p.apply_action(c1, w3)
        ok, w5 = p.solve_state("s5", c3)
        self.assertTrue(ok)
        self.assertEqual((w5["actor_id"], w5["to"]), ("a4", "礼服"))


class ConflictSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = load_sample("demo_conflict")
        cls.report = parse_model(cls.raw)
        assert cls.report.ok, cls.report.errors
        cls.show = cls.report.show
        cls.planner = Planner(cls.show)
        cls.analysis = analyze_model(cls.raw)["analysis"]

    def test_sample_starts_with_all_cast_announcement(self):
        """新样板：全员登台的报幕 s0 打头，再接原首场 s1。"""
        self.assertEqual(self.show.first_id, "s0")
        s0 = self.show.scenes["s0"]
        self.assertEqual(set(s0.req), {"a1", "a2"})  # 全员登台
        self.assertEqual(s0.req["a1"], self.raw["opening"]["a1"])
        self.assertEqual(s0.req["a2"], self.raw["opening"]["a2"])
        self.assertIn(("s0", "s1"), self.show.edges)
        self.assertEqual(
            [list(p) for p in sorted(tuple(p) for p in enumerate_paths(self.show))],
            [["s0", "s1", "s2", "s4"], ["s0", "s1", "s3", "s5"]],
        )

    def test_infeasible_and_conflicts_listed(self):
        self.assertFalse(self.analysis["feasible"])
        root = self.analysis["root_hint"]
        self.assertEqual(root["status"], "conflict")
        scenes = {(c["scene_id"], c["actor_id"], c["required"]) for c in self.analysis["conflicts"]}
        self.assertIn(("s2", "a2", "礼服红"), scenes)
        self.assertIn(("s3", "a2", "铠甲"), scenes)
        # s0 报幕只有“不换装”一个候选且挡住 s1；s1 三个候选各顾不全 -> 4 个两难
        self.assertEqual(len(self.analysis["dilemmas"]), 4)
        labels = [d["hint_label"] for d in self.analysis["dilemmas"]]
        self.assertTrue(any("不换装" in x for x in labels))
        self.assertTrue(any("礼服红" in x for x in labels))
        self.assertTrue(any("铠甲" in x for x in labels))

    def test_conflict_merges_all_erroneous_entry_costumes(self):
        """回归：报幕前缀多一层递归后，父层合流不得覆盖子层合并的 current_options。"""
        by_key = {
            (c["scene_id"], c["actor_id"], c["required"]): c
            for c in self.analysis["conflicts"]
        }
        dance = by_key[("s2", "a2", "礼服红")]
        battlefield = by_key[("s3", "a2", "铠甲")]
        # 《舞会》要礼服红：无换装路线以“日常装”入场；走“换铠甲”候选则以“铠甲”入场
        self.assertEqual(
            sorted(dance["current_options"]), ["日常装", "铠甲"]
        )
        self.assertEqual(dance["current"], "日常装")
        # 《战场》要铠甲：错误入场服装为“日常装”与“礼服红”
        self.assertEqual(
            sorted(battlefield["current_options"]), ["日常装", "礼服红"]
        )

        # 直接调 diagnose 顶层（与 /api/analyze 同一起点）结论一致
        conflicts, _ = self.planner.diagnose(
            "s0", self.planner.encode(dict(self.show.opening))
        )
        direct = {
            (c["scene_id"], c["required"]): c["current_options"] for c in conflicts
        }
        self.assertEqual(sorted(direct[("s2", "礼服红")]), ["日常装", "铠甲"])
        self.assertEqual(sorted(direct[("s3", "铠甲")]), ["日常装", "礼服红"])

    def test_conflict_diagnosis_directly(self):
        c0 = self.planner.encode(dict(self.show.opening))
        ok, _ = self.planner.solve_state("s0", c0)
        self.assertFalse(ok)
        conflicts, dilemmas = self.planner.diagnose("s0", c0)
        self.assertTrue(conflicts)
        msgs = " ".join(c["message"] for c in conflicts)
        self.assertIn("舞会", msgs)
        self.assertIn("战场", msgs)
        self.assertTrue(dilemmas)

    def test_shortest_routes_for_every_variant(self):
        cases = [
            # target, expected scene chain, expected (scene -> action to next)
            ("s2", "a2", "礼服红", "日常装", ["s0", "s1", "s2"],
             {"s0": None, "s1": None}),
            ("s2", "a2", "礼服红", "铠甲", ["s0", "s1", "s2"],
             {"s0": None, "s1": ("a2", "日常装", "铠甲")}),
            ("s3", "a2", "铠甲", "日常装", ["s0", "s1", "s3"],
             {"s0": None, "s1": None}),
            ("s3", "a2", "铠甲", "礼服红", ["s0", "s1", "s3"],
             {"s0": None, "s1": ("a2", "日常装", "礼服红")}),
        ]
        c0 = dict(self.show.opening)
        for ts, ta, req, cur, chain, actions in cases:
            route = self.planner.shortest_reproduction(
                "s0", c0, ts, ta, req, cur
            )
            self.assertIsNotNone(route, f"route missing for {ts}/{cur}")
            self.assertEqual(
                [s["scene_id"] for s in route["steps"]], chain, cur
            )
            self.assertEqual(route["scene_count"], len(chain))
            self.assertEqual(
                route["change_count"],
                sum(1 for v in actions.values() if v is not None),
            )
            for step in route["steps"][:-1]:
                want = actions[step["scene_id"]]
                if want is None:
                    self.assertEqual(step["action_kind"], "noop", step)
                    self.assertIsNone(step["action"])
                else:
                    self.assertEqual(step["action_kind"], "change", step)
                    self.assertEqual(
                        (step["action"]["actor_id"],
                         step["action"]["from"],
                         step["action"]["to"]),
                        want,
                    )
            last = route["steps"][-1]
            self.assertEqual(last["action_kind"], "endpoint")
            self.assertEqual(last["conflict"]["current"], cur)
            self.assertEqual(last["conflict"]["required"], req)
            # 路线元信息回显起点/目标
            self.assertEqual(route["start"]["scene_id"], "s0")
            self.assertEqual(route["target"]["current"], cur)

    def test_route_transitions_follow_candidate_and_blocked_rule(self):
        """独立枚举所有“候选动作 -> 仍无解接场”的复现链，验证 BFS 路线最短且合法。"""
        c0 = self.planner.encode(dict(self.show.opening))
        target = ("s2", "a2", "礼服红", "铠甲")
        route = self.planner.shortest_reproduction("s0", c0, *target)
        chain = [s["scene_id"] for s in route["steps"]]

        # 1) 路线每一跳都必须是规划器候选动作之一，且跳向执行后仍无解的接场
        state = c0
        for i, step in enumerate(route["steps"][:-1]):
            sid = step["scene_id"]
            if step["action_kind"] == "change":
                dto = step["action"]
                action = {k: dto[k] for k in ("actor_id", "from", "to")}
            else:
                action = None
            candidates = self.planner.candidate_actions(sid, state)
            self.assertIn(action, candidates, f"action not candidate at {sid}")
            nxt = self.planner.apply_action(state, action)
            next_sid = route["steps"][i + 1]["scene_id"]
            self.assertIn(next_sid, self.show.succ[sid])
            self.assertFalse(
                self.planner.solve_state(next_sid, nxt)[0],
                f"route followed a feasible branch at {sid}->{next_sid}",
            )
            state = nxt
        # 终点确实是目标变体冲突
        self.assertTrue(self.planner.entry_violations(chain[-1], state))

        # 2) 暴力 DFS 枚举全部合法复现链长度，BFS 长度必须等于最小值
        def enumerate_lengths(sid, state, depth, acc):
            hit = self.planner._violation_match(
                sid, state, target[1], target[2], target[3]
            )
            if hit is not None:
                acc.append(depth)
                return
            if self.planner.entry_violations(sid, state):
                return
            for action in self.planner.candidate_actions(sid, state):
                ns = self.planner.apply_action(state, action)
                for t in self.show.succ.get(sid, ()):  # type: ignore[arg-type]
                    if not self.planner.solve_state(t, ns)[0]:
                        enumerate_lengths(t, ns, depth + 1, acc)

        lengths: list[int] = []
        enumerate_lengths("s0", c0, 1, lengths)
        self.assertTrue(lengths)
        self.assertEqual(route["scene_count"], min(lengths))

    def test_route_uses_arbitrary_snapshot_origin(self):
        """试排页语义：起点可以是某个会话节点的场次与入场服装，而非首场开场。"""
        # 模拟沿根提示执行“小夏 日常装→礼服红”后进入 s1 的快照状态
        state_at_s1 = self.planner.apply_action(
            self.planner.encode(dict(self.show.opening)),
            {"actor_id": "a2", "from": "日常装", "to": "礼服红"},
        )
        route = self.planner.shortest_reproduction(
            "s1",
            self.planner.decode(state_at_s1),
            "s3", "a2", "铠甲", "礼服红",
        )
        self.assertIsNotNone(route)
        self.assertEqual(
            [s["scene_id"] for s in route["steps"]], ["s1", "s3"]
        )
        self.assertEqual(route["steps"][0]["action_kind"], "noop")
        self.assertEqual(route["steps"][-1]["conflict"]["current"], "礼服红")


class ShortestRouteGraphTests(unittest.TestCase):
    """构造“短路线直达冲突 / 长路线绕场”的 DAG，验证 BFS 取场次最少者。"""

    def _show(self, raw):
        report = parse_model(raw)
        assert report.ok, report.errors
        return report.show

    def test_short_chain_beats_long_chain(self):
        raw = {
            "name": "长短路线",
            "first_scene_id": "s0",
            "actors": [{"id": "a1", "name": "甲"}],
            "opening": {"a1": "衣A"},
            "scenes": [
                {"id": "s0", "name": "起点",
                 "requirements": [{"actor": "a1", "costume": "衣A"}]},
                {"id": "s1", "name": "短冲突场",
                 "requirements": [{"actor": "a1", "costume": "衣B"}]},
                {"id": "s2", "name": "绕场一",
                 "requirements": [{"actor": "a1", "costume": "衣A"}]},
                {"id": "s3", "name": "绕场二",
                 "requirements": [{"actor": "a1", "costume": "衣A"}]},
            ],
            "edges": [
                {"from": "s0", "to": "s1"},
                {"from": "s0", "to": "s2"},
                {"from": "s2", "to": "s3"},
                {"from": "s3", "to": "s1"},
            ],
        }
        show = self._show(raw)
        p = Planner(show)
        route = p.shortest_reproduction(
            "s0", dict(show.opening), "s1", "a1", "衣B", "衣A"
        )
        self.assertIsNotNone(route)
        self.assertEqual([s["scene_id"] for s in route["steps"]], ["s0", "s1"])
        self.assertEqual(route["scene_count"], 2)

    def test_target_absent_returns_none(self):
        raw = load_sample("demo_tiny")
        show = parse_model(raw).show
        p = Planner(show)
        self.assertIsNone(
            p.shortest_reproduction(
                show.first_id, dict(show.opening), "s99", "a1", "x", "y"
            )
        )


class TinySampleTests(unittest.TestCase):
    def test_linear_hint_chain(self):
        raw = load_sample("demo_tiny")
        report = parse_model(raw)
        self.assertTrue(report.ok, report.errors)
        rep = verify_policy_on_all_paths(report.show)
        self.assertTrue(rep[0]["ok"])
        hints = [(s["scene_id"], (s["hint"] or {}).get("to")) for s in rep[0]["steps"]]
        self.assertIn(("s1", "西装"), hints)
        self.assertIn(("s2", "晚礼服"), hints)


class ValidationTests(unittest.TestCase):
    def _base(self):
        return {
            "name": "t", "first_scene_id": "s1",
            "actors": [{"id": "a1", "name": "甲"}],
            "opening": {"a1": "衣"},
            "scenes": [{"id": "s1", "name": "一", "requirements": [{"actor": "a1", "costume": "衣"}]}],
            "edges": [],
        }

    def test_cycle_rejected(self):
        m = self._base()
        m["scenes"].append({"id": "s2", "name": "二", "requirements": []})
        m["edges"] = [{"from": "s1", "to": "s2"}, {"from": "s2", "to": "s1"}]
        rep = parse_model(m)
        self.assertFalse(rep.ok)
        self.assertTrue(any("环" in e for e in rep.errors))

    def test_too_many_actors(self):
        m = self._base()
        m["actors"] = [{"id": f"a{i}", "name": f"演员{i}"} for i in range(5)]
        m["opening"] = {f"a{i}": "衣" for i in range(5)}
        rep = parse_model(m)
        self.assertTrue(any("最多 4 名" in e for e in rep.errors))

    def test_duplicate_edge_and_self_loop(self):
        m = self._base()
        m["scenes"].append({"id": "s2", "name": "二", "requirements": []})
        m["edges"] = [
            {"from": "s1", "to": "s2"}, {"from": "s1", "to": "s2"},
            {"from": "s1", "to": "s1"},
        ]
        rep = parse_model(m)
        joined = " ".join(rep.errors)
        self.assertIn("重复", joined)
        self.assertIn("自环", joined)

    def test_missing_opening_and_bad_actor_ref(self):
        m = self._base()
        m["opening"] = {}
        m["scenes"][0]["requirements"].append({"actor": "a9", "costume": "x"})
        rep = parse_model(m)
        joined = " ".join(rep.errors)
        self.assertIn("开场服装", joined)
        self.assertIn("不在演员名单", joined)

    def test_unreachable_scene_warns(self):
        m = self._base()
        m["scenes"].append({"id": "s9", "name": "孤岛场", "requirements": []})
        rep = parse_model(m)
        self.assertTrue(rep.ok, rep.errors)
        self.assertTrue(any("不可达" in w for w in rep.warnings))

    def test_first_scene_mismatch_is_infeasible_conflict(self):
        """开场服装与首场登台要求不一致：登台演员不能在本场换装 → 无解冲突。"""
        m = self._base()
        m["opening"]["a1"] = "睡衣"
        result = analyze_model(m)["analysis"]
        self.assertFalse(result["feasible"])
        c = result["conflicts"][0]
        self.assertEqual(c["scene_id"], "s1")
        self.assertEqual(c["required"], "衣")
        self.assertEqual(c["current"], "睡衣")


class RandomPropertyTests(unittest.TestCase):
    """随机小规模 DAG：可行则按提示必须走通所有路径；不可行则必有冲突条目。"""

    def test_random_models(self):
        rng = random.Random(20261205)
        for trial in range(300):
            n_actors = rng.randint(1, 4)
            n_scenes = rng.randint(1, 7)
            costumes = [f"服{i}" for i in range(rng.randint(1, 5))]
            actors = [{"id": f"a{i}", "name": f"演员{i}"} for i in range(n_actors)]
            opening = {f"a{i}": rng.choice(costumes) for i in range(n_actors)}
            scenes = []
            for si in range(n_scenes):
                reqs = []
                for ai in range(n_actors):
                    if rng.random() < 0.55:
                        reqs.append({"actor": f"a{ai}", "costume": rng.choice(costumes)})
                scenes.append({"id": f"s{si}", "name": f"场{si}", "requirements": reqs})
            edges = []
            for i in range(n_scenes):
                for j in range(i + 1, n_scenes):
                    if rng.random() < 0.28:
                        edges.append({"from": f"s{i}", "to": f"s{j}"})
            m = {
                "name": "random", "first_scene_id": "s0",
                "actors": actors, "opening": opening,
                "scenes": scenes, "edges": edges,
            }
            rep = parse_model(m)
            if not rep.ok:
                continue  # 随机数据可能触发重复等？这里 schema 不会，保险跳过
            analysis = analyze_model(m)["analysis"]
            if analysis["feasible"]:
                reports = verify_policy_on_all_paths(rep.show)
                self.assertTrue(reports, f"trial {trial}: no paths?")
                for r in reports:
                    self.assertTrue(r["ok"], f"trial {trial} path {r['path']} failed: {r['steps']}")
            else:
                self.assertTrue(analysis["conflicts"], f"trial {trial}: infeasible without conflicts")


if __name__ == "__main__":
    unittest.main(verbosity=2)
