# 互动剧场换装台（Flask + Docker Compose）

一个面向互动剧场的**换装提示规划与试排控制台**。舞监录入剧目（首场、最多 4 名演员的开场服装、
各场登台所需服装、不成环的接场关系），系统为每个场次计算一条**稳健换装提示**：

> 每场至多给一名「本场未登台」的演员换装；同一条提示必须让观众在场末选择的**每一种接场**
> 都能继续演到终场。试排页先按当前服装显示提示，再让舞监选下一场；退回场末另选时，
> 该场的换装结果保留。若不存在可行提示，页面撤下提示并列出冲突的场次与服装要求；
> 修改开场服装后可一键重新试排。

## 功能一览

| 需求 | 实现 |
| --- | --- |
| 舞监录入首场 / 1–4 名演员 / 开场服装 | `/setup` 动态编辑器，演员上限 4，姓名与服装必填校验 |
| 各场登台所需服装 | 每场按演员勾选「登台」并填写服装；同名服装精确匹配 |
| 不成环接场关系 | 有向边编辑器；Kahn 拓扑环检测，自环/重复边/悬空端点全部拒绝 |
| 每场至多一名未登台演员换装 | 规划候选动作仅含「不换装」与「一名本场不在 cast 中的演员」的一次换装 |
| 观众场末才选下一场 | 提示区在上、接场选择在下；未执行/确认提示前选场按钮禁用，API 同样拦截（409） |
| 同条提示覆盖每种接场 | 记忆化全称递归 `W(s,C)=∃h ∀t W(t,apply(h,C))`，页面展示每条接场的保障与后续提示 |
| 先提示、后选场 | 试排页按「当前入场服装」渲染提示卡，执行后才开放场末选择 |
| 退回场末另选保留换装结果 | 会话为场次节点树；节点保存 `entry_costumes / hint / applied_action / costumes_after`；同父节点下同一场次复用子节点；面包屑与显式「退回上场场末」按钮 |
| 改开场服装后重新试排 | 剧目带版本号；会话快照版本不一致时试排页显示横幅；「重新试排」按最新剧目重建 |
| 无解撤提示 + 冲突清单 | 根/节点无解时提示状态为 `conflict`，输出冲突场次、演员、需要/当前服装、到达路径与「一条提示顾不全」的分支两难 |
| Docker Compose 启动 + 网页演示 | `Dockerfile` + `docker-compose.yml`（Gunicorn + 命名卷持久化），内置 3 个示例 |
| 自测 | 23 个 unittest（含 300 组随机 DAG 属性测试）+ 51 项真实服务 HTTP 冒烟 + 浏览器脚本 |

## 快速开始（Docker Compose，推荐）

```bash
docker compose up --build
# 浏览器打开 http://localhost:8000
```

首次启动自动播种内置样板《样板剧〈站台与谢幕〉（双线合流·可解）》。
剧目与试排会话保存在命名卷 `theater-data`（容器内 `/app/data`），`docker compose down`
后数据仍在；如需完全重置：`docker compose down -v`。

演示动线（约 3 分钟）：

1. 首页点「进入试排台」（或直接打开 `/rehearse`）。默认会话可能已在首场；
   也可点「↻ 按当前剧目重新试排」。
2. 首场提示为 **苏晚：白纱裙 → 红舞裙**（苏晚本场未登台）。点「💡 执行换装并保留结果」。
3. 场末出现两个接场：《第二场A·舞会》《第二场B·咖啡馆》。先选舞会分支，
   按提示依次完成：第二场 老周 工装→礼服；第三场A 回廊 陈默 风衣→西装；到终场谢幕。
4. 用面包屑或「← 退回《第一场·站台》场末另选」回到首场：**苏晚的红舞裙结果仍在**。
   改选咖啡馆分支：第二场B 提示 陈默 风衣→西装；第三场B 公寓夜谈 提示 老周 工装→礼服；
   两条分支在《终场·谢幕》合流且服装全部满足。
5. 访问 `/setup?sample=demo_conflict` 或在录入页点「三岔冲突（无解）」→「检查方案」，
   可看到《舞会》要小夏穿「礼服红」、《战场》要「铠甲」的冲突清单与分支两难；
   点「保存并开始试排」可在试排台看到提示被撤下、冲突逐条列出、选场被禁用。
6. 在录入页修改任一开场服装并保存，回到试排台会出现版本变化横幅，点「重新试排」即按新开场重算。

内置示例：

- `demo_solvable` —— 4 演员 / 6 场 / 2 分支合流，**可解**（默认播种）；
- `demo_conflict` —— 2 演员 / 5 场 / 两条互斥分支，**无解**；
- `demo_tiny` —— 2 演员 / 3 场线性，快速体验。

## 本地直接运行（无 Docker）

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
gunicorn -w 1 -k gthread --threads 8 -b 0.0.0.0:8000 wsgi:app
# 开发模式也可： flask --app wsgi:app run -h 0.0.0.0 -p 8000
```

数据目录由 `THEATER_DATA_DIR` 指定，默认 `./data`（已在 `.gitignore`）。

## 自测与本次实测记录

```bash
# 单元 + Flask 测试客户端（23 个用例）
python3 -m unittest discover -s tests -v

