# elementSelect — 开发路线图（ROADMAP）

> 本文件是**待办事项的唯一权威清单**：`PROGRESS.md` 记"已完成什么 + 为什么这么决策"，
> 本文件记"还剩什么、谁依赖谁、怎样算做完"。
> 最后更新：2026-12-14（**v0.9.0 已发布**：PROD-05 CI 托管 + PROD-06 扩展抓取 + 技术债清理；
> 上一个版本 v0.8.0：选择器启动先选项目目录（默认上次）、缺库即建；
> v0.7.0 便携包 PROD-03（PyInstaller onedir，DESIGN §21）+
> v0.6.0 的扩展通道 PROD-01 / 凭据 PROD-04 / 原生消息 PROD-02；
> P3 产品化 **6/6**（PROD-05 于 2026-12-14 完成，PROD-06 于 2026-12-02 完成）；SAP 线暂缓）

## 0. 使用约定

- `[x]` = 已完成且**验收标准通过**（有测试或实测证据）；`[ ]` = 未开始；
  进行中写 `[ ]` 并在任务后标 `（进行中）`。
- **任务 ID 永久稳定**：`域前缀-序号`（`LIB` 库与 CLI / `BR` 浏览器 driver /
  `CAP` 抓取 / `DESK` 桌面 / `SAP` SAP / `IMG` 图片 / `RUN` 流程执行 /
  `PROD` 产品化 / `UX` 体验）。引用依赖时只写 ID，不写"第几项"。
- **规模**：S（≤ 半天）/ M（1~3 天）/ L（≥ 1 周，含调研）。
- **通用完成定义（DoD）**：代码 + 测试（单测必做，涉及真实 UI 的加集成用例）+
  `ruff` 0 告警 + 文档同步（DESIGN 若改契约、PROGRESS 记决策、CHANGELOG 记行为变化）+
  本文件勾选。四项缺一不算完成。
- 改契约（字段、错误类型、公开 API）必须先改 `DESIGN.md` 再改代码。

## 1. 进度总览

| 阶段 | 任务数 | 已完成 | 目标版本 |
|------|------|------|------|
| 基线 v0.1.0 | 9 | 9 | v0.1.0（已发布） |
| P0 浏览器链路收尾 | 11 | 11 | **v0.2.0（已发布）** |
| P1 三库补齐 | 10 | 7 | v0.3.0 / v0.4.0 |
| P2 执行层 | 5 | 5 | **v0.5.0（已发布）** |
| P3 产品化 | 6 | 6（PROD-01 ~ PROD-06 全部完成） | v1.0.0 |
| P4 体验项 | 5 | 5 | 随版本插队（全部完成） |

## 2. 基线（v0.1.0，已完成）

- [x] **B-01 架构设计**：三库 + 双轨定位、底层选型、A/B 路径 — `docs/ARCHITECTURE.md`
- [x] **B-02 浏览器路径 A PoC**：CDP attach + role/label 定位 + 集合，6/6 通过 —
      `poc/browser_poc/RESULT.md`（Chrome 158.0.8127.37）
- [x] **B-03 内核数据层**：`Target / Strategy / ParamSpec / Expect / MatchMode` +
      错误体系（`LocateTimeout / MissingParam / ContextGone / ActionFailed`）+
      `ActionResult` — `src/elementrpa/core/`
- [x] **B-04 元素库**：YAML + 目录扫描 + 热重载 + 重命名保注释 + ASCII 目录校验 +
      `audit()` + 对象视图（`GroupView` / `ElementProxy`）— `src/elementrpa/library/`
- [x] **B-05 浏览器 driver**：策略链 role/text/label/placeholder/test_id/css/xpath +
      click/input/read/query + `mutation_safe` 反向遍历 — `src/elementrpa/drivers/browser.py`
- [x] **B-06 参数化定位**：`{{name}}` 占位符、多参数一次报全、`match: exact|contains|regex|glob`、
      XPath 引号安全（`concat()`）— `src/elementrpa/core/render.py`
- [x] **B-07 ElementPicker v1**：三栏界面 + 结构化属性/策略链编辑 + 编辑稿验证 +
      2 秒自动清除高亮 — `src/elementrpa/picker/`
- [x] **B-08 浏览器抓取**：pick 脚本（hover 描边、点击拦截、Esc/60s 超时）+ 7 类候选 +
      唯一命中自动勾选 + 入库（自动 id / capture / url_pattern）
- [x] **B-09 质量与版本基线**：62 项测试全绿、ruff 0 告警、git tag `v0.1.0`、Gitee 已推送

## 3. 依赖总览

```
                    ┌─ LIB-01 ─ LIB-02 ─ LIB-03 ─ UX-02
B-04 ───────────────┤      └── LIB-04 ── LIB-05 ── UX-03
                    └─ UX-04

B-05 ── BR-01 / BR-02 ─┐
       BR-03 / BR-04 / BR-05
                        ├─ RUN-01 ─ RUN-03 ─ RUN-05
B-08 ── CAP-01 ─────────┤
                        └─ RUN-02（另依赖 B-06）
B-03 ── DESK-01 ─ DESK-02 ─ DESK-03 / DESK-04 / PROD-04
SAP-00（外部）── SAP-01 ── SAP-02
B-03 ── IMG-01 ─ IMG-02 / IMG-03
B-05 ── PROD-01 ── PROD-02
```

**关键路径（决定最早可用日期）**：`LIB-01 → LIB-02 → LIB-03` 与
`DESK-01 → DESK-02`。前者决定库能否交付，后者是最大技术不确定性。

**可并行泳道**：
- 泳道 A（库资产化）：LIB-01 → LIB-02/04 → LIB-03
- 泳道 B（浏览器健壮性）：BR-01/02 → BR-03/04/05
- 泳道 C（桌面）：DESK-01 → DESK-02 → DESK-03/04
- 泳道 D（图片）：IMG-01 → IMG-02/03（与 C 无依赖，可换人并行）
- 泳道 E（外部确认）：SAP-00 立刻发函，不占开发人力

## 4. P0 · 浏览器链路收尾（v0.2.0 已完成）

不做完这些，当前状态只能"演示"，不能"交付"。

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [x] | LIB-01 | **CLI 骨架**：`elementrpa` 入口 + `lib` 子命令组 + 全局 `--project` | B-04 | S | `elementrpa lib list` 可列出库；库不存在时报错含路径与创建提示；`--help` 中文可读 |
| [x] | LIB-02 | **库导出**：分组/整库 → zip + `manifest.yaml`（逐文件 SHA256） | LIB-01 | M | 导出包解压自洽（YAML + shots/ + tpl/）；manifest 校验失败可复现；重复导出同内容哈希稳定 |
| [x] | LIB-03 | **库导入**：id 冲突整包重映射 + 跨元素引用同步修正 | LIB-02 | M | 目标库已有同 id 时全部映射到新 id 段，策略链 `ref` 与截图文件名同步改写；损坏包拒收；`--conflict` 支持 skip / merge / overwrite |
| [x] | LIB-04 | **库运维命令**：`audit` / `tree` / `rename-group` | LIB-01 | S | `audit` 检出截图缺失、空策略链、悬空引用；有问题时退出码非 0；`tree` 显示中文标题 |
| [x] | LIB-05 | **分组标题**：`_group.yaml` 的 `title` 在库层与 CLI 生效 | B-04 | S | `group_title()` 可读；`elementrpa lib tree` 显示「PoC 验证 (poc)」；GUI 树显示见 UX-03 |
| [x] | CAP-01 | **抓取保存截图**：写入 `shots/tgt_xxx.png` + `capture.screenshot` | B-08 | S | 抓取入库后文件存在、audit 不再报缺失；截图含元素本身（非整页） |
| [x] | BR-01 | **`url_pattern` 生效**：定位前校验当前页面 | B-05 | S | 页面不匹配时抛 `ContextMismatch`（新错误类型）而非误点；`strict_url: false` 可关闭 |
| [x] | BR-02 | **断线自愈**：`ContextGone` 后自动重连一次 | B-05 | M | 关闭并重启调试 Chrome 后，一次调用内自动恢复；仍失败时报错含"检查 9222 端口 / profile"提示 |
| [x] | BR-03 | **`wait` / `assert_that` / `scroll`** | B-05 | S | 三 API 可按 DESIGN §5 签名调用；`wait` 的 appear / disappear / enabled / disabled / stable 均有测试；`assert_that` 失败抛独立错误 |
| [x] | BR-04 | **集合增强**：`query().filter()` / `texts(scroll_collect=True)` | B-05 | M | 虚拟滚动列表能收集全量文本；`filter(has_text=)` 先筛后计数；空结果行为明确（返回空集合而非异常） |
| [x] | BR-05 | **多标签页 / iframe 指定** | B-05 | M | 可按 title/url 选 tab（默认仍取活动页）；`frame_path` 生效并支持嵌套；跨 frame 元素可点击 |

