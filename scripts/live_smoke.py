#!/usr/bin/env python3
"""对正在运行的换装台服务做端到端冒烟（仅用标准库）。

用法：
    python3 scripts/live_smoke.py [BASE_URL]

默认 http://127.0.0.1:8000 。依次验证：健康检查、示例、保存、
试排全流程（执行提示 -> 选场 -> 退回另选保留结果 -> 两分支走到终场）、
冲突样板的无解撤提示与操作拦截，最后恢复可解样板并重置到首场。
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SAMPLES = Path(__file__).resolve().parents[1] / "samples"

failures: list[str] = []
checks = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(name + (f": {detail}" if detail else ""))


def call(method: str, path: str, body=None, expect_status: int | None = None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        status = exc.code
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = {"_raw": raw}
    if expect_status is not None:
        check(f"{method} {path} -> {expect_status}", status == expect_status,
              f"got {status}: {raw[:200]}")
    return status, payload


def sample(key: str) -> dict:
    return json.loads((SAMPLES / f"{key}.json").read_text(encoding="utf-8"))


def main() -> int:
    print(f"== 互动剧场换装台 live smoke @ {BASE} ==")

    _, health = call("GET", "/api/health")
    check("health ok", health.get("ok") is True)

    _, samples = call("GET", "/api/samples")
    keys = {s["key"] for s in samples.get("samples", [])}
    check("三个内置示例可用", {"demo_solvable", "demo_conflict", "demo_tiny"} <= keys, str(keys))

    _, saved = call("POST", "/api/show", {"model": sample("demo_solvable")}, 200)
    check("保存可解剧目且分析可行", saved.get("ok") and saved["analysis"]["feasible"] is True,
          json.dumps(saved.get("analysis", {}), ensure_ascii=False)[:300])
    check("根提示为苏晚 白纱裙→红舞裙",
          saved["analysis"]["root_hint"]["action"]["to"] == "红舞裙")

    _, started = call("POST", "/api/rehearsal/start", {"reset": True}, 200)
    sess = started["session"]
    sid = sess["id"]
    check("会话从 n1 首场开始", sess["root_node_id"] == "n1" and "n1" in sess["nodes"])

    st, blocked = call("POST", f"/api/rehearsal/{sid}/nodes/n1/choose",
                       {"next_scene_id": "s2"}, 409)
    check("未执行提示时选场被拦截", blocked.get("code") == "hint_not_applied", str(blocked)[:200])

    _, applied = call("POST", f"/api/rehearsal/{sid}/nodes/n1/apply", {}, 200)
    root = applied["node"]
    check("首场换装结果记录 a3=红舞裙",
          root["applied"] and root["costumes_after"]["a3"] == "红舞裙")

    def choose(node_id: str, next_scene: str):
        _, resp = call("POST", f"/api/rehearsal/{sid}/nodes/{node_id}/choose",
                       {"next_scene_id": next_scene}, 200)
        return resp["current_node_id"], resp["session"]

    def apply(node_id: str):
        _, resp = call("POST", f"/api/rehearsal/{sid}/nodes/{node_id}/apply", {}, 200)
        return resp["node"]

    def expect_hint(node: dict, actor: str, to: str, label: str):
        h = node.get("hint", {}).get("action") or {}
        check(label, h.get("actor_id") == actor and h.get("to") == to,
              json.dumps(node.get("hint"), ensure_ascii=False)[:240])

    # 分支 A：n1(s1) -> n2(s2 老周→礼服) -> n3(s4 陈默→西装) -> n4(s6 终场)
    n2, sess = choose("n1", "s2")
    check("选 s2 生成 n2", n2 == "n2", n2)
    expect_hint(sess["nodes"][n2], "a4", "礼服", "n2(s2) 提示老周 工装→礼服")
    apply(n2)

    n3, sess = choose(n2, "s4")
    check("选 s4 生成 n3", n3 == "n3", n3)
    expect_hint(sess["nodes"][n3], "a2", "西装", "n3(s4) 提示陈默 风衣→西装")
    apply(n3)

    n4, sess = choose(n3, "s6")
    check("选 s6 生成 n4", n4 == "n4", n4)
    check("n4 为终场提示", sess["nodes"][n4]["hint"]["status"] == "terminal")
    apply(n4)
    check("分支 A 全程无冲突节点",
          all(n["hint"]["status"] != "conflict" for n in sess["nodes"].values()))

    # 退回首场场末，另选分支 B：首场换装结果必须保留
    n5, sess = choose("n1", "s3")
    check("退回 n1 另选 s3 生成 n5", n5 == "n5", n5)
    check("首场换装结果保留（a3 仍为红舞裙）",
          sess["nodes"]["n1"]["costumes_after"]["a3"] == "红舞裙"
          and sess["nodes"]["n1"]["applied_action"]["to"] == "红舞裙")
    check("分支 B 入场继承首场保留结果",
          sess["nodes"][n5]["entry_costumes"]["a3"] == "红舞裙")
    expect_hint(sess["nodes"][n5], "a2", "西装", "n5(s3) 提示陈默 风衣→西装")
    apply(n5)

    n6, sess = choose(n5, "s5")
    check("选 s5 生成 n6", n6 == "n6", n6)
    expect_hint(sess["nodes"][n6], "a4", "礼服", "n6(s5) 提示老周 工装→礼服")
    apply(n6)

    n7, sess = choose(n6, "s6")
    check("分支 B 到达终场 n7", n7 == "n7" and sess["nodes"][n7]["hint"]["status"] == "terminal", n7)
    apply(n7)
    check("两条分支共 8 个节点全部存在",
          set(sess["nodes"].keys()) == {"n1", "n2", "n3", "n4", "n5", "n6", "n7"},
          str(sorted(sess["nodes"])))

    # 再次在首场选 s2 应复用既有 n2（保留分支 A 的结果）
    n2_again, sess = choose("n1", "s2")
    check("重复选择已探索分支复用 n2", n2_again == "n2", n2_again)

    # 冲突样板：无解撤提示，禁止执行/选场
    _, conf = call("POST", "/api/show", {"model": sample("demo_conflict")}, 200)
    check("冲突样板分析为无解", conf["analysis"]["feasible"] is False)
    cscenes = {c["scene_id"] for c in conf["analysis"]["conflicts"]}
    check("冲突清单包含 s2/s3", {"s2", "s3"} <= cscenes, str(cscenes))

    _, cs = call("POST", "/api/rehearsal/start", {"reset": True}, 200)
    csid = cs["session"]["id"]
    check("冲突会话根提示 status=conflict",
          cs["session"]["nodes"]["n1"]["hint"]["status"] == "conflict")
    _, ap = call("POST", f"/api/rehearsal/{csid}/nodes/n1/apply", {}, 409)
    check("无解提示禁止执行换装", ap.get("code") == "hint_conflict", str(ap)[:200])
    _, ch2 = call("POST", f"/api/rehearsal/{csid}/nodes/n1/choose",
                  {"next_scene_id": "s2"}, 409)
    check("无解场次选场被拦截", ch2.get("code") == "hint_not_applied", str(ch2)[:200])

    # 恢复可解样板并重置，给网页演示留一个干净首场
    call("POST", "/api/show", {"model": sample("demo_solvable")}, 200)
    call("POST", "/api/rehearsal/start", {"reset": True}, 200)

    print(f"\n== {checks - len(failures)}/{checks} 项检查通过 ==")
    if failures:
        print("失败项：")
        for f in failures:
            print(" -", f)
        return 1
    print("LIVE SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
