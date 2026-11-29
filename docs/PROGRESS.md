# elementSelect RPA — 进度与决策记录

## 决策记录

| 日期 | 决策 | 理由 |
|------|------|------|
| 2026-11-29 | 整体架构定为「三库 + 双轨定位」：浏览器元素库 / 桌面元素库 / 图片库，操作层统一 | 业界成熟 RPA 通用模式（UiPath / 影刀同构），Python 生态可完整支撑 |
| 2026-11-29 | 三库底层：Playwright / pywinauto(UIA)+pywin32(SAP) / OpenCV+mss | 见 ARCHITECTURE.md §2 |
| 2026-11-29 | SAP 桌面客户端走 SAP GUI Scripting（COM），不走 UIA | UIA 对 SAP 自绘控件无效；前提是服务器开 `sapgui/user_scripting`（待确认） |
| 2026-11-29 | 浏览器接管：**先路径 A（CDP 调试端口）验证，产品化改路径 B（扩展桥），终态混合双通道** | A 可复用 Playwright 全能力、10 分钟出 PoC；B 解决免重启 / 免独立 profile / 商店分发 |
| 2026-11-29 | 所有项目文件存放于 `D:\Project\elementSelect` | 用户约定 |
| 2026-11-29 | **方案未确认前不写代码，先完善规划** | 用户指令（流程红线） |
| 2026-11-29 | 元素库：分组完全自定义（kind 之外层级自由嵌套）、元素可重命名并按新名调用、库可导出导入跨项目复用（zip + id 重映射） | 用户需求；「组织与定位解耦」——定位信息在记录内部字段，不依赖目录名 |
| 2026-11-29 | 元素记录格式定为 **YAML**（注释即维护笔记）；库固定存于**项目根 `library/`** 文件夹；导入导出走**标准化 CLI/API 唯一通道**，禁止手工拷贝目录（audit 检出结构漂移） | 用户需求；ruamel.yaml round-trip 保注释；pydantic 加载期校验兜底缩进 / 布尔陷阱 |
| 2026-11-29 | 新增 **GUI 元素选择器（ElementPicker）**：库树浏览 + 元素 CRUD + 三种抓取 + 验证高亮（匹配数提示） | 用户需求；M5 里程碑具体化（DESIGN.md §10） |
| 2026-11-29 | 高亮实现定为 **ctypes + Win32 分层透明窗**（零依赖，~60 行）；GUI 框架定为 **Tkinter**（标准库，零依赖）；PySide6 不再引入 | 用户确认：高亮与 GUI 框架是两个独立问题；选择器是开发期工具，界面朴素可接受 |
| 2026-11-29 | 浏览器验证高亮改为 **2 秒后自动消失**（`HIGHLIGHT_MS=2000` + `hide_highlight()`；连续验证取消旧定时器） | 用户要求：不要一直高亮 |
| 2026-11-29 | **存储路径强制 ASCII**（分组目录 `[A-Za-z0-9][A-Za-z0-9._-]*`，中文留在元素 `name` / `_group.yaml` `title`）；**新增对象式访问** `lib.browser.purchase.login.用户名输入框` 与 `rpa.elements.<...>.click()`（GroupView + ElementProxy） | 用户要求：路径不用中文 + 用 `元素库.分组名.元素名` 调用 |
| 2026-11-29 | 新增**集合型元素**支持：信封 `expect: one\|many`；`query()` 惰性集合 API（nth 重解析防 stale、mutation_safe 循环、scroll_collect 虚拟滚动）；验证语义按 expect 区分歧义 | 用户需求：多相似元素先取列表再循环操作（DESIGN.md §5.1） |
| 2026-11-29 | 新增**参数化元素**：`params` 声明 + 策略值 `{{name}}` 占位符，resolve 前渲染；`MissingParam` 错误；`match: exact/contains/regex/glob` 匹配模式；GUI 参数试值区 | 用户需求：属性值按规律变化时如何传值再识别（DESIGN.md §5.2） |
| 2026-11-29 | 参数化补充：**多参数**同时传入（缺失一次报全）；**XPath 引号安全**（占位符连同引号整体替换，含引号值走 `concat()`）；通配符适用矩阵（css/xpath 不支持 `match`，浏览器仅 XPath 1.0 无 `matches()`） | 用户追问：多参数怎么办 / 是否支持通配符查找 |
| 2026-11-30 | **建立 git 仓库并完成首次提交**（基线 v0.1.0）；`.gitignore` 排除 `.venv/`、`__pycache__`、`.cache/`、`.ruff_cache/`、Chrome 调试 profile、临时截图（`poc/*.png|*.bmp`） | 用户要求保存进度 |
| 2026-11-30 | 推送 Gitee 并**以合并方式**接入远端初始 README（未 force push）；本地分支改名 `master` 对齐远端默认分支 | 用户指定远端地址；远端已有 Initial commit，避免覆盖 |
| 2026-11-30 | **README 替换为项目说明**（中英双版）：特性、快速开始、最小示例、目录结构、文档索引、路线图、已知限制 | Gitee 模板文案无实际信息 |
| 2026-11-30 | **待办清单固化为 `docs/ROADMAP.md`**：任务 ID + 勾选框 + 依赖图 + 验收标准 + 版本门禁；待办以 ROADMAP 为准，PROGRESS 只记已完成与决策 | 口头清单无法追踪依赖，也无法判断"做完" |