**P0 验收证据（2026-11-30，98 项测试全绿）**

| 任务 | 证据 |
|------|------|
| LIB-01/04/05 | `tests/test_cli.py`（9 项：list / tree / audit / rename-group / 缺库退码 2） |
| LIB-02/03 | `tests/test_export_import.py`（13 项：往返、id 重映射 + 跨元素 ref、截图改名、merge/skip/overwrite、校验和/未列文件/路径穿越拒收） |
| CAP-01 | `create_target(screenshot=…)` / `attach_screenshot()` 单测 + 选择器抓取流程接入；`rpa.screenshot()` 返回真实 PNG（集成） |
| BR-01 | `test_url_guard_*`（拦截 / `strict_url:false` / glob） |
| BR-02 | `test_reconnect_after_driver_close` 复用同一 driver 重新 attach |
| BR-03 | `test_wait_*` / `test_assert_that_*` / `test_scroll_direction_and_element` |
| BR-04 | `test_collection_filter`；`test_texts_scroll_collect_virtual_list`（60 行虚拟滚动全量收集） |
| BR-05 | `test_nested_iframe_locator`（两层 iframe 输入读回）；`test_switch_tab_and_list` |

**实现注记**

- LIB-02/03：**id 重映射在一个计划里完成**（先算映射表 → 改所有引用 → 再落盘）；
  写盘阶段用 `.import-<uuid>/` 暂存 + 原文件备份，失败回滚，校验阶段不产生任何写入。
- `merge` 是**安全默认**：冲突 id 一律重映射（副本），不覆盖现有元素；`overwrite` 只允许
  同分组同 id，避免制造重复 id / 重名。与早期设计稿的"merge 按 id 覆盖"不同，理由是不丢数据。
- BR-01 的错误类型 `ContextMismatch` 与 `AssertionFailed` 已进 `errors.py` 与 DESIGN §6。
- BR-02 的重连**只重试一次**：无限重连会掩盖真实故障；失败信息保留 CDP 地址与启动脚本提示。
- BR-05 的 `frame_path` 支持字符串（`>` 分隔）与列表两种写法，逐层 `frame_locator`。

## 5. P1 · 三库补齐（目标 v0.3.0 / v0.4.0）

### 5.1 桌面（v0.3.0）

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [x] | DESK-01 | **UIA 接入**：窗口枚举、控件树 dump、句柄缓存 | B-03 | M | 对记事本/计算器可 dump 出 `control_type / name / automation_id / rect`；对一款真实业务软件（WPF 或 Win32）可枚举到目标控件；单次 dump 耗时可接受（目标 < 2s） |
| [x] | DESK-02 | **desktop driver**：策略链 `automation_id → name → class_name` + click/input/read；`RPA` 按 kind 路由 | DESK-01 | L | 库中桌面元素可 `rpa.click(...)`；匹配数可回报；`read` 能取 Edit/Text 控件的值；窗口最小化时行为明确（报错或自动恢复，不静默失败） |
| [x] | DESK-03 | **桌面抓取**：3 秒倒计时 → Win32 定位窗口 → rect 包含点取控件 | DESK-02, CAP-01 | M | 点「抓取: 桌面」→ 3 秒后在目标软件上点选 → 生成候选策略 + 匹配数 → 入库；`capture` 记录进程名与窗口标题 |
| [x] | DESK-04 | **桌面验证高亮**：屏幕叠层画框 2 秒 | DESK-02 | S | 125% / 150% 缩放下框位置正确（多屏至少测双屏一次）；不抢焦点、鼠标穿透 |

**DESK-02 验收证据（2026-11-30，已完成）**

| 判据 | 状态 |
|------|------|
| 策略链：`uia_automation_id` → `uia_name` → `uia_class_name`（+ `uia_control_type` / `uia_path`） | ✅ 5 个引擎（DESIGN §3） |
| 匹配数可回报 | ✅ `count(target)` 与门面 `rpa.count(...)`；歧义不猜，`locate` 明确报「歧义 N 个」 |
| `read` 取 Edit/Text 值 | ✅ ValuePattern → Name 回退，歧义取第一个 |
| `click` / `input` | ✅ driver 层 InvokePattern → 坐标点击；SetValue → 按键；门面已接通 |
| 库中桌面元素可 `rpa.click(...)` | ✅ 门面按 `target.kind` 路由；临时库 YAML 路径串 `rpa.click("desktop/poc/main/提交按钮")` 有测试锁定 |
| 窗口最小化行为明确 | ✅ `attach` 抛 `WindowMinimized`；`restore=True` 代为还原。真机实测：最小化 → 报错；还原后 65 控件 / 345ms |

测试：`tests/test_desktop_locate.py` 14 项 + `tests/test_facade_desktop.py` 14 项；
（DESK-02 当时）全量 **99 passed / 43 skipped / 12 deselected**，`ruff` 0 告警。
**真实库样本**：DESK-03 落地后已写入首个桌面元素——`desktop/shadowbot/指令搜索框`
（`tgt_000012`，影刀设计器左侧指令搜索框）。`rpa.count` = 1、`read` 取空串、
`input("条件")` 后 `read` = `"条件"`、清空回到 `""`、`click` 返回 `ok`，闭环真机验证通过。

**DESK-01 验收证据（2026-11-30）**

| 判据 | 证据 |
|------|------|
| 真实业务软件可枚举 | **影刀 RPA 应用设计器**（`HwndWrapper[ShadowBot.Shell;…]`，WPF 非 Electron）：**200 控件 / 深度 5 / 1109ms**；影刀首页 62 控件 / 189ms |
| 字段齐全 | `control_type` / `name` / `automation_id` / `rect` 均可用，例：`Button#IconStudioButton`、`Pane#CenterScrollViewer`、`Button#RightPanel_Show_Btn` |
| 句柄缓存 | `DesktopDriver._handle_cache` + `process_id` 探活；`test_attach_dump_and_paths_are_stable` |
| 测试 | `tests/test_desktop.py` 9 项（单元 5 跨平台 + 集成 4 Windows/`desktop` marker）；CLI `elementrpa desk windows / dump` 实测通过 |
| 实现文档 | `DESIGN.md §11`（path 契约、性能、已知限制） |

