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
| 无解撤提示 + 冲突清单 | 根/节点无解时提示状态为 `conflict`，输出冲突场次、演员、需要/当前服装、分支两难；**同一 `(场次,演员,所需服装)` 合流后列全所有失败路线上的错误入场服装**，每个服装变体可点开**经过场次最少的复现路线**（逐场标注换装/不换装） |
| 最短复现路线 | `Planner.shortest_reproduction` 以 BFS 沿「规划器候选动作 → 执行后仍无解的接场」追踪；录入页 `/api/analyze/route` 取本次检查草稿（首场+开场），试排页 `/api/rehearsal/<sid>/nodes/<nid>/route` 取会话快照节点（该节点入场服装）；路线弹窗为两页共用组件 |
| Docker Compose 启动 + 网页演示 | `Dockerfile` + `docker-compose.yml`（Gunicorn + 命名卷持久化），内置 3 个示例 |
| 自测 | 33 个 unittest（含 300 组随机 DAG 属性测试）+ 60 项真实服务 HTTP 冒烟 + 无头浏览器走查（含两页冲突清单与路线弹窗点击，控制台 0 错误） |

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
5. 访问 `/setup?sample=demo_conflict` 或在录入页点「报幕双线冲突（无解）」→ 自动「检查方案」。新样板以**全员登台的《报幕·全员登台》**开场（阿明、小夏都穿开场“日常装”报幕，本场无人可换装），再接原首场《序幕·客厅》，随后是《舞会》（小夏须穿“礼服红”）与《战场》（小夏须穿“铠甲”）两条互斥分支。
   - 右侧冲突清单中，《舞会》需要“礼服红”一条会列出**两种错误入场服装**：`当前：日常装`（全程不换装路线）与 `当前：铠甲`（在《序幕》按候选动作换成铠甲的路线）；《战场》需要“铠甲”同理列出 `日常装 / 礼服红`。旧版在报幕前缀多一层递归后，父层合流会覆盖子层已合并的 `current_options`，只显示首个“日常装”——本次已修复（见文末交付说明）。
   - 点击任一错误服装芯片（如《舞会》的 `当前：铠甲 🧭`），弹出**最短复现路线**：`报幕·全员登台（不换装）→ 序幕·客厅（小夏 日常装→铠甲）→ 分支甲·舞会（入场铠甲，冲突）`，共 3 场、1 次换装；时间轴逐场标注动作与入场服装。
   - 点「保存并开始试排」进入试排台：提示照常撤下、选场禁用；在根节点《报幕》的冲突清单里点《战场》的 `当前：礼服红` 芯片，路线接口以**会话快照**（n1 的入场服装=开场服装）为起点，同样给出 `报幕(不换装) → 序幕(小夏→礼服红) → 战场(冲突)`。
6. 在录入页修改任一开场服装并保存，回到试排台会出现版本变化横幅，点「重新试排」即按新开场重算。

内置示例：

- `demo_solvable` —— 4 演员 / 6 场 / 2 分支合流，**可解**（默认播种）；
- `demo_conflict` —— 2 演员 / 7 场（含全员登台报幕 s0）/ 报幕→序幕后两条互斥分支，**无解**，用于演示合流冲突清单与最短复现路线；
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
# 单元 + Flask 测试客户端（33 个用例）
python3 -m unittest discover -s tests -v

# 对已启动的服务做 60 项端到端 HTTP 冒烟（仅标准库）
python3 scripts/live_smoke.py http://127.0.0.1:8000