## 里程碑

- [x] **M0 方案设计**：三库架构 + 底层选型 + A/B 路径分析（2026-11-29）
- [x] **M1 浏览器路径 A PoC**：Playwright attach 已开 Chrome → 点击 / 录入验证
  （**2026-11-29 通过，6/6 checks**，Chrome 158.0.8127.37）
  - [x] PoC 代码：`poc/browser_poc/`（start_chrome_debug.bat / verify_attach.py / test_page.html）
  - [x] 运行验证通过，验收记录见 `poc/browser_poc/RESULT.md`
- [ ] **M2 桌面元素库 PoC**：pywinauto 读真实业务软件（WPF/Win32）控件并操作
- [ ] **M3 SAP PoC**：确认 scripting 开关 + win32com 拿到 session
- [ ] **M4 内核实现**：统一 Locator 抽象 + 三 driver + Action 语义层
  - [x] **浏览器部分（2026-11-29 完成）**：`core`（models / errors / result）+
        `ElementLibrary`（YAML 扫描 + 三级索引 + mtime 热重载 + rename 保注释 + audit）+
        `BrowserDriver`（策略链 role→text→label→css→xpath + click / input / read /
        query + `mutation_safe` 反向遍历）+ `RPA` 门面；**18 项测试全绿**（含 6 项真实
        Chrome 集成测试），ruff 0 告警
  - [x] **参数化定位（2026-11-29）**：`params` 声明 + `{{name}}` 占位符在 resolve 前渲染；
        `MissingParam` 报缺失参数（多参数一次报全）；`match: exact/contains/regex/glob`；
        **XPath 引号安全**（值含引号自动改引号类型 / `concat()`）；示例库 `订单列表`
        （tgt_000007 参数化按钮 / tgt_000009 双参数 / tgt_000010 通配符）；
        `tests/test_render.py` + `tests/test_params_integration.py`（11 项真实页面验证）
  - [ ] desktop driver（pywinauto）
  - [ ] image driver（OpenCV）
  - [ ] 编译缓存 `.cache/library.bin`（性能优化项，见 DESIGN.md §9.3）
- [ ] **M5 GUI 元素选择器（ElementPicker）**
  - [x] **v1 界面 + 结构化编辑器（2026-11-29）**：Tkinter 三栏界面（库树 / 详情 / YAML）；
        浏览库、查看详情、删除、新建分组；**属性结构化编辑**（名称 / expect / tags /
        aliases 表单）+ **策略链可视化编辑**（添加 / 编辑 / 上移 / 下移 / 移除，双击行编辑）；
        **「验证（编辑稿）」**——改完属性/策略不用先保存即可实时试匹配（页面高亮 + 匹配数 +
        命中策略 + 耗时）；「应用并保存」走 `update_target`（round-trip，头部注释保留）；
        `ScreenHighlighter` 叠层高亮；入口 `elementrpa-picker`；**25 项测试全绿**
  - [x] **浏览器抓取模式（2026-11-29）**：注入 pick 脚本（hover 描边 → 点击选中 →
        Esc/60s 超时）→ 自动生成 7 类候选策略（role 精确/子串、label、placeholder、
        test_id、text、css#id、css 结构、xpath）并逐条实时计算匹配数 → 候选对话框
        **自动勾选唯一命中的（匹配=1），多命中不勾** → 填名称/expect/分组 → 入库
        （`create_target` 自动分配 id、写 `tgt_NNNNNN.yaml`、capture 记录 Chrome 版本与
        采集时间）。pick 走后台线程独立 CDP 连接，界面不冻结。**30 项测试全绿**
        （含真实 pick 脚本模拟点击验证 + 候选生成真实页面验证）
  - [ ] 抓取模式：桌面 UIA ElementFromPoint
  - [ ] 抓取模式：图片框选屏幕区域
  - [x] **参数试值区（2026-11-29）**：详情面板按 `params` 声明生成输入框（占位符未声明时
        也显示并标「保存时自动登记」），填值后【验证（编辑稿）】按真实替换试匹配，
        状态栏报「匹配 N 个 · 命中策略 · 参数 N 个 · 耗时」；保存时自动补 ParamSpec
- [ ] **M6 路径 B 扩展桥**（Native Messaging + content script 指令协议）

