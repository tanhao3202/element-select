# elementSelect 项目长期记忆

## 用户约定（红线）

1. **方案未经用户确认前，不写任何代码**——只做规划、分析、文档。
2. **所有项目文件存放于 `D:\Project\elementSelect`**，不外溢到其他目录。

## 项目状态速览

- 项目：通用桌面自动化（RPA 式），三库架构（浏览器 / 桌面 / 图片元素库）+ 双轨定位。
- 底层：Playwright / pywinauto(UIA)+pywin32(SAP) / OpenCV+mss。
- 浏览器接管：路径 A（CDP 端口，PoC 用）→ 路径 B（扩展桥，产品化），终态混合双通道。
- 权威文档：`docs/ARCHITECTURE.md`、`docs/DESIGN.md`、`docs/PROGRESS.md`（进度以 PROGRESS 为准）。
- 详细日志见 `memory/2026-11-29.md`。
