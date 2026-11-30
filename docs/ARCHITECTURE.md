# elementSelect RPA — 架构方案

> 通用桌面自动化（RPA 式前端界面操作）——浏览器 / 桌面软件 / SAP 的统一操作层
> 状态：方案已定，浏览器路径 A（CDP 调试端口）PoC 验证中
> 所有项目文件统一存放于本目录 `D:\projects\element-select`

## 1. 总体架构：三库 + 双轨定位

核心原则：**操作语义与定位方式解耦**。三种「元素库」本质是三类**定位元数据的持久化存储**，操作层只面向统一目标抽象。

```
┌─────────────────────────────────────────────────────┐
│ Action 语义层: click / input / wait / assert        │
│    （目标 Target 可为元素库元素或图片库图片）         │
├─────────────────────────────────────────────────────┤
│ 统一 Locator 抽象（多态 schema）                     │
│    定位策略链: 元素定位优先 → 图片定位兜底            │
├──────────────┬──────────────┬───────────────────────┤
│ 浏览器元素库  │ 桌面元素库    │ 图片库                │
│ role/text/   │ AutomationId │ 模板图 + 阈值          │
│ CSS/XPath    │ 控件树路径    │ + DPI 元数据          │
├──────────────┼──────────────┼───────────────────────┤
│ Playwright   │ pywinauto    │ OpenCV + mss          │
│ (CDP/BiDi)   │ (UIA) +      │ 模板匹配 + PaddleOCR  │
│              │ pywin32(SAP) │                       │
├──────────────┼──────────────┼───────────────────────┤
│ 浏览器页面    │ 桌面软件     │ 屏幕像素               │
│ Chromium/    │ Win32/WPF/   │ DPI 缩放 / 多屏        │
│ Edge/Fiori   │ SAP GUI      │                       │
└──────────────┴──────────────┴───────────────────────┘
```

## 2. 三库底层选型

| 库 | 首选底层 | 机制 | 备选 |
|------|------|------|------|
| 浏览器元素库 | `playwright` | CDP / WebDriver BiDi，selector 引擎 + 自动等待 | Selenium 4、DrissionPage |
| 桌面元素库 | `pywinauto`（`backend="uia"`） | Windows UI Automation API（comtypes 调 COM），读控件树 / AutomationId / Name | `uiautomation`、FlaUI |
| 图片库 | `opencv-python`（`cv2.matchTemplate`）+ `mss` | 模板匹配 TM_CCOEFF_NORMED + 阈值；文字定位补 PaddleOCR | pyautogui |
| 操作执行层（共用） | `pyautogui` / `pynput` | 鼠标点击、键盘录入；中文录入走剪贴板 + Ctrl+V | pydirectinput（DirectInput 场景） |

### SAP 特别说明（重要）

- **SAP GUI（桌面客户端）**：UIA 对自绘控件几乎无能为力。走 `pywin32`（win32com）调
  **SAP GUI Scripting API**（`session.findById("wnd[0]/usr/...")`）。
  前提：服务器侧开启 `sapgui/user_scripting` 参数（需 BASIS 配合）——**第一天就确认**。
- **Web 版 SAP（Fiori/UI5）**：归入浏览器元素库，Playwright 正常覆盖。

## 3. 关键设计

1. **Locator 多态抽象**：库存 JSON schema + 截图缩略图；上层 `click(target)` / `input(target, text)`
   由解析层路由到对应驱动，流程编排不感知底层差异。
2. **定位策略链**：每个 target 存一条链（如 `AutomationId → Name → 图片兜底`），失败自动降级 +
   重试。「选元素或选图片」不是二选一，而是链式降级。
3. **三库必须配套抓取器**：浏览器侧 Playwright codegen、桌面侧 UIA Inspector（inspect.exe /
   FlauInspect）、图片侧框选截图。抓取器工作量约占项目 40%。

## 4. 浏览器接管：路径 A / B 决策

| 维度 | A：CDP 调试端口 | B：扩展桥（Chrome 扩展 + Native Messaging） |
|------|------|------|
| 复用 Playwright | ✅ 全能力（选择器/自动等待） | ❌ 需自定义指令协议 |
| 用户浏览器免重启 | ❌ 需带参数启动 | ✅ 装扩展即生效 |
| attach 用户日常 profile | ❌ 必须独立 user-data-dir | ✅ 原 profile 内 |
| 分发 | 改快捷方式（侵入式） | Chrome 商店 / 企业策略静默推送 |

- **Chrome 扩展无法打开 `--remote-debugging-port`**（沙箱无监听端口权限；CDP socket 在主进程
  启动早期创建，扩展加载晚于该时机）。B 路径通信方向必须反转：**扩展主动连出去**（Native
  Messaging / WebSocket → 本机 Python 服务），content script 执行 DOM 操作，必要时
  `chrome.debugger.attach`（会显示"正在调试此浏览器"提示条）。
- **当前决策**：路径 A 先行 PoC 验证（`poc/browser_poc/`）→ 产品化阶段切换 B，最终形态为
  **混合双通道**：扩展探测本机调试端口，开着则转发 CDP 通道（享受 Playwright），否则走
  content script 通道（保底可用）。
- **B 路径指令集草案**：`list_tabs / find / click / input / read_text / scroll / wait_for / eval`
  （约 8~10 个原语）。
- 排除方案：DLL 注入式 attach（不稳定、杀软误报、违反安全模型）。

## 5. 已知风险清单

- **Chrome 136+（CVE-2025-5419 修复）**：默认用户数据目录下 `--remote-debugging-port` 被忽略，
  必须配独立 `--user-data-dir`。工程化：安装时改写桌面快捷方式指向调试 profile。
- **DPI 缩放**：Windows 125%/150% 下 mss 截物理像素、鼠标坐标为逻辑像素，需换算；图片模板
  必须记录采集时 DPI。
- **Electron / Chromium 系桌面应用**：默认不暴露 UIA 树，需 `--force-renderer-accessibility`。
- **中文录入**：SendInput 支持差，剪贴板 + Ctrl+V。
- **UIA 性能**：控件树深时遍历可达秒级，缓存窗口句柄、AutomationId 优先。
- **UIPI**：普通权限进程无法操作管理员窗口，执行器需同等权限。

## 6. 目录规划（演进中）

```
elementSelect/
├── docs/               # 架构与进度文档
├── poc/
│   ├── browser_poc/    # 路径 A PoC（进行中）
│   ├── desktop_poc/    # 桌面元素库 PoC（待开始）
│   └── sap_poc/        # SAP Scripting PoC（待开始）
├── pyproject.toml
└── src/                # 正式实现（PoC 通过后搭建）
```