# 无头浏览器走查并截图（需 playwright + chromium）
PLAYWRIGHT_BROWSERS_PATH=/tmp/pw-browsers python3 scripts/browser_check.py http://127.0.0.1:8000
```

### 2026-12-05 修复交付实测（报幕前缀冲突清单 + 最短复现路线）

修复针对任务复现路径：把 `demo_conflict` 改成「全员登台的《报幕·全员登台》(s0) →
原首场《序幕·客厅》(s1) → 舞会/战场双分支」后，旧版合流清单每条只保留首个
`current`（漏掉经“换铠甲/换礼服红”路线到达的错误入场服装），且到达路径只有场次名、
看不出哪场换过装。本次改动与自测结果：

- **单元/API 测试：33/33 通过**（原 23 个全部保留并随样板结构更新，新增 10 个用例）。
  新增覆盖：报幕样板结构与两条路径；合流后 `s2/礼服红 → [日常装, 铠甲]`、
  `s3/铠甲 → [日常装, 礼服红]`（直接调 `diagnose("s0", …)` 的回归断言）；
  4 个服装变体各自的最短路线场次链/换装动作/终点冲突；用独立暴力 DFS 枚举全部
  合法复现链并断言 BFS 长度为最小值；非根会话起点（节点入场状态）路线；
  长短两条 DAG 路线时 BFS 取短链；`/api/analyze/route` 与
  `/api/rehearsal/<sid>/nodes/<nid>/route` 的 200/400/404/422 与返回结构。
  原 300 组随机 DAG 属性测试继续通过。
- **真实 WSGI 服务冒烟：60/60 通过**。用与 `Dockerfile` 相同的入口与参数
  （`gunicorn -w 1 -k gthread --threads 8 -b 127.0.0.1:8000 wsgi:app`，
  依赖按 `requirements.txt` 同约束安装 Flask 3.1 / Gunicorn 23）启动，
  `scripts/live_smoke.py` 在原 51 项基础上新增 9 项：合流清单两种错误服装、
  报幕层 4 个两难、录入页两条路线、试排页快照路线；原有可解样板两条分支全流程、
  退回首场保留 `红舞裙`、冲突拦截执行/选场全部仍通过。
- **无头 Chromium 真实点击走查：通过，浏览器控制台 0 错误、页面 0 异常**。
  `scripts/browser_check.py` 新增真实操作：录入页载入新冲突样板后断言 4 个变体芯片
  （2 冲突 × 2 错误服装），点击《舞会》`当前：铠甲` 芯片等待路线弹窗 3 个时间轴步骤、
  校验含报幕/序幕/换装/冲突文案并截图（`12-setup-route-s2-armor.png`），Esc 关闭；
  「保存并开始试排」后在试排台断言提示撤下、选场锁定、无执行按钮，再点击
  《战场》`当前：礼服红` 芯片，校验弹窗副标题含“会话节点《报幕·全员登台》入场状态”、
  3 步路线与截图（`13-rehearse-route-s3-red.png`），关闭弹窗。原有的可解样板
  编辑器计数、分支 A/B 全流程、面包屑保留、探索树 5 节点、帮助页渲染均回归通过
  （截图共 13 张，运行机 `/tmp/theater-shots/`；其中 4 张关键截图已复制到仓库
  `evidence/`：录入页合流清单、录入页最短路线弹窗、试排页冲突页、试排页快照路线弹窗）。
- **Docker Compose 核对**：沙箱内无 Docker CLI/守护进程、无 root 且禁止 user
  namespace（`unshare` EPERM），无法实际 `docker compose up`；已用官方 Compose
  v2.32.4 二进制执行 `docker-compose config --quiet` 校验 `docker-compose.yml`
  合法（服务/端口/命名卷 `theater-data` 解析正确），并以容器同一 Gunicorn 入口
  完成上述全部 HTTP 与浏览器实测。这是本沙箱的环境限制，不是 compose 文件问题；
  在有 Docker 的环境按文首 `docker compose up --build` 即可复现两页演示。

历史实测记录（上一交付，仍有效）：

- 当时 **23/23 单元测试**、**51/51 HTTP 冒烟**、无头 Chromium 走查 0 错误；
  版本变化专项浏览器验证通过（改苏晚开场服装后横幅 → 重新试排 →
  `白纱裙（新版）→ 红舞裙`）。
- 浏览器走查曾发现一个真实 CSS 缺陷：`.loading-mask/.version-banner` 的 `display:flex`
  覆盖了 `[hidden]` 的默认 `display:none`，导致加载遮罩永久拦截点击；已加
  `[hidden]{display:none!important}` 修复并回归通过（本次新增弹窗同样依赖该兜底）。

## 目录结构

```
.
├── app/
│   ├── __init__.py        # Flask 工厂、页面与 JSON API、错误处理
│   ├── planner.py         # 领域模型、DAG 校验、记忆化全称规划、冲突合流诊断、最短复现路线 BFS
│   ├── store.py           # show.json / rehearsal.json 原子持久化
│   ├── rehearsal.py       # 试排节点树：开始/执行/选场/撤销/路径
│   ├── templates/          # base/index/setup/rehearse/help
│   └── static/            # theater.css + common（冲突清单/路线弹窗）/index/setup/rehearse.js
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
- `POST /api/analyze/route`（body：`{model, target:{scene_id,actor_id,required?,current?}, origin?}`，录入页按本次检查草稿求最短复现路线）
- `GET /api/rehearsal`（版本匹配才 active）· `POST /api/rehearsal/start {reset}`
- `GET /api/rehearsal/<sid>`
- `POST /api/rehearsal/<sid>/nodes/<nid>/apply`
- `POST /api/rehearsal/<sid>/nodes/<nid>/choose {next_scene_id}`
- `POST /api/rehearsal/<sid>/nodes/<nid>/undo`
- `GET /api/rehearsal/<sid>/nodes/<nid>/path`
- `POST /api/rehearsal/<sid>/nodes/<nid>/route`（body：`{target}`，试排页按会话快照节点入场状态求最短复现路线）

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