# 对已启动的服务做 51 项端到端 HTTP 冒烟（仅标准库）
python3 scripts/live_smoke.py http://127.0.0.1:8000

# 无头浏览器走查并截图（需 playwright + chromium）
PLAYWRIGHT_BROWSERS_PATH=/tmp/pw-browsers python3 scripts/browser_check.py
```

本次交付前在构建沙箱中的实测结果（沙箱内无 Docker 守护进程，详见“已知限制”）：

- **单元/API 测试：23/23 通过**。覆盖三个样板的校验与求解、可解样板上逐条路径
  按提示走完全程、冲突样板的冲突条目与分支两难、环/超员/重复边/自环/缺开场服装校验、
  300 组随机小规模 DAG 的可行性-策略一致性属性测试，以及 Flask API 全流程
  （保存→开始→执行→选场→退回另选保留结果→分支复用→撤销→版本失效→重置→静态资源/页面）。
- **真实 WSGI 服务冒烟：51/51 通过**。用 Gunicorn（`wsgi:app`，与容器同一入口、
  同一依赖声明）在 `127.0.0.1:8000` 启动后运行 `scripts/live_smoke.py`，
  两条分支的完整提示链、退回首场后 `a3=红舞裙` 结果保留、冲突样板拦截执行与选场均验证。
- **无头 Chromium 真实点击走查：通过，浏览器控制台 0 错误、页面 0 异常**。
  `scripts/browser_check.py` 实际操作了首页状态条、录入编辑器（4 演员/6 场/6 边）、
  检查方案、试排台执行提示、分支 A 到终场、面包屑退回首场（截图确认苏晚仍穿红舞裙）、
  分支 B 提示、探索树、冲突样板的分析页与试排冲突页。
- **版本变化专项浏览器验证：通过**。API 修改苏晚开场服装后打开 `/rehearse`，
  出现“剧目已更新”横幅，点击“按最新剧目开始新试排”后根提示立即基于新开场服装
  （`白纱裙（新版）→ 红舞裙`）且仍覆盖两条接场。
- 浏览器走查曾发现一个真实 CSS 缺陷：`.loading-mask/.version-banner` 的 `display:flex`
  覆盖了 `[hidden]` 的默认 `display:none`，导致加载遮罩永久拦截点击；已加
  `[hidden]{display:none!important}` 修复并回归通过。

## 目录结构

```
.
├── app/
│   ├── __init__.py        # Flask 工厂、页面与 JSON API、错误处理
│   ├── planner.py         # 领域模型、DAG 校验、记忆化全称规划、冲突诊断
│   ├── store.py           # show.json / rehearsal.json 原子持久化
│   ├── rehearsal.py       # 试排节点树：开始/执行/选场/撤销/路径
│   ├── templates/          # base/index/setup/rehearse/help
│   └── static/            # theater.css + common/index/setup/rehearse.js
├── samples/               # 3 个内置剧目 JSON（启动播种 + 网页载入）
├── tests/                 # test_planner.py / test_api.py
├── scripts/live_smoke.py # 运行中服务的端到端冒烟
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── wsgi.py                # gunicorn 入口 wsgi:app
```

## HTTP API 摘要

- `GET /api/health` · `GET /api/samples` · `GET /api/samples/<key>`
- `GET /api/show`（含规划分析）· `POST /api/show`（保存，结构错误 422）· `POST /api/analyze`（不保存试算）
- `GET /api/rehearsal`（版本匹配才 active）· `POST /api/rehearsal/start {reset}`
- `GET /api/rehearsal/<sid>`
- `POST /api/rehearsal/<sid>/nodes/<nid>/apply`
- `POST /api/rehearsal/<sid>/nodes/<nid>/choose {next_scene_id}`
- `POST /api/rehearsal/<sid>/nodes/<nid>/undo`
- `GET /api/rehearsal/<sid>/nodes/<nid>/path`

## 算法要点（详见 `/help`）

状态 `C` 为演员→服装映射；`W(s,C)` 表示从场次 `s`、服装 `C` 可演完：

```
W(s,C) = 入场检查通过
  且 (s 为终场 或 ∃ 一个本场动作 h（不换装 / 一名未登台演员换一套下游需要的服装）
      使得 ∀ 接场边 s→t：W(t, apply(h,C)))
```

按 `(场次, 服装元组)` 记忆化；DAG 保证递归终止。无解时沿失败分支递归收集
具体冲突，并枚举候选提示生成「分支两难」解释。候选目标裁剪为该演员在下游场次
真正被要求的服装（换成无人要求的服装等价于不换装）；候选排序为不换装优先、
演员序、服装名字典序，保证提示稳定可复现。

## 已知限制

- 换装耗时、服装库存/数量、换装置信度等剧场现实约束未建模；一次换装即瞬间完成到目标服装。
- 单进程（Gunicorn 单 worker + 线程）+ 本地 JSON 文件存储，面向单机演示与小团队排练，
  不适合多用户高并发；Compose 卷保证数据持久化。
- 本开发沙箱内没有 Docker 守护进程/CLI，因此 `docker compose up` 未在沙箱内实际执行；
  应用已用同版本依赖的 Gunicorn 直接启动并通过全部 HTTP/浏览器自测（见交付说明）。
