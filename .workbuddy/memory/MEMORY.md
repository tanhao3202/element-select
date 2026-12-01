# elementSelect 项目长期记忆

## 用户约定（红线）

1. **方案未经用户确认前，不写任何代码**——只做规划、分析、文档。
2. 仓库分发在两台机器上，**路径不同**：A 机 `D:\projects\element-select`（`.venv` 3.13.13）、
   B 机 `D:\Project\elementSelect`（3.13.14）。都以打开的那个工作区为准，不要跨目录找文件。
   `.workbuddy/memory/` 本身入库（两台机器共用），所以记忆里的绝对路径可能属于另一台。

## 项目状态速览

- 项目：通用桌面自动化（RPA 式），三库架构（浏览器 / 桌面 / 图片）+ 双轨定位。
- 底层：Playwright / pywinauto(UIA)+pywin32(SAP) / OpenCV+mss。
- 浏览器接管：路径 A（CDP，PoC）→ 路径 B（扩展桥，产品化），终态双通道。
- 元素库：`library/` 固定，分组目录强制 ASCII（中文在 `name` / `_group.yaml` `title`）；
  YAML 记录，支持路径字符串 / 对象链（`rpa.elements.…click()`）/ id 三种引用。
- 版本：git `master`，tag 有 `v0.1.0` / `v0.2.0` / `v0.2.1` / `v0.4.0` / `v0.5.0`；
  **v0.6.0 已发布（2026-12-01，tag `v0.6.0` = `d3770be`：扩展通道 PROD-01 + 凭据 PROD-04
  + 原生消息 PROD-02 S1/S2/S3）**。远端 **SSH**：`git@gitee.com:tanhao3202/element-select.git`
  （2026-12-01 本机实测可推，旧记忆里"本机仍是 HTTPS"已过期）。
  CLI 有 `--version`（Typer 需 `is_eager=True`，否则无子命令时报 Missing command）。
  不入库：`.venv/`、缓存、Chrome 调试 profile、临时截图、`reports/`。
- 当前 **v0.2.1 + DESK-01~04 + IMG-01/02/03 + UX-01（未发布）**：v0.2.0 = 浏览器 P0 全部
  （CLI / 导入导出 + id 重映射 / 抓取截图 / URL 守卫 / 自愈 / wait·assert·scroll / 集合增强 /
  多标签 iframe）；v0.2.1 = UX-02~05 + `__version__` 动态化 + CI；DESK-01 = 桌面 UIA 只读 dump；
  DESK-02 = 5 个 UIA 引擎 + locate/count/read/click/input + **`RPA` 按 kind 路由** + 最小化语义；
  DESK-03 = 桌面抓取（倒计时点选 → Win32 定窗 → rect 最小面积取控件 → 候选 → 入库）；
  DESK-04 = 桌面验证高亮（穿透/不抢焦点/DPI）；IMG-01 = 图片定位（`template` 引擎 + mss 抓屏 +
  OpenCV 匹配 + NMS + `img match` CLI）；IMG-02 = 图片 click + 链尾跨库兜底（`Strategy.timeout`
  独立预算 + 物理→逻辑坐标换算）；IMG-03 = 图片抓取（全屏框选 → `tpl/<名>_<缩放>.png` +
  capture 环境 + 同名追加变体，图片库闭环）；UX-01 = 抓取设参数。
  **280 项测试**（206 passed / 35 skipped / 39 deselected），ruff 0。**P4 已全部完成。**
- 环境：**本工作区 `.venv` 实测 CPython 3.13.13**（另一台机器是 3.13.14）。
  **系统 `UV_PYTHON` 已删**；`UV_INDEX_URL`=阿里云 → uv 命令必须带 `--frozen`，否则会重写 `uv.lock` 源地址。
- 进度（2026-12-01 08:35 本机实跑复核）：**473 项** = 398 passed / 36 skipped（无 CDP、影刀未开）/
  39 deselected（gui/desktop/screen）；`ruff` 0；本地闸门 `bash scripts/ci.sh`（`--basetemp=.cache/pt`）。
  P1 三库 7/10（SAP 暂缓）、P2 执行层 5/5、**P3 产品化 2/5（PROD-01 + PROD-04）**、P4 5/5。
  P2 新增：`core/runner.py`（流程）、`core/report.py`（JSON/HTML）、数据驱动（CSV/xlsx）、
  `elementrpa run`、`cred set/list/rm`（DPAPI + `{{creds.name}}` + UIPI）。
  **PROD-01 已实现**（2026-11-30，未发版）：`extension/bridge.py`（`/poll` `/result` `/page/*`
  + `/info` + `/command`）、`extension/client.py`、`drivers/extension.py`（799 行，12 方法 + 能力拒收）、
  `core/urls.py`、`RPA(browser="auto"|"cdp"|"extension")` + `rpa.transport`、`ActionResult.transport`
  → 报告「通道」列、CLI `bridge serve/info`；扩展 manifest **0.3.0**（`host_permissions` 扩到
  `http(s)://*/*`，**升级需在 chrome://extensions 重新加载并重新授权**）。