冲突合流按 `(场次, 演员, 所需服装)` 归并，`current_options` 取所有失败路线上
观测到的错误入场服装之并集；递归每一层都做合流，父层合流只做并集、绝不覆盖
子层结果（报幕前缀样板曾因父层用首个 `current` 重建列表而漏掉变体）。

**最短复现路线**由 `Planner.shortest_reproduction(start_sid, start_state,
target…)` 给出：在失败转移图上做 BFS——每个当前场次只枚举 `candidate_actions`
的候选动作，应用动作后对每条接场边 `s→t` 仅当 `solve_state(t, 下一状态)` 仍为
无解才入图；首次命中目标 `(冲突场, 演员, 所需服装, 错误入场服装)` 的深度即
最少场次数，回溯父指针得到逐场步骤，每步标注该场动作（不换装 /
`演员：from→to`）与入场服装，终点标注具体入场冲突。同深度按候选与接场的稳定
顺序取第一条，结果可复现。录入页起点固定为所检查草稿的 `(首场, 开场服装)`；
试排页起点固定为会话当前节点的 `(节点场次, entry_costumes)` 快照。

## 已知限制

- 换装耗时、服装库存/数量、换装置信度等剧场现实约束未建模；一次换装即瞬间完成到目标服装。
- 单进程（Gunicorn 单 worker + 线程）+ 本地 JSON 文件存储，面向单机演示与小团队排练，
  不适合多用户高并发；Compose 卷保证数据持久化。
- 本开发沙箱内没有 Docker 守护进程/CLI（无 `/var/run/docker.sock`、无 root、
  禁止 user namespace），`docker compose up --build` 实测无法连接守护进程，
  因此容器内启动未在沙箱执行；已用官方 Compose v2.32.4 `config --quiet`
  校验编排文件，并以 `Dockerfile` 中同一 Gunicorn 入口与同约束依赖直接启动，
  通过全部 33 个单测、60 项 HTTP 冒烟与真实 Chromium 点击走查（见上方交付实测）。
  在具备 Docker 的环境执行文首 `docker compose up --build` 即可复现。