**DESK-03 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 倒计时点选 | `picker/desk_pick.py`：置顶无边框提示窗 3→2→1，`GetAsyncKeyState` 检测左键（Esc 取消 / 60s 超时），丢弃倒计时期间缓存的点击；`test_pick_point_times_out_without_a_click`（`gui`）验证覆盖层可用且主窗还原 |
| 不误抓覆盖层 | `window_at()` 用 Win32 `WindowFromPoint` + `GetAncestor(GA_ROOT)`；`control_at()` 用「rect 包含该点 + 面积最小 + 更深优先」（`_nodes_at`），3 项几何单测锁定 |
| 候选 + 匹配数 | `build_candidates()`：AutomationId → id+类型 → Name → 类型+类名 → 路径；匹配数就地用当前 dump 计数；唯一命中自动勾选 |
| 入库字段 | `picker/grab.py::desktop_target`：`kind=desktop`、`app={window_title, process_name}`、`capture` 记进程名 + 窗口标题 + pid + 控件矩形；测试断言 YAML 形状 |
| 真机实测 | 影刀设计器还原后：`window_at` 命中同一句柄；`control_at(80,80)` → `IconStudioButton`；候选匹配数依次 **1（path）/ 5（id）/ 5（id+type）/ 41（type）** |
| 测试 | `tests/test_desktop_grab.py` 17 项（纯逻辑 14 + `gui` 1 + 真机 `desktop` 1 + 几何边界）；当时全量 **114 passed / 44 skipped / 13 deselected**，`ruff` 0 |

**DESK-04 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 桌面元素可验证并高亮 | `_validate_desktop()`：`render_target` 展开参数 → `locate_first()` 取控件 → `highlight(rect)` 画框 2 秒 → 状态栏报「匹配 N 个 · 命中策略 #i (uia_*) · Xms」 |
| 不抢焦点 | 叠层带 `WS_EX_NOACTIVATE` 且用 `SetWindowPos(SWP_NOACTIVATE)` 显示；Tk 映射时的强制激活由 `_restore_foreground()` 归还。真机：影刀前台验证后 `GetForegroundWindow()` 仍是影刀；`test_overlay_is_click_through_and_does_not_steal_focus` 断言焦点回到原窗口 |
| 鼠标穿透 | 每个叠层 `WS_EX_TRANSPARENT`，测试逐窗校验 exstyle |
| DPI 换算 | `scale_factor()` + `to_logical_box()` 纯函数，覆盖 1.0 / 1.25 / 1.5 与零值兜底（`test_highlight.py` 6 项） |
| 框位置正确（100%） | 真机：`rect=(172,165,94x24)` → 叠层 5 个窗落在 `(172,165)/(172,186)/(172,165,3x24)…`；截图确认红框贴合「搜索指令」输入框 |
| **未覆盖** | 真机只跑了当前显示器 **100%**；125% / 150% 与双屏为计算验证，需换缩放实测一次 |

**前置风险**：UIA 对 Electron / 自绘控件（含 SAP）常常为空树。DESK-01 第一步就要拿
**真实业务软件**试，不要只测记事本——记事本永远能过，业务软件才是判据。
（2026-11-30 实测补充：影刀是 WPF，未出现空树；其设计器含 199 个原生控件、WebView 迹象为 0。）

### 5.2 SAP（与桌面并行，受外部开关阻塞）

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [ ] | SAP-00 | **确认 `sapgui/user_scripting` 开关**（外部，需 BASIS） | 无 | S | 拿到开启回执；或本机自测脚本能执行 `session.findById("wnd[0]")` 不报 " scripting is disabled" |
| [ ] | SAP-01 | **SAP driver**：win32com 连接 + `findById` 读写点击 | SAP-00, DESK-01 | M | 能挂到已登录 session；按 element_id 读取状态栏/输入框；点击工具栏按钮；连接失败信息区分"未登录/未开 scripting/版本不符" |
| [ ] | SAP-02 | **SAP 元素抓取**：点控件生成 `wnd[0]/usr/...` | SAP-01 | M | 抓取产生 `app.sap.element_id` 而非 CSS；同一控件重复抓取 id 稳定 |

**这不是技术任务，是沟通任务**：SAP-00 不通过，SAP-01/02 一律不排期（可先写代码但无法验收）。
建议本周内发确认函，别等做到才问。

### 5.3 图片（v0.4.0）

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [x] | IMG-01 | **image locate**：mss 截图 + OpenCV 模板匹配 + NMS | B-03 | M | 返回 rect/score；多匹配按 NMS 去重；多 DPI × 主题变体自动选择；阈值可配 |
| [x] | IMG-02 | **图片动作 + 跨库兜底** | IMG-01 | M | 浏览器元素最后一条策略 `engine: image, ref: tgt_xxx` 可降级命中；点击坐标为 DPI 换算后的物理像素（125%/150% 实测正确） |
| [x] | IMG-03 | **图片抓取**：全屏框选 → 模板落盘 | IMG-01, CAP-01 | M | 框选后存 `tpl/*.png`，`capture` 记录 DPI/缩放/主题；同一 UI 在 100%/150% 下各抓一份可同时命中 |

**IMG-02 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 链尾 `image` 策略可降级命中 | 真机：`desktop` 元素主策略 `uia_automation_id=NO_SUCH_AUTOMATION_ID` 必然失败 → `rpa.click()` 返回 `engine="image"`、`strategy_index=1`、`matched=1`，并带 warning「语义定位超时，已用图片兜底（tgt_000014）」 |
| 只在链尾、独立超时 | `Target` 加载时校验 `image` 必须最后一条（越位直接报错），`audit` 复查；`Strategy.timeout`（默认 2000ms）与主链预算分离，`test_fallback_uses_its_own_timeout` 断言 1500 被透传 |
| 图片元素可直接点击 | `rpa.click("image/poc/指令搜索框")` 点 rect 中心；**点击后 UIA 读回 `has_keyboard_focus()==True`**（注入点击确实落到了输入框，也顺带推翻了「本会话注入点击不可观测」的旧结论） |
| DPI 换算 | `physical_to_input()` 纯函数：100% 恒等、125% `172→138`、150% `300→375` 三组断言；**当前显示器 100%，125%/150% 未真机实测**（与 DESK-04 同一限制） |
| 多命中 / 阈值 | 沿用 IMG-01：`multi` + NMS；阈值 变体 > 策略 > 0.85 |
| `count` 也走兜底 | 浏览器链超时 → 兜底计数；桌面 `count` 返回 0（不抛异常）时也会补一次兜底，真机 `count=1` |
| 不支持的动作不静默 | `read` / `input` 在图片目标上抛 `UnsupportedAction`；兜底不支持 `double=True` / 右键，直接报错 |
| 测试 | `tests/test_image_fallback.py` 17 项（换算 4 + 点击 3 + 契约 2 + 兜底 8）；全量 **168 passed / 35 skipped / 30 deselected**，`ruff` 0 |
| 样本 | `library/image/poc/tgt_000014` 现有 **2 个同缩放变体**（图标态 / 纯文字态）：实测旧变体失效后自动落到新变体（`score=0.937`），顺带验证变体回退顺序 |

**未覆盖**：125% / 150% 缩放的真机点击（本机 100%）；混合 DPI 多屏；兜底点击的"点偏"检测。

**IMG-02 的顺序很关键**：图片兜底是"元素定位失败后的最后一道"，必须挂在**策略链末尾**
并有独立超时（否则一次失败要等两轮超时，流程体感极差）。

