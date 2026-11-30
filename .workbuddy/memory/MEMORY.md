# elementSelect 项目长期记忆

## 用户约定（红线）

1. **方案未经用户确认前，不写任何代码**——只做规划、分析、文档。
2. **所有项目文件存放于 `D:\projects\element-select`**，不外溢到其他目录。

## 项目状态速览

- 项目：通用桌面自动化（RPA 式），三库架构（浏览器 / 桌面 / 图片）+ 双轨定位。
- 底层：Playwright / pywinauto(UIA)+pywin32(SAP) / OpenCV+mss。
- 浏览器接管：路径 A（CDP，PoC）→ 路径 B（扩展桥，产品化），终态双通道。
- 元素库：`library/` 固定，分组目录强制 ASCII（中文在 `name` / `_group.yaml` `title`）；
  YAML 记录，支持路径字符串 / 对象链（`rpa.elements.…click()`）/ id 三种引用。
- 版本：git `master`，已发布 `v0.1.0`、`v0.2.0`、`v0.2.1`；origin 为 Gitee。
  不入库：`.venv/`、缓存、Chrome 调试 profile、临时截图、`reports/`。
- 当前 **v0.2.1 + DESK-01/02/03 + UX-01（未发布）**：v0.2.0 = 浏览器 P0 全部
  （CLI / 导入导出 + id 重映射 / 抓取截图 / URL 守卫 / 自愈 / wait·assert·scroll / 集合增强 /
  多标签 iframe）；v0.2.1 = UX-02~05 + `__version__` 动态化 + CI；DESK-01 = 桌面 UIA 只读 dump；
  DESK-02 = 5 个 UIA 引擎 + locate/count/read/click/input + **`RPA` 按 kind 路由** + 最小化语义；
  DESK-03 = 桌面抓取（倒计时点选 → Win32 定窗 → rect 最小面积取控件 → 候选 → 入库）；
  UX-01 = 抓取设参数。**171 项测试**（114 passed / 44 skipped / 13 deselected），ruff 0。
  **P4 已全部完成。**
- 环境：`.venv` = CPython **3.13.13**（`.python-version` 写 3.13）；**系统 `UV_PYTHON` 已删**；
  `UV_INDEX_URL`=阿里云 → 所有 uv 命令必须带 `--frozen`，否则会重写 `uv.lock` 源地址。
- CI：`.github/workflows/ci.yml`（ruff 0.17.6 固定）+ `scripts/ci.sh`；Gitee 个人仓库无托管
  CI，PROD-05 仅「配置就绪」。
- 权威文档：`ROADMAP.md`（**待办唯一权威**）、`PROGRESS.md`、`DESIGN.md`、`ARCHITECTURE.md`、
  `CHANGELOG.md`。
- 计划：**SAP 暂缓**（2026-11-30 决定）；**DESK-01 / 02 / 03 ✅**，下一步 DESK-04（桌面验证高亮）
  或 IMG-01（图片定位，与桌面零耦合）。首个桌面元素已入库：`desktop/shadowbot/指令搜索框`
  （`tgt_000012`，影刀左侧指令搜索框），count/read/input/click 真机闭环。
  **注意**：本会话注入点击无效（`mouse_event` / `SendInput` 都观测不到），倒计时点选需真人验证。
  影刀实测：**WPF 非 Electron**，设计器 252 控件 / 1128ms；`IconStudioButton` 一个 id 挂 **5 个**控件；
  `ElementFromPoint` 会被覆盖层欺骗（返回 `TaskBarView`）；最小化 `restore=True` 后 65 控件 / 345ms。
- 桌面抓取实现要点：窗口用 Win32 `WindowFromPoint`+`GetAncestor(GA_ROOT)`，控件用
  `_nodes_at`（rect 包含点 + 面积最小 + 更深优先）；候选顺序 id → id+类型 → name → 类型+类名 → path，
  匹配数就地计数、唯一才自动勾选；`picker/grab.py` 纯函数组装 YAML，`picker/desk_pick.py` 负责倒计时取点。
- 门面约定：`click/input/read/count` 接收 browser + desktop；`wait/assert_that/query/screenshot/scroll`
  仅浏览器，桌面目标抛 `UnsupportedAction`；桌面驱动按 `app` 选择器缓存复用。
- 日志：`memory/2026-11-30.md`（最新）、`memory/2026-11-29.md`。