- CI：`.github/workflows/ci.yml`（ruff 0.17.6 固定）+ `scripts/ci.sh`；Gitee 个人仓库无托管
  CI，PROD-05 仅「配置就绪」。
- 权威文档：`ROADMAP.md`（**待办唯一权威**）、`PROGRESS.md`、`DESIGN.md`、`ARCHITECTURE.md`、
  `CHANGELOG.md`。
- 计划：**SAP 暂缓**（2026-11-30 决定）；DESK/IMG/P2/P4 均完成，PROD-01 + PROD-04 已完成未发版。
  **下一步 PROD-02**（Native Messaging + 双通道探测；同一套 integration 用例两通道各跑一遍）→
  PROD-03 打包（PyInstaller onedir + `poc/browser_ext` 迁 `extension/` + 安装引导）→ PROD-05 托管 CI。
  已定案不再回头：v1 `goto` **不加** `navigate`（`open_tab` 新开 tab）；`assert_that(visible)`
  用 `getClientRects().length > 0` 近似并标注。
  **端口坑**：PoC `poc/browser_ext/serve.py` 与生产桥默认同为 `127.0.0.1:8765` / `dev-poc`，
  先起 PoC 桥会让 `bridge info` 报「/info 返回 404」并误诊成「桥没起」——排障先看是谁占了端口。
  首个桌面元素已入库：`desktop/shadowbot/指令搜索框`
  （`tgt_000012`，影刀左侧指令搜索框），count/read/input/click 真机闭环。
  **注意**：注入点击**是有效的**（IMG-02 实测：点图片元素后 UIA 焦点落在输入框）；
  旧记录「`mouse_event` 观测不到」的结论作废——`GetAsyncKeyState` 不是可靠观测手段。
  影刀实测：**WPF 非 Electron**，设计器 252 控件 / 1128ms；`IconStudioButton` 一个 id 挂 **5 个**控件；
  `ElementFromPoint` 会被覆盖层欺骗（返回 `TaskBarView`）；最小化 `restore=True` 后 65 控件 / 345ms。
- 桌面抓取实现要点：窗口用 Win32 `WindowFromPoint`+`GetAncestor(GA_ROOT)`，控件用
  `_nodes_at`（rect 包含点 + 面积最小 + 更深优先）；候选顺序 id → id+类型 → name → 类型+类名 → path，
  匹配数就地计数、唯一才自动勾选；`picker/grab.py` 纯函数组装 YAML，`picker/desk_pick.py` 负责倒计时取点。
- 门面约定：`click/input/read/count` 接收 browser + desktop；图片目标支持 `count` / `click`
  （`input/read` 抛 `UnsupportedAction`）；链尾 `image` 策略是跨库兜底（只对 click/count 生效）；`wait/assert_that/query/screenshot/scroll`
  仅浏览器；桌面驱动按 `app` 选择器缓存复用，图片驱动按元素所在分组目录缓存。
- 图片实现要点：`template` 引擎（库内匹配，value 带 templates/grayscale/region/multi/hint）与
  `image` 引擎（跨库引用 ref）**语义分离**；模板按 `scale` 挑变体（不缩放模板）；坐标一律物理像素；
  抓屏前判 `GetForegroundWindow()==0`（锁屏会返回全黑帧，黑模板与黑屏满分假命中）。
  **抓取位置是搜索先验**：`capture.rect` + `hint:true`（默认）只在抓取矩形外扩窗口内匹配，
  别处命中一律丢弃写进 `last_note`（实测弱模板在无关处可拿 0.978，抓取处仅 0.42）；
  未命中画橙色框在 `capture.rect`。抓取截图发生在选择器仍隐藏时（`pick_rect(snapshot=)`）。
- **坑**：`_draft_target()` 曾只用控件字段重建 Target，丢掉 `capture`/`app`/`context` →
  图片验证失去抓取矩形、桌面验证报「缺少 window_title / window_re」；现已改为以存盘目标为底。
- 工具坑：bash heredoc 写 Python 源码会把 `\n` 变成 `/n`，且可能重复追加 → 多行源码一律用
  Write 工具；`uv add` 必须 `env -u UV_INDEX_URL`（否则 uv.lock 写阿里云地址）。
- **装包必须指定国内源**：本机 `UV_INDEX_URL` 已不在环境里 → `uv sync` 直连 pypi.org 拉 45MB
  opencv 要 8 分钟且反复被 SIGTERM；`uv pip install --index-url https://mirrors.aliyun.com/pypi/simple/`
  **2.5 秒**装完（腾讯/清华同样可用）。并行跑两个 uv 会抢 venv 锁 → 必须串行。
- 日志：`memory/2026-12-01.md`（最新）、`memory/2026-11-30.md`、`memory/2026-11-29.md`。