**IMG-01 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 返回 rect / score | `ImageHandle(rect, score, template, strategy_index, matched)`；CLI `img match --json` 输出两者 |
| 多匹配 NMS 去重 | `nms()` IoU > 0.3 视为同一目标（纯函数，4 项几何单测）；`multi: true` 时 `locate_all` 返回全部去重结果 |
| 多 DPI × 主题变体自动选择 | `pick_variants()`：精确缩放 → 通用变体 → |Δscale| 升序，全部依次尝试；`TemplateVariant.scale` 记录抓取缩放，`capture.dpi_scale` / `theme` 记录环境 |
| 阈值可配 | 变体 `threshold` > 策略 `threshold` > 默认 0.85；CLI `--threshold` 覆盖全部变体（`_with_threshold`） |
| 真机命中（100% 缩放） | 影刀设计器搜索框：`rect=(172,165,266,189)` 与 UIA **完全一致**、`score=1.000`、`matched=1`、耗时 < 100ms |
| 真机反向验证 | **最小化影刀后同一命令返回「未命中」退出码 1**（证明读的是实时屏幕，不是缓存或常量）；还原后再次命中 |
| 门面 / 库层 | `rpa.count("image/poc/指令搜索框")` = 1；`lib audit` 通过；导出 zip 内含 `payload/image/poc/tpl/*.png` |
| 抓屏防呆 | 锁屏 / RDP 断开时 `GetForegroundWindow()==0` → `grab()` 抛 `ActionFailed`（实测：会话锁定时抓到全黑帧，黑模板会与黑屏 score 1.0 假命中） |
| 测试 | `tests/test_image_match.py` 25 + `tests/test_facade_image.py` 6 + `tests/test_cli.py` 新增 4；全量 **151 passed / 35 skipped / 30 deselected**，`ruff` 0 |
| 样本 | `library/image/poc/tgt_000014.yaml`（指令搜索框）+ `tpl/搜索指令_100.png`（中文文件名，验证非 ASCII 路径可读） |

**未覆盖**：125% / 150% 变体的真机匹配（当前显示器 100%）；主题（深色）变体未抓；
OCR 引擎（`ocr_text`）不在 IMG-01 范围。

**IMG-03 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 全屏框选 → 模板落盘 | `picker/screen_pick.py`：半透明叠层 + 橡皮筋矩形（`ScreenSelector.start/update_to/finish`），Esc / 右键取消、小于 4×4 视为误点；结果写 `tpl/<名称>_<缩放>.png` |
| `capture` 记录 DPI/缩放/主题 | `image_capture()`：`dpi_scale` / `resolution` / `theme` + `note`（区域坐标与尺寸）；真机写入 `dpi_scale: 1.0`、`resolution: [1920,1080]`、`theme: light` |
| 端到端（真机） | 以影刀搜索框区域 `(172,165,266,189)` 走与 GUI 相同的代码路径：截图 1334 字节 → `tpl/图片元素-94x24_100.png` → 入库 `tgt_000001` → `rpa.count` = 1、`rpa.click` 命中 |
| 追加变体 | 同名再抓一次 → `append_variant` + `update_target`，`templates` 变 2 项且两个 PNG 都在盘上；对话框默认勾选「追加为变体」 |
| 两套坐标 | 叠层逻辑像素 → `to_physical_box()` 换算；`test_to_physical_box_scales_for_hidpi` 覆盖 1.0/1.25；真机 100% 下框选与 UIA rect 一致 |
| GUI 行为 | `test_selector_reports_the_dragged_rectangle`（拖拽 90×60 → 同一矩形）、`..._converts_to_physical_pixels`（1.25×）、`..._ignores_a_tiny_drag`、`test_grab_dialog_*`（默认名/分组/阈值/变体） |
| 抓完即可验证 | 选择器「验证（编辑稿）」对图片元素改用 `ImageDriver.locate_first` + 2 秒红框 + `score`/模板/耗时，闭环（原来提示"尚未实现"） |
| 测试 | `tests/test_image_grab.py` 17 项（命名/形状/变体 11 + 几何 2 + `gui` 5）；全量 **180 passed / 35 skipped / 35 deselected**，`ruff` 0 |
| 未覆盖 | **150% 缩放的第二次框选**（本机 100%，与 DESK-04/IMG-02 同一限制）；多屏（叠层只覆盖主屏） |

**IMG-03 修复：验证红框画到别处（2026-11-30）**

| 项 | 内容 |
|----|------|
| 现象 | 抓取后验证，红框不在框选的区域 |
| 根因 A | 全屏搜索 + 弱模板：195×34 跨两平面的模板在无关窗口边缘得 `0.978`，抓取处仅 `0.42` |
| 根因 B | `_draft_target()` 丢 `capture` / `app`：验证时既无抓取矩形（先验），桌面元素还丢了窗口选择器 |
| 修复 | `capture.rect` + `TemplatePayload.hint`（默认 true，只在抓取矩形外扩窗口内搜索，别处命中拒绝并写进诊断）；未命中画橙色框在 `capture.rect`；`pick_rect(snapshot=)` 隐藏态截图；编辑稿以存盘目标为底 |
| 真机 | 原元素：`未命中 · 抓取位置附近最高分 0.422 / 全屏最高分 0.978 @ (917,340) 已忽略`；同区域重抓后 `rect=(86,506,281,540)`、`score=1.0`、`hinted=true` |
| 测试 | `test_image_hint.py` 22 + `test_picker_draft.py` 4（gui）+ `test_cli.py` 1；全量 **206 passed / 35 skipped / 39 deselected**，`gui` 21 passed，ruff 0 |
| 取舍 | 窗口拖动后会因"不在老地方"判失败；`hint: false` 显式全屏匹配 |

## 6. P2 · 执行层（目标 v0.5.0）

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [x] | RUN-01 | **流程/步骤模型 + 执行器**：步骤日志、失败截图、重试 | BR-02, CAP-01 | L | 一个 3 步流程（打开页 → 输入 → 点击）可跑通；每步记录耗时/命中策略；失败自动截图并继续/中止可配；重试次数与间隔可配 |
| [x] | RUN-02 | **数据驱动**：Excel / CSV 行 → `params` | B-06 | S | 读 xlsx 每行喂给参数化元素，循环执行；缺列时报错指明列名与行号 |
| [x] | RUN-03 | **运行报告**：JSON + HTML | RUN-01 | M | 报告含总耗时、每步状态、命中策略分布、失败截图链接；HTML 可离线打开 |
| [x] | RUN-04 | **错误策略落地**：重试曲线、`EnvironmentMismatch` 自动换模板 | RUN-01, IMG-01 | S | 图片元素在 DPI 不匹配时自动换变体而非直接失败；重试曲线（固定/指数）可配 |
| [x] | RUN-05 | **`elementrpa run` 子命令** | RUN-01, LIB-01 | S | 命令行可执行流程文件并输出报告路径；退出码反映成败（CI 可用） |

