"""Flask API 与试排会话树的端到端测试（使用临时数据目录）。"""

import json
import tempfile
import unittest
from pathlib import Path

from app import create_app

SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples"


def sample(key):
    return json.loads((SAMPLES_DIR / f"{key}.json").read_text(encoding="utf-8"))


class ApiAndRehearsalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(
            {"DATA_DIR": self.tmp.name, "SAMPLES_DIR": str(SAMPLES_DIR)}
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def post_json(self, path, body=None):
        return self.client.post(path, json=body or {})

    def test_health_samples_and_seeded_show(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])

        r = self.client.get("/api/samples")
        keys = {s["key"] for s in r.get_json()["samples"]}
        self.assertIn("demo_solvable", keys)
        self.assertIn("demo_conflict", keys)

        r = self.client.get("/api/samples/demo_conflict")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["model"]["first_scene_id"], "s0")
        self.assertEqual(
            [s["id"] for s in r.get_json()["model"]["scenes"]][:2],
            ["s0", "s1"],
        )

        r = self.client.get("/api/show")
        data = r.get_json()
        self.assertEqual(data["model"]["name"], sample("demo_solvable")["name"])
        self.assertTrue(data["analysis"]["feasible"])
        self.assertEqual(data["analysis"]["root_hint"]["action"]["actor_id"], "a3")

    def test_save_conflict_then_invalid_rejected(self):
        r = self.post_json("/api/show", {"model": sample("demo_conflict")})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertFalse(data["analysis"]["feasible"])
        conflicts = data["analysis"]["conflicts"]
        conflict_scenes = {c["scene_id"] for c in conflicts}
        self.assertIn("s2", conflict_scenes)
        self.assertIn("s3", conflict_scenes)
        # 合流后的清单必须列全每条冲突的错误入场服装（报幕前缀回归）
        by_key = {(c["scene_id"], c["required"]): c for c in conflicts}
        self.assertEqual(
            sorted(by_key[("s2", "礼服红")]["current_options"]),
            ["日常装", "铠甲"],
        )
        self.assertEqual(
            sorted(by_key[("s3", "铠甲")]["current_options"]),
            ["日常装", "礼服红"],
        )
        version = data["wrapper"]["version"]

        bad = sample("demo_solvable")
        bad["edges"] = [{"from": "s1", "to": "s2"}, {"from": "s2", "to": "s1"}]
        r = self.post_json("/api/show", {"model": bad})
        self.assertEqual(r.status_code, 422)
        self.assertTrue(r.get_json()["errors"])

        r = self.client.get("/api/show")
        self.assertEqual(r.get_json()["version"], version)  # 未被坏数据覆盖

    def test_analyze_unsaved_model(self):
        r = self.post_json("/api/analyze", {"model": sample("demo_conflict")})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["analysis"]["feasible"])

    def test_analyze_route_uses_checked_draft_and_returns_shortest_route(self):
        """录入页路线接口：草稿起点=首场+开场；每个错误服装变体一条最短路线。"""
        model = sample("demo_conflict")
        r = self.post_json(
            "/api/analyze/route",
            {
                "model": model,
                "target": {
                    "scene_id": "s2", "actor_id": "a2",
                    "required": "礼服红", "current": "铠甲",
                },
            },
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        route = r.get_json()["route"]
        self.assertIsNotNone(route)
        self.assertEqual(
            [s["scene_id"] for s in route["steps"]], ["s0", "s1", "s2"]
        )
        self.assertEqual(route["scene_count"], 3)
        self.assertEqual(route["change_count"], 1)
        change_step = route["steps"][1]
        self.assertEqual(change_step["action_kind"], "change")
        self.assertEqual(change_step["action"]["actor_id"], "a2")
        self.assertEqual(change_step["action"]["from"], "日常装")
        self.assertEqual(change_step["action"]["to"], "铠甲")
        self.assertEqual(route["steps"][0]["action_kind"], "noop")
        self.assertEqual(route["steps"][-1]["conflict"]["current"], "铠甲")

        # 另一个变体（日常装）应给出全程不换装的同长路线
        r2 = self.post_json(
            "/api/analyze/route",
            {
                "model": model,
                "target": {
                    "scene_id": "s3", "actor_id": "a2",
                    "required": "铠甲", "current": "日常装",
                },
            },
        )
        route2 = r2.get_json()["route"]
        self.assertEqual(
            [s["scene_id"] for s in route2["steps"]], ["s0", "s1", "s3"]
        )
        self.assertEqual(route2["change_count"], 0)
        self.assertTrue(all(s["action_kind"] == "noop" for s in route2["steps"][:-1]))

    def test_analyze_route_validation(self):
        r = self.post_json("/api/analyze/route", {"model": sample("demo_conflict")})
        self.assertEqual(r.status_code, 400)
        r = self.post_json(
            "/api/analyze/route",
            {"model": sample("demo_conflict"), "target": {"scene_id": "s2"}},
        )
        self.assertEqual(r.status_code, 400)
        bad = sample("demo_conflict")
        bad["first_scene_id"] = "missing"
        r = self.post_json(
            "/api/analyze/route",
            {"model": bad, "target": {"scene_id": "s2", "actor_id": "a2"}},
        )
        self.assertEqual(r.status_code, 422)

    def test_rehearsal_node_route_uses_session_snapshot(self):
        """试排页路线接口：以会话快照剧目与节点入场服装为起点。"""
        self.post_json("/api/show", {"model": sample("demo_conflict")})
        r = self.post_json("/api/rehearsal/start", {"reset": True})
        sess = r.get_json()["session"]
        sid = sess["id"]
        root = sess["nodes"]["n1"]
        self.assertEqual(root["scene_id"], "s0")
        self.assertEqual(root["hint"]["status"], "conflict")

        r = self.client.post(
            f"/api/rehearsal/{sid}/nodes/n1/route",
            json={
                "target": {
                    "scene_id": "s3", "actor_id": "a2",
                    "required": "铠甲", "current": "礼服红",
                }
            },
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = r.get_json()
        self.assertEqual(body["origin_node_id"], "n1")
        route = body["route"]
        self.assertEqual(
            [s["scene_id"] for s in route["steps"]], ["s0", "s1", "s3"]
        )
        self.assertEqual(route["change_count"], 1)
        self.assertEqual(route["steps"][1]["action"]["to"], "礼服红")

        # 不存在的会话/节点 -> 404
        r = self.client.post(
            "/api/rehearsal/rs_nope/nodes/n1/route",
            json={"target": {"scene_id": "s3", "actor_id": "a2"}},
        )
        self.assertEqual(r.status_code, 404)

    def test_full_rehearsal_branch_retention_and_back_choose(self):
        # 确保从可解样板开始
        r = self.post_json("/api/show", {"model": sample("demo_solvable")})
        self.assertEqual(r.status_code, 200)

        r = self.post_json("/api/rehearsal/start", {"reset": True})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        sess = r.get_json()["session"]
        sid = sess["id"]
        root = sess["nodes"]["n1"]
        self.assertEqual(root["hint"]["status"], "change")
        self.assertEqual(root["hint"]["action"]["to"], "红舞裙")

        # 未执行提示直接选场 -> 409
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/choose",
                           {"next_scene_id": "s2"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["code"], "hint_not_applied")

        # 执行首场提示（苏晚 -> 红舞裙）
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/apply")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        root_after = r.get_json()["node"]
        self.assertTrue(root_after["applied"])
        self.assertEqual(root_after["costumes_after"]["a3"], "红舞裙")

        # 走分支 A：s1 -> s2 -> s4 -> s6
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/choose",
                           {"next_scene_id": "s2"})
        self.assertEqual(r.status_code, 200)
        n2 = r.get_json()["current_node_id"]
        self.assertEqual(n2, "n2")
        sess = r.get_json()["session"]
        self.assertEqual(sess["nodes"][n2]["hint"]["action"]["actor_id"], "a4")

        self.post_json(f"/api/rehearsal/{sid}/nodes/{n2}/apply")
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/{n2}/choose",
                           {"next_scene_id": "s4"})
        n3 = r.get_json()["current_node_id"]
        self.assertEqual(n3, "n3")
        self.assertEqual(r.get_json()["session"]["nodes"][n3]["hint"]["action"]["to"], "西装")

        self.post_json(f"/api/rehearsal/{sid}/nodes/{n3}/apply")
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/{n3}/choose",
                           {"next_scene_id": "s6"})
        n4 = r.get_json()["current_node_id"]
        self.assertEqual(n4, "n4")
        self.assertEqual(r.get_json()["session"]["nodes"][n4]["hint"]["status"], "terminal")

        # 终场节点未确认时选场（无出边/未应用）-> 409
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/{n4}/choose",
                           {"next_scene_id": "s1"})
        self.assertEqual(r.status_code, 409)

        # 退回首场场末，另选分支 B：首场换装结果必须保留
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/choose",
                           {"next_scene_id": "s3"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        n5 = r.get_json()["current_node_id"]
        self.assertEqual(n5, "n5")
        sess = r.get_json()["session"]
        root = sess["nodes"]["n1"]
        # 关键断言：首场换装结果仍是苏晚 -> 红舞裙
        self.assertEqual(root["applied_action"]["to"], "红舞裙")
        self.assertEqual(root["costumes_after"]["a3"], "红舞裙")
        # 分支 B 的入场服装继承了首场保留的结果
        self.assertEqual(sess["nodes"][n5]["entry_costumes"]["a3"], "红舞裙")
        # s3 的提示应为 陈默 风衣 -> 西装
        self.assertEqual(sess["nodes"][n5]["hint"]["action"]["actor_id"], "a2")
        self.assertEqual(sess["nodes"][n5]["hint"]["action"]["to"], "西装")

        self.post_json(f"/api/rehearsal/{sid}/nodes/{n5}/apply")
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/{n5}/choose",
                           {"next_scene_id": "s5"})
        n6 = r.get_json()["current_node_id"]
        self.assertEqual(r.get_json()["session"]["nodes"][n6]["hint"]["action"]["actor_id"], "a4")
        self.post_json(f"/api/rehearsal/{sid}/nodes/{n6}/apply")
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/{n6}/choose",
                           {"next_scene_id": "s6"})
        n7 = r.get_json()["current_node_id"]
        self.assertEqual(r.get_json()["session"]["nodes"][n7]["hint"]["status"], "terminal")

        # 再次在首场选 s2 应复用已存在的 n2（保留分支 A 的结果）
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/choose",
                           {"next_scene_id": "s2"})
        self.assertEqual(r.get_json()["current_node_id"], "n2")

        # 路径接口
        r = self.client.get(f"/api/rehearsal/{sid}/nodes/{n7}/path")
        self.assertEqual(r.get_json()["path"], ["n1", "n5", "n6", "n7"])

        # 撤销首场换装 -> 子树清空，首场回到未应用
        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/undo")
        self.assertEqual(r.status_code, 200)
        sess = r.get_json()["session"]
        self.assertFalse(sess["nodes"]["n1"]["applied"])
        self.assertEqual(sess["nodes"]["n1"]["children"], [])
        self.assertEqual(set(sess["nodes"].keys()), {"n1"})

    def test_conflict_show_rehearsal_blocks_apply_and_choose(self):
        self.post_json("/api/show", {"model": sample("demo_conflict")})
        r = self.post_json("/api/rehearsal/start", {"reset": True})
        sid = r.get_json()["session"]["id"]
        root = r.get_json()["session"]["nodes"]["n1"]
        self.assertEqual(root["hint"]["status"], "conflict")
        self.assertTrue(root["hint"]["conflicts"])

        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/apply")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["code"], "hint_conflict")

        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/choose",
                           {"next_scene_id": "s2"})
        self.assertEqual(r.status_code, 409)

    def test_opening_change_marks_session_stale_and_reset_uses_new(self):
        self.post_json("/api/show", {"model": sample("demo_solvable")})
        r = self.post_json("/api/rehearsal/start", {"reset": True})
        old_sid = r.get_json()["session"]["id"]

        changed = sample("demo_solvable")
        changed["opening"]["a3"] = "校服"  # 改动开场服装
        r = self.post_json("/api/show", {"model": changed})
        new_version = r.get_json()["wrapper"]["version"]

        r = self.client.get("/api/rehearsal")
        data = r.get_json()
        self.assertFalse(data["active"])
        self.assertEqual(data["reason"], "show_changed")

        # 旧会话 id 仍可读取（快照保留）
        r = self.client.get(f"/api/rehearsal/{old_sid}")
        self.assertEqual(r.status_code, 200)

        # 重新试排 -> 新快照、新版本、根提示按新开场重算
        r = self.post_json("/api/rehearsal/start", {"reset": True})
        sess = r.get_json()["session"]
        self.assertEqual(sess["show_version"], new_version)
        self.assertEqual(sess["nodes"]["n1"]["entry_costumes"]["a3"], "校服")

    def test_noop_hint_flow(self):
        """当前服装已覆盖接场时，根提示为 noop；确认不换装后仍可选场到终场。"""
        m = {
            "name": "无需换装剧",
            "first_scene_id": "s1",
            "actors": [{"id": "a1", "name": "甲"}],
            "opening": {"a1": "青衣"},
            "scenes": [
                {"id": "s1", "name": "首场",
                 "requirements": [{"actor": "a1", "costume": "青衣"}]},
                {"id": "s2", "name": "终场",
                 "requirements": [{"actor": "a1", "costume": "青衣"}]},
            ],
            "edges": [{"from": "s1", "to": "s2"}],
        }
        r = self.post_json("/api/show", {"model": m})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["analysis"]["root_hint"]["status"], "noop")

        r = self.post_json("/api/rehearsal/start", {"reset": True})
        sid = r.get_json()["session"]["id"]
        root = r.get_json()["session"]["nodes"]["n1"]
        self.assertEqual(root["hint"]["status"], "noop")

        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/apply")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        node = r.get_json()["node"]
        self.assertTrue(node["applied"])
        self.assertEqual(node["applied_action"]["kind"], "noop")
        self.assertEqual(node["costumes_after"]["a1"], "青衣")

        r = self.post_json(f"/api/rehearsal/{sid}/nodes/n1/choose",
                           {"next_scene_id": "s2"})
        self.assertEqual(r.status_code, 200)
        child = r.get_json()["current_node_id"]
        self.assertEqual(child, "n2")
        sess = r.get_json()["session"]
        self.assertEqual(sess["nodes"][child]["hint"]["status"], "terminal")

    def test_page_routes_render(self):
        for path in ("/", "/setup", "/rehearse", "/help"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("html", r.get_data(as_text=True).lower()[:200])

    def test_static_assets_served(self):
        for path in ("/static/css/theater.css", "/static/js/setup.js",
                      "/static/js/rehearse.js", "/static/js/common.js"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
