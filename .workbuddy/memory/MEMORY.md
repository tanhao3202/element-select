# elementSelect 项目长期记忆

## 用户约定（红线）

1. **方案未经用户确认前，不写任何代码**——只做规划、分析、文档。
2. **所有项目文件存放于 `D:\Project\elementSelect`**，不外溢到其他目录。

## 项目状态速览

- 项目：通用桌面自动化（RPA 式），三库架构（浏览器 / 桌面 / 图片元素库）+ 双轨定位。
- 底层：Playwright / pywinauto(UIA)+pywin32(SAP) / OpenCV+mss。
- 浏览器接管：路径 A（CDP 端口，PoC 用）→ 路径 B（扩展桥，产品化），终态混合双通道。
- 元素库：`library/` 固定位置，**分组目录强制 ASCII**（中文放元素 `name` / `_group.yaml` `title`），
  元素记录 YAML，引用支持路径字符串 / 对象属性链（`lib.browser.poc.login.登录按钮`）/
  `rpa.elements.…click()` / id。
- 版本管理：git（`master` 分支），已发布 `v0.1.0`、`v0.2.0`；远程
  `origin = https://gitee.com/tanhao3202/element-select.git`（已推送）。`.venv/`、缓存、
  Chrome 调试 profile、临时截图不入库。
- 当前版本：**v0.2.0**（P0 完成：CLI `elementrpa lib …`、导入导出 + id 重映射、抓取截图、
  `url_pattern` 守卫、断线自愈、`wait/assert_that/scroll`、集合增强、多标签/iframe）；
  **113 项测试全绿**。v0.2.x 未发布增量：选择器 P4 体验项 UX-02~05（搜索过滤 / 库操作菜单 +
  体检页签 / 分组中文标题 / 窗口列宽记忆，状态存 `<project>/.cache/picker-ui.json`）。
  下一步 v0.3.0：桌面 driver（DESK-01/02）+ SAP-00 开关确认。
- 权威文档：`docs/ARCHITECTURE.md`、`docs/DESIGN.md`、`docs/ROADMAP.md`（**待办唯一权威**：
  任务 ID + 依赖 + 验收标准 + 版本门禁）、`docs/PROGRESS.md`（已完成与决策）、
  `docs/CHANGELOG.md`（迭代变更说明）。
- 当前版本节奏：v0.1.0 已发布（浏览器基线）→ v0.2.0 CLI/导入导出/截图/URL 守卫/自愈 →
  v0.3.0 桌面 → v0.4.0 图片 + 三库贯通 → v0.5.0 流程执行 → v1.0.0 路径 B。
- 详细日志见 `memory/2026-11-30.md`（最新）、`memory/2026-11-29.md`。