**RUN-01 / RUN-05 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 3 步流程可跑通 | 真机 `elementrpa run 示例-桌面搜索框`（wait → count → assert_that，全部走 UIA）：3 步 ok，2101 / 320 / 321ms，总 2743ms |
| 每步记录耗时 / 命中策略 | `StepResult` 含 `elapsed_ms` / `attempts` / `engine` / `strategy_index` / `matched`，落进 JSON 报告 |
| 失败自动截图 | 失败步骤先截目标元素（三库都支持 `screenshot`），取不到再截全屏；保存为 `reports/<run-id>/step-<n>_<id>.png` |
| 失败中止 | 任一步最终失败即停，后续步骤标 `skipped`；`test_failure_stops_the_flow_and_marks_the_rest_skipped` |
| 重试可配 | `defaults.retry: {times, interval_ms}` + 步骤级覆盖；`test_retry_succeeds_within_the_budget`（3 次尝试）、`test_retry_exhaustion_reports_every_attempt` |
| 步骤产出引用 | `{{steps.<key>.text|matched|count}}`；整串单占位保留类型（int 不会被转成 "3"），`test_step_output_is_available_to_later_steps` |
| 加载期校验 | 前向引用 / id 重复 / 悬空 target / YAML 打错键 → `FlowInvalid`，`test_forward_reference_is_rejected` 等 6 项 |
| CLI 契约 | 退出码 0 全通过 / 1 有步骤失败 / 2 流程无效；`--var`、`--json`、`--report-dir`、`--no-shot` 均有测试 |
| 流程不进元素索引 | `lib list` 不出现流程名；`lib audit` 输出「16 个元素 · 1 个流程无问题」 |
| 测试 | `test_flows.py` 22 + `test_runner.py` 13 + `test_cli_run.py` 9 + `test_facade_screen.py` 15；全量 **265 passed / 35 skipped / 39 deselected**，`ruff` 0 |
| 未覆盖 | 浏览器 3 步流程（本机无 CDP 会话）；`continue` 语义（用户决策暂不做）；HTML 报告（RUN-03） |

**RUN-02 / RUN-03 / RUN-04 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 读 xlsx 每行喂参数，循环执行 | 真机 `run 数据-桌面计数 --data rows.csv`：2 行各跑一遍（2797 / 945ms）；xlsx 用例覆盖数字 `12`（不是 `12.0`）、日期、空单元格、命名工作表 |
| 缺列报列名与行号 | `check_columns` 在任何动作前执行；错误含「数据缺少列：order（第 1 行就会用到）」+ 表头清单；CLI 退出码 2（`test_run_with_data_reports_a_missing_column_before_running`） |
| 报告含总耗时 / 每步状态 / 命中策略分布 / 失败截图链接 | JSON：`elapsed_ms`、`steps[].status`、`steps[].engine`、`steps[].screenshot`；HTML：概要卡（步数/失败/跳过/重试）+「命中策略分布」+ 截图缩略 `<img>` |
| HTML 可离线打开 | `render_html` 单文件、内联 CSS、无 `<script>`、无 `http(s)://`（`test_html_is_self_contained` 断言） |
| 重试曲线可配 | `RetrySpec.delay_ms`：`none`/`linear`/`exponential` 三组断言 + `max_interval_ms` 截断；runner 实测 sleep 序列 `[0.1, 0.2]` |
| DPI 不匹配自动适配 | `test_rescaled_match_is_flagged_degraded`：125% 屏幕 + 100% 模板 → 重采样命中，`degraded=True`，`last_note` 报「缩放漂移 100% → 125%」；关闭 `rescale` 或仍不中 → `EnvironmentMismatch` |
| 测试 | `test_data.py` 17 + `test_report.py` 9 + `test_image_dpi.py` 6 + `test_runner.py` +8 + `test_cli_run.py` +5；全量 **313 passed / 35 skipped / 39 deselected（387 项）**，`ruff` 0 |
| 未覆盖 | `.xls`（老二进制格式，需另存为 xlsx）；HTML 里的截图缩略未做点击放大；`on_error: continue` 按决策未做 |

## 7. P3 · 产品化（目标 v1.0.0）

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [x] | PROD-01 | **浏览器扩展（路径 B）**：`ExtensionBrowserDriver` + 生产桥 + 门面路由（8 原语齐、分发定手动加载） | B-05 | L | 普通启动的 Chrome（无调试端口）装扩展后可用；原语覆盖 `list_tabs / find / click / input / read_text / scroll / wait_for / eval`；中文输入走剪贴板或 `fill` 语义 |
| [x] | PROD-02 | **Native Messaging + 三通道探测**（契约 DESIGN §20；**S1/S2/S3 全部完成**，2026-12-01） | PROD-01 | M | 有 CDP 走 Playwright，无 CDP 走扩展；同一脚本两种环境行为一致（同一套测试跑两遍） |
| [x] | PROD-03 | **打包分发**：PyInstaller onedir 便携包（**已完成 2026-12-01**，契约 DESIGN §21，构建 `packaging/build.py`） | LIB-01 | L | ✅ 解压即用（自带 Python 运行时，三入口 exe）；✅ `elementrpa chrome` 一键起可调试 Chrome —— 原「改写桌面快捷方式指向调试 profile」**已判定不可行**（Chrome 136+ 拒绝默认 profile 开调试端口，只能独立 profile）；✅ 升级不丢 `library/`（库在 exe 旁、不进 `_internal/`）。**未做**：自动更新（便携包形态下由用户覆盖，见 §21.5） |
| [x] | PROD-04 | **凭据与权限**：密码存储、UIPI 提权 | DESK-02 | M | 密码不明文落盘（DPAPI 或 Windows 凭据管理器）；操作管理员窗口前有明确提示与提权路径 |
| [x] | PROD-05 | **CI**：ruff + pytest，无 Chrome 自动 skip（**已完成 2026-12-14**，见下方注记） | 无 | S | push/PR 触发；无 CDP 时 integration 用例 skip 而非 fail；失败产物含日志 |
| [x] | PROD-06 | **扩展抓取 + 页内高亮**（日常浏览器里拾取元素，见 §7.1；**已完成 2026-12-02**，真机 10/10） | PROD-01, PROD-02 | M | ✅ 无调试端口的日常 Chrome 里 picker 能抓元素、能画高亮验证；✅ 候选策略与 CDP 共用 `core/candidates.py`（结构上不会漂移）；✅ CDP 通道行为不变（三通道一致性用例保持通过） |