## 当前状态（2026-11-29）

- **开发环境已就绪**：
  - 虚拟环境：`D:\Project\elementSelect\.venv`（CPython 3.13.14，uv 创建）
  - 依赖已安装（`uv sync`）：playwright 1.65.2 / pydantic 2.14.4 / ruamel.yaml 0.19.1 /
    typer 0.29.3 / pytest 9.2.0（dev）；锁文件 `uv.lock` 已生成
  - 注意：playwright 仅装 Python 包（用系统 Chrome 走 CDP，无需 `playwright install`
    下载浏览器）
- 文档体系（四份，职责不重叠）：
  - `docs/ARCHITECTURE.md` — 总体架构、底层选型、A/B 路径、风险清单
  - `docs/DESIGN.md` — 三库 YAML schema、Action 接口、参数化、缓存层、GUI 设计
  - `docs/ROADMAP.md` — **待办唯一权威**：任务 ID、依赖图、验收标准、版本门禁
  - `docs/PROGRESS.md` — 本文档（决策记录 + 已完成状态）
  - `docs/CHANGELOG.md` — 迭代变更说明
- **M1 已完成**：浏览器路径 A PoC 6/6 通过（Chrome 158 实测，独立 profile 启动，
  CDP attach + role/label 定位 + 集合 count/nth 全部可用），验收记录
  `poc/browser_poc/RESULT.md`。
- **内核浏览器部分已完成**：`src/elementrpa/`（core / library / drivers/browser /
  actions）以 hatchling 安装为 editable 包；示例库 `library/browser/poc/`（4 元素）；
  `examples/browser_quickstart.py` 端到端跑通（role 首策略命中 53.6ms，反向遍历 5 行归零）；
  `tests/` 18 项全绿。
- **ElementPicker v1 已完成**：`elementrpa-picker --project <root>` 启动 Tkinter 三栏界面
  （1180×760）；库树三色分组展开、元素详情与策略链表格、YAML 源码编辑保存（校验+保注释）、
  重命名/删除/新建分组、验证元素（页面绿色描边 + 状态栏匹配数与命中策略）。
  实测：`验证通过: 匹配 1 个 · 命中策略 #0 (role) · 50ms`。
- **浏览器抓取模式已完成**：pick 脚本（hover 描边 / 点击拦截 / Esc 取消）+ 7 类候选策略
  实时匹配数 + 自动勾选唯一命中 + 入库（自动 id / capture / url_pattern）。
- **参数化元素已完成**：`params` + `{{name}}` 占位符 + `MissingParam` + `match` 四种模式，
  支持多参数与 XPath 引号安全；GUI 参数试值区（每个参数一行）可即时验证。
  实测：`匹配 1 个 · 命中策略 #0 (xpath) · 参数 1 个 · 52ms`；
  `examples/params_quickstart.py` 按订单号循环处理 3 行全部成功。
- **存储与访问形态（2026-11-29）**：
  - 目录全 ASCII：`library/browser/poc/{login,tasks,orders}/tgt_*.yaml`（中文标题写
    `_group.yaml` 的 `title`），加载期校验，违规目录直接报错并给出改法
  - 对象访问：`lib.browser.poc.login.用户名输入框`（Target）/
    `rpa.elements.browser.poc.login.用户名输入框.click()`（ElementProxy，含
    `input/read/query/bind`）；名称含 `-` 用 `group["名称"]`
- **测试总计 62 项全绿**（单元 + 真实 Chrome 集成 + GUI 闭环），ruff 0 告警。
- **变更说明**：`docs/CHANGELOG.md`（2026-11-29 迭代：参数化 / 高亮 2s / ASCII 路径 /
  对象访问，含破坏性变更迁移步骤与文件级清单）。
- **版本管理**：git 仓库（默认分支 **`master`**，与 Gitee 远端一致）；基线提交 `03325c5`
  （tag `v0.1.0`）；已推送至 `https://gitee.com/tanhao3202/element-select.git`
  （远端 master = `091efe4`，含 Gitee 初始 README 的合并且未强制推送）。
  `.venv/`、缓存、Chrome 调试 profile、临时截图不入库。

## 下一步

待办与依赖以 **`docs/ROADMAP.md`** 为准，此处只列当前起手顺序：

1. **v0.2.0（P0）**：`LIB-01` CLI 骨架 → `LIB-02/04` 导出与运维命令 → `LIB-03` 导入；
   并行 `BR-01`（URL 守卫）、`CAP-01`（抓取截图）
2. **v0.3.0**：`DESK-01/02` 桌面 driver；同时发出 `SAP-00` scripting 开关确认
3. **v0.4.0**：`IMG-01/02/03` 图片库 + 三库策略链贯通
4. 编译缓存（`.cache/library.bin`）为性能项，不阻塞版本，见 DESIGN.md §9.3
