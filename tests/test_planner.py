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
        cls.analysis = analyze_model(cls.raw)["analysis"]

    def test_infeasible_and_conflicts_listed(self):
        self.assertFalse(self.analysis["feasible"])
        root = self.analysis["root_hint"]
        self.assertEqual(root["status"], "conflict")
        scenes = {(c["scene_id"], c["actor_id"], c["required"]) for c in self.analysis["conflicts"]}
        self.assertIn(("s2", "a2", "礼服红"), scenes)
        self.assertIn(("s3", "a2", "铠甲"), scenes)
        # 每个候选提示（不换装 / 换红 / 换甲）都顾不全分支
        self.assertEqual(len(self.analysis["dilemmas"]), 3)
        labels = [d["hint_label"] for d in self.analysis["dilemmas"]]
        self.assertTrue(any("不换装" in x for x in labels))
        self.assertTrue(any("礼服红" in x for x in labels))
        self.assertTrue(any("铠甲" in x for x in labels))

    def test_conflict_diagnosis_directly(self):
        p = Planner(self.show)
        c0 = p.encode(dict(self.show.opening))
        ok, _ = p.solve_state("s1", c0)
        self.assertFalse(ok)
        conflicts, dilemmas = p.diagnose("s1", c0)
        self.assertTrue(conflicts)
        msgs = " ".join(c["message"] for c in conflicts)
        self.assertIn("舞会", msgs)
        self.assertIn("战场", msgs)
        self.assertTrue(dilemmas)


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