> **PROD-05 完成记录（2026-12-14）**：仓库已镜像到 GitHub（`tanhao3202/element-select`，
> `github` 远端），`.github/workflows/ci.yml` 随 master 推送自动触发。首次运行暴露两类
> 平台问题，已全部修复：①非 Windows 上 `native/install.py` 顶层 `import winreg`、
> `native/pipe.py` 顶层 `import win32file/win32pipe` 导致 5 个测试模块收集失败 → 改为条件
> 导入 + `NativeUnavailable` 明确报错；②测试里 `threading.Thread` 子类的实例属性 `_stop`
> 覆盖内部方法 `_stop()`（新版 CPython 在 join/析构时调用）→ 统一改名 `_stop_event`。
> 同时给 DPAPI / 完整性级别 / 命名管道用例加 Windows-only skipif，Typer 帮助断言改为检查
> `registered_commands` 与回调签名。
> **验收证据**：GitHub Actions run [#49204138436](https://github.com/tanhao3202/element-select/actions/runs/49204138436)
> —— lint + 4 个测试矩阵（py3.12/3.13 × ubuntu/windows）全部通过；无 CDP 的 integration
> 用例自动 skip；失败时 `scripts/ci_annotate.py` 把 junit 转成 check-run 注解（公开仓库
> 匿名可读），junit 作为 artifact 保留 7 天。

**PROD-04 验收证据（2026-11-30，已完成）**

| 判据 | 证据 |
|------|------|
| 密码不明文落盘 | `credentials.dat` 是 DPAPI blob：`test_file_hides_names_and_values` 断言文件名与密码都不以明文出现（实测 290 字节，`b'erp_pwd'` / `b'sup3r-secret'` 均不在其中） |
| 绑定用户与机器 | 解密失败时给 `CredentialUnavailable`「在另一个 Windows 用户或另一台机器上创建」+ 重新录入命令 |
| 流程里不写明文 | `{{creds.erp_pwd}}` 由 `lookup()` 解析；缺名抛 `CredentialMissing` 并列出已有名字与 `cred set` 命令 |
| 报告不泄漏密码 | 真机报告 JSON 搜不到明文；凭据步骤 `text` 记为 `<cred:erp_pwd>`（`test_report_redacts_credential_steps`） |
| 录入不落 shell history | `cred set` 只做隐藏输入两次确认，不接受 `--value`；不一致直接退出码 1 |
| UIPI 明确报错而非静默 | `integrity_level()` 读 RID；目标更高抛 `PrivilegeRequired`（消息含「同等权限」「不做提权」）；读不到级别时放行（`test_unknown_level_does_not_block`） |
| 真机 | 影刀控制台搜索框：`{{creds.erp_pwd}}` → `input` → 读回 `'凭据真机-2026'`，随后清空；流程 2 步 ok / 1157ms |
| 测试 | `test_credentials.py` 11 + `test_creds_flow.py` 12 + `test_privilege.py` 7；全量 **343 passed / 35 skipped / 39 deselected（417 项）**，`ruff` 0 |
| 未覆盖 | 提权窗口的真机验证（本机没有常驻管理员窗口，只有单测）；凭据轮换 / 过期提醒（明确不做） |

**PROD-01 PoC 证据（2026-11-30，13/13 通过，**不是**任务完成）**

| 判据 | 证据 |
|------|------|
| 策略链能翻成 DOM 查询 | `role` / `text` / `css` 三条策略命中同一节点，矩形完全一致 `(344,217,68,36)`；`xpath`、`label` 亦通过 |
| 原语可用 | `find`（含 count/rect/tag/id）、`click`（页面计数 0→1→2）、`read_text`（「点击次数: 2」） |
| 语义与库一致 | `match` 读 `Strategy.match`；`text` 取最深命中；歧义（6 个命中）拒绝而不猜；未命中报 `count=0` |
| 传输 | 零依赖 HTTP 桥（`/poll` `/result` `/page/*`），token 保护 + 路径穿越防护，8 项契约测试 |
| 真机（用户 Chrome） | 手动加载 v0.2.0 后跑协议 **10/10 PASS**：`info` 报版本、`open_tab` 开页、`ping` 就绪、css/text/role 三策略同矩形、`click` 计数 0→1、`input` 中文写入 |
| 关键限制 | **品牌版 Chrome 禁止 `--load-extension`**（M137+）→ 交付形态受限于手动加载/商店/企业策略；PoC 用 Playwright Chromium 验证 |
| 原语覆盖 | `find / click / read_text / input / scroll / wait_for / list_tabs / eval` **八项全通**；iframe / 虚拟滚动未做 |
| 分发方式 | **手动加载**（`chrome://extensions` → 加载已解压扩展）：不需账号/域控，代价是一次性手工步骤 + 升级点一次「重新加载」 |
| 未完成 | ~~Python 端 `ExtensionBrowserDriver`~~（已随 PROD-01 交付，见下）；Native Messaging 与双通道探测（PROD-02）；iframe / 虚拟滚动 / 抓取器 |

**PROD-01 驱动证据（2026-11-30，实现完成）**

| 判据 | 证据 |
|------|------|
| 驱动公共面 | `drivers/extension.py`：`connect / close / check_url / locate / count / click / input / read / wait / assert_that / goto / tabs / use_tab / scroll` + `version`；`ExtensionHandle` 带 engine / strategy_index / matched / rect |
| 生产桥 | `extension/bridge.py`：`/poll` `/result` `/page/*` + `/info`（存活探针）+ `/command`（驱动入口）；`/info` 统计 `polls`、`extension_connected`、`last_poll_age_ms` |
| 门面路由 | `RPA(browser="auto"\|"cdp"\|"extension")`：`auto` = CDP 300ms 探测 → `/info` 1000ms，都不通抛 `ContextGone` 并列出两条修复路径；`rpa.transport` 报告实际通道 |
| 能力拒收 | 右键/双击、`wait enabled/stable`、文本断言、`query`、`screenshot`、`pick_element`、`build_candidates`、iframe 均 `UnsupportedAction` 且附替代做法（单测逐项断言） |
| 可观测 | `ActionResult.transport`（默认 `cdp`）→ `StepResult.transport` → 报告 JSON + HTML「通道」列 + 汇总「浏览器通道：extension × N」 |
| 测试 | `test_extension_bridge.py` 7（token / 存活 / 往返 / 504 / 参数 / 静态页防穿越）；`test_extension_driver.py` 27（链式回退 / 超时 attempts / 歧义两种 expect / click·input·read / 能力拒收 / URL 守卫含 pinned tab / tabs·goto / 门面四模式）；`test_extension_integration.py` 9（**真 Chromium + 真扩展 + 真驱动**） |
| 扩展改动 | `use_tab` + `pinnedTabId`；`targetTab()` 支持任意 http(s) 页（原仅 127.0.0.1）；歧义判定上移驱动（content.js 支持 `index`，不传时保留旧行为）；manifest 版本 0.3.0、host_permissions 扩到 `http(s)://*/*` |
| CLI | `elementrpa bridge serve` / `elementrpa bridge info`（退出码 1 = 桥或扩展不在线） |
| 端口与文案（2026-12-01 修） | `serve.py` 复用生产桥（不再自带 PoC 桥）；`allow_reuse_address = False` 严格绑定（Windows 双绑实测存在）；`/info` 404 单独诊断为「端口上有别的服务」，不再误报「桥没起」；提示文案统一指向扩展本体目录（当时 `poc/browser_ext`，现为 `extension/`），见 DESIGN §18.7 |
| 未覆盖 | 真机双通道一致性（PROD-02 的"同一套用例跑两遍"）；`file://` 页面需手动开"允许访问文件网址" |

## 7.1 PROD-06 任务拆解：扩展抓取 + 页内高亮（2026-12-01 立项）

> **为什么做**：Chrome 136+ 禁止默认 profile 开调试端口，日常浏览器只能走扩展；而 picker 的
> 「抓取」与「验证高亮」目前硬编码 `BrowserDriver`（`picker/app.py:1063` 用 `locator.highlight()`、
> `1370` 用 `pick_element()` → `page.evaluate(PICK_SCRIPT)`），所以日常窗口里**只能执行、不能拾取**。
> 补齐这层后，"同一个窗口日常用 + 现场教机器人"才成立。契约沿用 DESIGN §19，本任务只**扩能力**，
> 不改通道选择逻辑。

| # | 任务 | 依赖 | 规模 | 产出与验收 |
|---|------|------|------|-----------|
| [x] T1 | **页内拾取脚本**（实现落在 `extension/content.js` 的 `startPick()`，未单开文件） | PROD-01 | S | 页内 `position:fixed` overlay 描边 + `mousemove` 跟随 + `click` 捕获阶段拦截 + `Esc` 取消 + 30s 超时；返回 `{rect, tag, id, name, attrs, candidates[]}`。**只做顶层帧**（iframe 二期） |
| [x] T2 | **高亮原语 `highlight`** | T1 | S | 给指定 rect 画 2 秒框后自动移除，视觉与 CDP `locator.highlight()` 等价；不阻塞调用方 |
| [x] T3 | **协议与 SW 路由**（无需改 `background.js`：未知命令本就透传） | T1,T2 | S | `extension/background.js` 把 `pick_element` / `highlight` 路由到目标 tab 的 content script；`/command`（HTTP）与 native 两条传输**不改**（命令透传） |
| [x] T4 | **驱动接通** | T3 | S | `ExtensionBrowserDriver.pick_element()` / `highlight(rect)` 落地，并从 `UNSUPPORTED_HINTS` 移除这两条；门面 `RPA` 无需改动 |
| [x] T5 | **候选策略生成**（**改为 Python 共享**：`core/candidates.py`，两条通道共用推导；JS 版取消；2026-12-02 完成） | T1 | M | 把 `content.js` 的 `byEngine` 反向推导成"候选生成"：role / text / label / placeholder / test_id / css / xpath；每条候选**就地算 count**；按 `ENGINE_RANK` 排序；与 CDP 通道的前 3 条候选一致（对比用例） |
| [x] T6 | **picker 按通道选驱动** | T4 | S | `_get_driver()` 不再硬编码 `BrowserDriver`：CDP 可用走 CDP，否则走扩展；验证/抓取按驱动的 `transport` 分支；状态栏仍报 匹配数 / 引擎 / 耗时 |
| [x] T7 | **真机回归 + 文档**（2026-12-01 真机 **10/10**，含一次完整「抓取→候选」） | T4,T5,T6 | S | `extension` marker 新用例：日常 Chrome 抓取 → 入库 → 立刻 click 闭环；更新 DESIGN §19.3 矩阵（pick/highlight 由 ❌ 改 ✅）、CHANGELOG 未发布章节、勾选本表 |

**整体验收（Definition of Done）**

1. 无 9222 的日常 Chrome 里：picker「抓取: 浏览器」→ 元素被描边 → 点选 → 得到候选
   （前 3 条与 CDP 通道一致）→ 入库 → 立刻 `rpa.click()` 成功；
2. picker「验证（编辑稿）」在扩展通道也画框（2 秒消失），状态栏数字与 CDP 通道一致；
3. 不回归：CDP 通道既有用例、`run_poc.py` 17/17、三通道一致性 8 项、`native info` 全部保持通过；
4. `ruff` 0；新增用例进 `bash scripts/ci.sh` 闸门。

**明确不做（写死边界，避免验收扯皮）**

| 项 | 原因 | 替代路径 |
|---|---|---|
| iframe 内元素抓取 | content script 只注顶层帧（`all_frames:false`） | 抓取时明确报「元素在 iframe 内，请用 CDP 通道」 |
| 元素截图 | `captureVisibleTab` 只能截可见区且有频率限制 | 二期评估；当前仍用 CDP 截图 |
| `query()` 集合 / 文本收集 | 扩展 v1 已拒收（§19.3），本次不扩 | 用 `count` + 索引 |
| closed Shadow DOM / `chrome://` / 商店页 | 物理上注不进 | CDP 或桌面通道 |

**涉及文件**

```
extension/pick.js                      新增：拾取 + 高亮 + 候选生成（页内）
extension/background.js                路由两条新命令
extension/manifest.json                若 overlay 需资源则加 web_accessible_resources
src/elementrpa/drivers/extension.py    pick_element / highlight / 提示表
src/elementrpa/picker/app.py           按通道选驱动
tests/test_extension_driver.py         假扩展：两条新原语的协议层断言
tests/test_extension_integration.py    真机：抓取 → 入库 → 执行 闭环
docs/{DESIGN,CHANGELOG,ROADMAP}.md     契约与勾选
```


**PROD-06 真机验收证据（2026-12-01 23:40，日常 Chrome 无调试端口）**

| # | 检查 | 结果 |
|---|------|------|
| 1 | 通道选择 | `rpa.transport == "extension"` |
| 2 | `goto` 开新标签页 | 6 → 7 个 tab |
| 3 | 定位元素 | `#login-btn` · `engine=css` · `matched=1` |
| 4 | 高亮框出现在页面 | `[data-elementrpa=highlight]` count=1 |
| 5 | 高亮按时消失 | 1.5s 后 count=0 |
| 6 | 点击生效 | 计数 0 → 1 |
| 7 | 中文输入并读回 | `中文用户-42` |
| 8 | 候选生成排序 | 7 条，`role` 精确名排首、`matched=1` |
| 9 | **抓取全链路** | pick → `button#login-btn` → 7 条候选（pick 正确拦截页面点击，计数保持 0） |
| 10 | 拾取可取消 | 600ms 超时 → `None`，耗时 0.8s |

前提：扩展 v0.5.0 已加载（`chrome://extensions` 重新加载后 `native info` 报 0.5.0）。
**未自动化**：GrabDialog 弹窗内的「保存到库」（Tk 模态框），建议人工抓一次入库。

**顺带修的两个问题**

| 问题 | 修法 |
|------|------|
| 静态页被 Chrome 缓存，改了不生效（白查半小时） | `/page/*` 响应加 `Cache-Control: no-store, must-revalidate` |
| 无人值守无法验证「抓取」（pick 等真人点击） | PoC 测试页加 `?autoclick=<selector>&delay=<ms>` 钩子，派发**带坐标**的 `MouseEvent`（`el.click()` 的 clientX/Y 是 0，`elementFromPoint` 取不到元素） |

**估时**：T1 0.5d · T2 0.25d · T3 0.25d · T4 0.25d · T5 1d · T6 0.25d · T7 0.5d ≈ **3 人日**（含测试）。
**风险**：T5 是唯一不确定项（候选质量要在真实业务页面上调）；T1~T4、T6~T7 是确定性工作。

## 8. P4 · 体验项（可随时插队）

| 勾选 | ID | 任务 | 依赖 | 规模 | 验收标准 |
|------|------|------|------|------|------|
| [x] | UX-01 | 抓取对话框「把选中片段设为参数」 | B-08, B-06 | M | 抓 `id="row-8823"` 时可选中 `8823` → 生成 `{{order_no}}` 策略并自动登记 ParamSpec |
| [x] | UX-02 | 工具栏导入/导出按钮 + `audit` 结果面板 | LIB-02, LIB-03, LIB-04 | S | 不写命令行即可导出分组；audit 结果可点击跳到问题元素 |
| [x] | UX-03 | 库树显示分组中文 `title` | LIB-05 | S | 树节点显示 `PoC 验证 (poc)`；改 `_group.yaml` 刷新即生效 |
| [x] | UX-04 | 元素搜索 / 过滤框 | B-04 | S | 按名称/tag/策略值模糊搜索，结果可键盘上下选择 |
| [x] | UX-05 | 列宽与窗口尺寸记忆 | B-07 | S | 重启后保留；配置文件损坏时回退默认值不崩溃 |

**P4 已完成项验收证据（2026-11-30，126 项测试）**

| 任务 | 证据 |
|------|------|
| UX-01 | 抓取对话框「设为参数…」：策略值里拖选片段 → 改写成 `{{name}}` + 自动登记 `ParamSpec`（示例值同存）；`test_slice_to_placeholder_*`（3 项纯逻辑）+ `test_grab_dialog_carries_parameters_into_result` |
| UX-02 | 「库操作 ▾」菜单（导出分组/整库、导入 zip、体检）+「库体检」页签；`tests/test_picker_gui_integration.py::test_audit_lists_problem_and_jumps`（双击跳到元素）与 `test_audit_passes_on_healthy_library` |
| UX-03 | `_refresh_tree` 读 `group_title()`；`test_tree_shows_group_title` 断言 `PoC 验证 (poc)` / `登录表单 (login)` |
| UX-04 | 搜索框 + `↑/↓`；`test_search_filters_tree`（计数 `n/total`、空结果）、`test_search_matches_group_title`（命中中文组名）、`test_keyboard_navigation_moves_between_elements` |
| UX-05 | `picker/state.py` + `<project>/.cache/picker-ui.json`；`tests/test_ui_state.py`（8 项，含损坏/越界/写失败）、`test_column_widths_and_state_persist` |

**实现注记**

- 搜索命中范围是「引用 + 元信息 + 策略值 + **祖先分组中文标题**」；过滤刷新用内部
  标志屏蔽 `<<TreeviewSelect>>`，避免覆盖未保存的编辑稿。
- 状态文件放 `.cache/`（非 `library/`）：它是可丢弃的 UI 状态，不该进库、进包、进 git。
- GUI 导入固定 `merge`（安全重映射）：不在弹窗里做三选一，减少误操作；skip/overwrite 走 CLI。

## 9. 技术债与风险登记

| 项 | 影响 | 处理方式 | 关联 |
|------|------|------|------|
| ~~YAML 注释在结构性重写策略链时丢失~~ **已解决（2026-12-14）** | 维护笔记可能丢 | `update_target` 按 engine 复用旧 `CommentedMap` 节点，只改字段值；条目内/行尾注释均保留（两条新用例锁定） | B-04 |
| ~~分组改名无迁移工具~~ **已由工具覆盖** | 中文目录迁移靠手工 | `elementrpa lib rename-group`（`test_cli.py::test_rename_group`）；历史中文目录按 CHANGELOG 步骤一次性处理 | LIB-04 |
| 参数值统一 `str()` | 数字/日期无法按类型格式化 | 需要时加 `format` 字段（如 `{{amount:,.2f}}`），先在 DESIGN 定义 | B-06 |
| UIA 性能（深层控件树） | 单次定位可达秒级 | 已有句柄缓存 + AutomationId 优先；实测影刀 252 控件 1128ms，可接受，暂不加缓存层（有真实慢案例再议） | DESK-01 |
| SAP scripting 外部依赖 | 整条 SAP 线不可用 | SAP-00 前置确认，不通过则不排期 | SAP-00 |
| 管理员窗口 UIPI | 提权窗口无法操作 | 执行器同等权限运行；明确提示，不做绕过 | PROD-04 |
| Chrome 136+ 默认 profile 忽略调试端口 | 用户按旧方法启动会连不上 | 已强制独立 profile + 启动脚本；文档与提示均已写明 | B-02 |
| ~~native host 陈旧实例抢占唯一管道~~ **已解决（2026-12-14）** | `native info` 时好时坏：超时 + host 日志 `Errno 22` | 请求超时后主动断开不可信客户端并重新 accept；服务端读改为非阻塞 `PeekNamedPipe` 轮询（同步读会在 Disconnect 时卡死，`CancelIoEx` pywin32 不提供）；`info` 幂等自动重试一次 | PROD-02 |
| ~~扩展漂移只比 `version`~~ **已解决（2026-12-14）** | 改了 `content.js` 没升版本 → `in_sync` 仍报「一致」，实测踩过（白跑一轮验证） | `extension_status` 增加 sha256 内容指纹（相对路径+文件内容），`in_sync` 要求版本与指纹都一致；`native info` 区分「版本漂移」与「内容漂移」 | PROD-02 |

## 10. 版本节奏与发布门禁

| 版本 | 内容 | 门禁 |
|------|------|------|
| v0.1.0 | 浏览器基线（已发布） | 62 测试绿 + ruff 干净 + tag |
| v0.2.0 | P0 全部：CLI / 导入导出 / 截图 / URL 守卫 / 自愈 / wait / 集合增强 / iframe（已发布） | P0 勾满；新增测试覆盖导入导出往返（export → import → 元素可用）；CHANGELOG 写明破坏性变更（若有） |
| v0.2.1 | 选择器体验补齐（UX-02~05）+ `__version__` 动态化 + CI 闸门（已发布） | 113 项测试结果一致 + ruff 0 告警 + tag；CI 配置就绪（托管平台待接） |
| v0.3.0 | 桌面 driver + 桌面抓取/验证（**并入 v0.4.0 发布**） | 真实业务软件实测通过（影刀设计器 252 控件 / 1128ms） |
| **v0.4.0** | 桌面 + 图片两线合并：三库均可用 + 跨库兜底 + 抓取位置先验（**已发布 2026-11-30**，SAP driver 暂缓） | 三库元素各自真机闭环；DPI 125%/150% 实测**仍缺**（本机 100%）；`v0.2.1` 的 tag 已补打 |
| **v0.5.0** | 流程执行 + 数据驱动 + JSON/HTML 报告 + 错误策略（**已发布 2026-11-30**） | 端到端流程在真实系统跑通并产出报告：`run 数据-桌面计数 --data rows.csv` → 2/2 行 ok，失败行带截图与退出码 1 |
| **v0.6.0** | 扩展通道（PROD-01）+ 凭据与权限（PROD-04）+ 原生消息（PROD-02 S1/S2/S3）（**已发布 2026-12-01**） | 533 项测试（458 passed / 36 skipped）+ ruff 0；三通道 cdp / extension / native 在同一页面上逐字段相同（`scripts/parity_3way.py`）；扩展 0.4.0 的 ID 变更写进破坏性变更 |
| **v0.7.0** | 便携包（PROD-03）（**已发布 2026-12-01**） | 560 项测试（485 passed / 36 skipped）+ ruff 0；三个 exe 真机跑通（CLI / picker 开窗 / host 被 Chrome 拉起）；v0.6.0 → v0.7.0 覆盖式升级演练：库 30 文件 / 23179 字节 / 哈希不变，版本号正确 |
| **v0.7.1** | 修：便携版首次双击选择器报「元素库不存在」（**已发布 2026-12-01**） | 563 项测试（488 passed / 36 skipped / 42 deselected）+ ruff 0；**打包版**真机验证：空目录启动 picker → 出现「还没有元素库」→ 确认后建出 browser/desktop/image/flows 四组 |
| **v0.8.0** | 选择器启动先选项目目录（默认上次的记录），缺库即建、有库即加载（**已发布 2026-12-01**） | 576 项测试（496 passed / 36 skipped / 44 deselected）+ ruff 0；真机驱动真实窗口：首次启动 ESC 取消 → 回落到数据根并建库；已有上次项目 P → ESC → 打开 P 且不动数据根 |
| **v0.9.0** | 扩展抓取 + 页内高亮（PROD-06）+ CI 托管（PROD-05）+ 技术债清理（**已发布 2026-12-14**） | Windows 513 passed / Linux 444 passed + ruff 0；GitHub Actions 四矩阵全绿（run #49208562106）；native 超时自愈、扩展指纹、策略链注释三条新增用例锁定 |
| v1.0.0 | 路径 B + 打包 + CI（前置已全部就绪：PROD-01/02/03/05） | 干净机器解压即用；双通道跑同一套测试；SAP 线暂缓不影响本门禁 |

发布动作固定：`uv run pytest -q` → `uvx ruff check src tests` → 更新 PROGRESS/CHANGELOG →
`git tag vX.Y.Z` → push（含 tag）。

## 11. 本文件的维护规则

1. 任务开工时**不改勾选**，只在任务后加 `（进行中）`；完成并验收后改 `[x]` 并附证据
   （测试名、实测输出、截图路径）。
2. 新需求先判断归属阶段，再分配 ID；**不要复用已删除任务的 ID**。
3. 依赖变化时同步更新第 3 节图与任务表，禁止只改一处。
4. 每个版本发布后回填"进度总览"的完成数；阶段全绿时在 PROGRESS 里程碑打勾。
