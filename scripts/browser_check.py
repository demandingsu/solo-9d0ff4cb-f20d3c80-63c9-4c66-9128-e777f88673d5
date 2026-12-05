#!/usr/bin/env python3
"""无头浏览器走查：真实加载四个页面并操作核心试排流程，截图 + 收集 JS 错误。

依赖：pip install playwright && playwright install chromium
运行：PLAYWRIGHT_BROWSERS_PATH=/tmp/pw-browsers python3 scripts/browser_check.py [BASE_URL]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SHOTS = Path("/tmp/theater-shots")
SHOTS.mkdir(parents=True, exist_ok=True)
CHROME_PATH = os.environ.get("CHROME_PATH")

console_errors: list[str] = []
page_errors: list[str] = []


def main() -> int:
    with sync_playwright() as p:
        launch_kwargs = {
            "headless": True,
            "args": ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        }
        if CHROME_PATH:
            launch_kwargs["executable_path"] = CHROME_PATH
        browser = p.chromium.launch(**launch_kwargs)
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        # 1. 首页状态条
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_selector(".status-card .show-name", timeout=15000)
        page.screenshot(path=str(SHOTS / "01-home.png"), full_page=True)
        home_name = page.locator(".status-card .show-name").inner_text()
        print("home:", home_name)

        # 2. 录入页编辑器（默认载入已保存剧目）+ 检查
        page.goto(BASE + "/setup", wait_until="networkidle")
        page.wait_for_selector("#actorList .actor-row", timeout=15000)
        n_actors = page.locator("#actorList .actor-row").count()
        n_scenes = page.locator("#sceneList .scene-card").count()
        n_edges = page.locator(".edge-row").count()
        print(f"setup editor: actors={n_actors} scenes={n_scenes} edges={n_edges}")
        assert n_actors == 4 and n_scenes == 6 and n_edges == 6
        page.click("#checkBtn")
        page.wait_for_selector(".root-cue", timeout=15000)
        page.screenshot(path=str(SHOTS / "02-setup-check.png"), full_page=True)
        root_cue = page.locator(".root-cue").inner_text()
        assert "红舞裙" in root_cue

        # 3. 试排台：强制新会话，首场提示
        page.goto(BASE + "/rehearse?new=1", wait_until="networkidle")
        page.wait_for_selector("#cueBody .cue-hero", timeout=20000)
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "03-rehearse-root-cue.png"), full_page=True)
        cue_text = page.locator("#cueBody").inner_text()
        assert "苏晚" in cue_text and "红舞裙" in cue_text
        # 选场按钮在执行前禁用
        assert page.locator("[data-choose='s2']").is_disabled()

        # 执行首场提示
        page.click("[data-action='apply-change']")
        page.wait_for_selector(".cue-applied", timeout=15000)
        page.wait_for_selector("[data-choose='s2']:not([disabled])", timeout=15000)
        page.screenshot(path=str(SHOTS / "04-root-applied-choices.png"), full_page=True)

        # 分支 A：s2 -> s4 -> s6
        page.click("[data-choose='s2']")
        page.wait_for_function(
            "() => (document.querySelector('.crumb-chip.current')?.textContent || '').includes('舞会')",
            timeout=15000)
        cur = page.locator(".crumb-chip.current").inner_text()
        assert "舞会" in cur, cur
        page.wait_for_selector("#cueBody [data-action='apply-change']", timeout=15000)
        page.screenshot(path=str(SHOTS / "05-branchA-s2-cue.png"), full_page=True)
        page.click("#cueBody [data-action='apply-change']")
        page.wait_for_selector("[data-choose='s4']:not([disabled])", timeout=15000)
        page.click("[data-choose='s4']")
        page.wait_for_selector("#cueBody [data-action='apply-change']", timeout=15000)
        page.click("#cueBody [data-action='apply-change']")
        page.wait_for_selector("[data-choose='s6']:not([disabled])", timeout=15000)
        page.click("[data-choose='s6']")
        page.wait_for_selector("[data-action='apply-terminal']", timeout=15000)
        page.click("[data-action='apply-terminal']")
        page.wait_for_selector(".ending-terminal", timeout=15000)
        page.screenshot(path=str(SHOTS / "06-branchA-terminal.png"), full_page=True)
        print("branch A reached terminal")

        # 4. 面包屑回到首场（验证保留），再选分支 B
        page.click(".breadcrumb [data-goto='n1']")
        page.wait_for_function(
            "() => (document.querySelector('#cueBody .cue-applied')?.textContent || '').includes('红舞裙')",
            timeout=15000)
        retained = page.locator(".cue-applied").first.inner_text()
        assert "红舞裙" in retained, retained
        page.screenshot(path=str(SHOTS / "07-back-root-retained.png"), full_page=True)
        page.click("[data-choose='s3']")
        page.wait_for_function(
            "() => (document.querySelector('.crumb-chip.current')?.textContent || '').includes('咖啡馆')",
            timeout=15000)
        cur = page.locator(".crumb-chip.current").inner_text()
        assert "咖啡馆" in cur, cur
        cue_b = page.locator("#cueBody").inner_text()
        assert "陈默" in cue_b and "西装" in cue_b, cue_b[:200]
        page.screenshot(path=str(SHOTS / "08-branchB-s3-cue.png"), full_page=True)
        # 展开探索树
        page.locator(".tree-panel summary").click()
        page.wait_for_selector(".tree-node", timeout=5000)
        tree_count = page.locator(".tree-node").count()
        print("tree nodes:", tree_count)
        assert tree_count == 5, tree_count  # n1 根 + 分支A n2/n3/n4 + 分支B n5

        # 5. 冲突样板（报幕前缀版）：录入页自动检查 -> 点开错误服装变体的最短路线
        page.goto(BASE + "/setup?sample=demo_conflict", wait_until="networkidle")
        page.wait_for_selector(".conflict-item", timeout=20000)
        page.wait_for_selector(".chip-variant", timeout=10000)
        page.screenshot(path=str(SHOTS / "09-conflict-analysis.png"), full_page=True)
        conflict_text = page.locator("#analysisBody").inner_text()
        assert "礼服红" in conflict_text and "铠甲" in conflict_text
        # 2 条冲突 × 每条 2 种错误入场服装 = 4 个可点击变体芯片
        variant_count = page.locator(".chip-variant").count()
        assert variant_count == 4, f"variant chips={variant_count}"

        # 录入页：点开《舞会》/ 需要礼服红 / 错误入场“铠甲”的变体
        page.click(".chip-variant[data-scene-id='s2'][data-current='铠甲']")
        page.wait_for_selector("#routeModal:not([hidden]) .route-timeline", timeout=15000)
        page.wait_for_function(
            "() => document.querySelectorAll('#routeModal .rt-step').length === 3",
            timeout=10000)
        modal_text = page.locator("#routeModal").inner_text()
        assert "报幕·全员登台" in modal_text and "序幕·客厅" in modal_text, modal_text[:300]
        assert "铠甲" in modal_text and "换装" in modal_text
        assert "场次最少" in modal_text
        setup_route_shots = SHOTS / "12-setup-route-s2-armor.png"
        page.screenshot(path=str(setup_route_shots), full_page=True)
        page.keyboard.press("Escape")
        page.wait_for_selector("#routeModal", state="hidden", timeout=5000)

        # 保存并开始试排 -> 试排页冲突界面（提示撤下、选场锁定）
        page.click("#saveRehearseBtn")
        page.wait_for_url("**/rehearse?new=1", timeout=15000)
        page.wait_for_selector("#cueBody .cue-status.conflict", timeout=20000)
        page.wait_for_selector("#cueBody .conflict-item", timeout=10000)
        page.wait_for_selector("#cueBody .chip-variant", timeout=10000)
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "10-conflict-rehearse.png"), full_page=True)
        locked = page.locator("#nextChoices .ending-locked").count()
        assert locked == 1
        apply_buttons = page.locator("#cueBody [data-action='apply-change']").count()
        assert apply_buttons == 0

        # 试排页：点开《战场》/ 错误入场“礼服红”变体 -> 会话快照起点路线
        page.click("#cueBody .chip-variant[data-scene-id='s3'][data-current='礼服红']")
        page.wait_for_selector("#routeModal:not([hidden]) .route-timeline", timeout=15000)
        page.wait_for_function(
            "() => document.querySelectorAll('#routeModal .rt-step').length === 3",
            timeout=10000)
        rtext = page.locator("#routeModal").inner_text()
        assert "礼服红" in rtext and "换装" in rtext and "战场" in rtext
        sub_text = page.locator("#routeModalSub").inner_text()
        assert "会话节点《报幕·全员登台》入场状态" in sub_text, sub_text
        page.screenshot(path=str(SHOTS / "13-rehearse-route-s3-red.png"), full_page=True)
        page.click("#routeModal .rm-close")
        page.wait_for_selector("#routeModal", state="hidden", timeout=5000)
        print("conflict merged list + shortest route modals (setup & rehearse) OK")

        # 6. 帮助页渲染
        page.goto(BASE + "/help", wait_until="networkidle")
        page.wait_for_selector(".formula", timeout=10000)
        page.screenshot(path=str(SHOTS / "11-help.png"), full_page=True)

        browser.close()

    print("\nconsole errors:", len(console_errors))
    for e in console_errors[:20]:
        print("  CONSOLE:", e)
    print("page errors:", len(page_errors))
    for e in page_errors[:20]:
        print("  PAGEERROR:", e)
    print("screenshots in", SHOTS)
    if console_errors or page_errors:
        print("BROWSER CHECK FAILED: JS errors observed")
        return 1
    print("BROWSER CHECK OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
