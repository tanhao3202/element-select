# elementSelect

> 通用的「元素化」桌面自动化框架（RPA 思路）：把浏览器、桌面软件、图像区域统一抽象成**可定位的目标**，
> 用同一套 API 完成点击、录入、读取与断言。

当前版本 **v0.9.0**：三库（浏览器 / 桌面 / 图片）+ 流程执行器 + **便携包** —— 打包成解压
即用的目录（`elementrpa.exe` / `elementrpa-picker.exe` / `elementrpa-native-host.exe`，
自带 Python 运行时）。浏览器支持 CDP / 扩展桥 / 原生消息三条通道。
浏览器无调试端口时由扩展通道完成抓取与高亮（PROD-06）；CI 在 GitHub Actions
四矩阵（py3.12/3.13 × ubuntu/windows）运行。SAP 线暂缓（等外部开关确认）。

**第一次用？先看 [上手教程](docs/GETTING_STARTED.md)。**

## 特性

- **三库一体**：`browser` / `desktop` / `image` 三类元素库，共用同一套 Target 模型与动作语义
- **定位策略链**：`role → text → label → placeholder → css → xpath → test_id`，逐级降级，首个命中生效
- **元素库**：YAML 单元素单文件、分组任意嵌套（目录名 ASCII）、重命名、mtime 热重载、`audit()` 体检
- **库资产化**：CLI 导入/导出（zip + manifest SHA256 + id 重映射），跨项目复用元素库
- **参数化定位**：策略值里写 `{{order_no}}`，运行时注入；支持多参数、默认值、XPath 引号安全
- **通配匹配**：`match: exact / contains / regex / glob`（text / label / placeholder / role）
- **集合操作**：`expect: many` + `query()` 惰性集合，`filter()` 先筛、`texts(scroll_collect)` 收全量、
  `mutation_safe` 反向遍历避免索引漂移
- **健壮性**：`url_pattern` 错页守卫（`ContextMismatch`）、CDP 断线自动重连一次、
  `wait` / `assert_that` / `scroll`、多标签 `switch_tab()`、嵌套 iframe `frame_path`
- **双通道浏览器**：`RPA(browser="auto"|"cdp"|"extension")` —— 有调试端口走 Playwright（能力全），
  没有就用扩展桥（`elementrpa bridge serve`，免调试端口、免改启动方式）；`rpa.transport` 与报告
  都标出实际通道，不支持的能力（坐标点击 / iframe / 集合 / 截图）**显式拒收**并给替代做法
- **对象式调用**：`rpa.elements.browser.poc.login.登录按钮.click()`
- **GUI 选择器**：库树浏览（显示分组中文标题）、属性与策略链编辑、页面高亮验证（2 秒自动消失）、
  浏览器 / 桌面抓取（候选策略自动勾选 + 选中片段设为参数 + 元素截图入库）、搜索过滤、
  库体检面板、窗口/列宽记忆；**无调试端口时自动改用扩展通道抓取/高亮**（PROD-06）
- **桌面 UIA 驱动**（v0.3.0）：`elementrpa desk windows / dump` 枚举窗口、导出控件树
  （`control_type / name / automation_id / rect`）；元素库里的桌面元素可 `rpa.click / input / read / count`，
  由 `target.kind` 自动路由。**桌面抓取**：3 秒倒计时点选 → Win32 定窗口 + 「rect 包含点、面积最小」
  取控件 → 候选策略带匹配数 → 入库（`app` 记窗口标题与进程名）。**桌面验证**：选中元素点
  「验证（编辑稿）」，屏幕上画 2 秒红框并报匹配数与命中策略（叠层鼠标穿透、不抢焦点）。
  实测影刀设计器 252 控件 / 1128ms
- **图片定位**（v0.4.0）：`mss` 抓屏 + OpenCV 模板匹配 + NMS 去重；`template` 引擎按
  DPI 缩放挑模板变体，支持 `grayscale` / `region` 相对区域 / `multi` 多命中；
  `elementrpa img match image/poc/指令搜索框` 返回 `rect` / `score` / 命中模板（未命中退出码 1）。
  门面 `rpa.count` / `rpa.click` 均可用于图片元素（点 rect 中心，物理→逻辑坐标换算）。
  **跨库兜底**：浏览器 / 桌面元素链尾写 `engine: image, ref: tgt_xxx`，语义定位全部超时后
  自动降级为像素定位（`Strategy.timeout` 独立预算，默认 2000ms）。
  **抓取**：点「抓取: 图片」→ 全屏拖拽框选 → 存 `tpl/<名称>_<缩放>.png` 并入库
  （`capture` 记 DPI 缩放 / 分辨率 / 主题；同名再抓默认追加变体；抓完可直接「验证（编辑稿）」）

## 快速开始

### 源码（开发）

环境：Python ≥ 3.11（开发用 3.13）+ [uv](https://docs.astral.sh/uv/) + 已安装的 Chrome。

```bash
# 1. 安装依赖（创建 .venv 并安装）
uv sync
uv run elementrpa --version

# 2. 起一个可被抓取/驱动的 Chrome（CDP 9222，独立 profile）
uv run elementrpa chrome

# 3. 打开元素选择器（抓取必须在第 2 步之后）
uv run elementrpa-picker --project .

# 4. 跑测试（无 Chrome 时集成用例自动跳过）
uv run pytest -q

# 5. 跑示例
uv run python examples/params_quickstart.py

# 6. 库管理（列表 / 体检 / 导出导入）
uv run elementrpa lib list
uv run elementrpa lib audit
uv run elementrpa lib export browser/poc/orders -o orders.zip
uv run elementrpa lib import orders.zip --group browser/shared/orders

# 7. 桌面 UIA（仅 Windows）
uv run elementrpa desk windows
uv run elementrpa desk dump -w 影刀 --max-depth 2

# 8. 图片定位（模板匹配当前屏幕）
uv run elementrpa img match image/poc/指令搜索框 --json
```

### 便携包（最终用户，v0.7.0 起）

解压后，在解压目录里跑：

```bash
elementrpa.exe setup        # 建库 + 部署扩展 + 注册 native host（一次即可）
elementrpa.exe chrome       # 起可调试的 Chrome
elementrpa-picker.exe       # 打开选择器
```

不需要装 Python。升级时只覆盖程序文件，`library/` 原地保留。

选择器启动时先让你**选项目目录**（默认停在上次用过的目录，记在
`%LOCALAPPDATA%\elementRPA\picker-last.json`）：该目录下没有 `library/` 就当场建一个空库，
有就加载。`--project "路径"` 可以跳过弹框直接进。


## 最小示例

元素记录（`library/browser/poc/orders/tgt_000007.yaml`）：

```yaml
id: tgt_000007
name: 订单行-编辑按钮
kind: browser
expect: one
params:
  - name: order_no
    label: 订单号
    example: SO-20261129-002
strategies:
  - engine: xpath
    value: "//tr[td[1][normalize-space()='{{order_no}}']]//button[normalize-space()='编辑']"
```

脚本：

```python
from elementrpa import RPA

with RPA(".") as rpa:                       # 自动加载 ./library
    rpa.goto("file:///.../dynamic_page.html")

    # 路径式引用 + 运行时参数
    rpa.click("browser/poc/orders/订单行-编辑按钮", params={"order_no": "SO-20261129-002"})
    print(rpa.read("browser/poc/orders/订单行-状态", params={"order_no": "SO-20261129-002"}))

    # 对象式引用（带动作的代理）
    rpa.elements.browser.poc.login.登录按钮.click()
    rpa.el("browser/poc/orders/订单行-编辑按钮").bind(order_no="SO-20261129-003").click()

    # 集合：先取列表，再循环（边删边遍历用 mutation_safe）
    rows = rpa.query("browser/poc/tasks/处理按钮")
    for handle in rows.iter(mutation_safe=True):
        rpa.click(handle)
```

## 目录结构

```
elementSelect/
├── src/elementrpa/
│   ├── core/        数据模型（Target / Strategy / ParamSpec）、错误体系、参数渲染
│   ├── library/     YAML 元素库加载器、索引、热重载、GroupView 对象视图
│   ├── drivers/     浏览器 driver（Playwright / CDP）、pick 注入脚本
│   ├── actions/     RPA 门面：click / input / read / query / wait / assert_that、ElementProxy
│   ├── picker/      Tkinter 元素选择器（GUI）
│   ├── cli.py       命令行：elementrpa lib list/tree/audit/export/import/rename-group
│   └── paths.py     项目根 ↔ library/ 路径约定
├── library/         元素库（本项目示例）：browser/poc/{login,tasks,orders}
├── examples/        端到端示例
├── tests/           单元 + 真实 Chrome 集成 + GUI 闭环（473 项）
├── docs/            架构、设计、待办（ROADMAP）、进度、变更说明
└── poc/             PoC 资产：测试页、动态页、iframe/虚拟列表页、调试启动脚本、演示脚本
```

## 文档

| 文档 | 内容 |
|------|------|
| [`docs/GETTING_STARTED.md`](docs/GETTING_STARTED.md) | **上手教程**：抓元素 → 引用 → 代码/流程执行，含排障 |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | 总体架构、底层选型、浏览器接管 A/B 路径、风险清单 |
| [`docs/DESIGN.md`](docs/DESIGN.md) | 三库 schema、Action 契约、参数化、元素库实现设计、GUI 设计、打包契约（§21） |
| [`docs/EXTENSION_INSTALL.md`](docs/EXTENSION_INSTALL.md) | 浏览器扩展的加载、升级与排障 |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | 决策记录、里程碑、当前状态（进度以它为准） |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | **待办清单**：任务 ID、依赖关系、验收标准、版本节奏 |
| [`docs/CHANGELOG.md`](docs/CHANGELOG.md) | 版本变更说明（v0.7.0：便携包；v0.6.0：扩展通道 + 凭据 + 原生消息；v0.5.0：流程执行器 + 数据驱动 + 报告） |

## 路线图

完整清单（含依赖、验收标准、版本门禁）见 [`docs/ROADMAP.md`](docs/ROADMAP.md)。

- [x] **v0.1.0** 浏览器：元素库 + 策略链 driver + 参数化 + 集合 + 对象 API
- [x] **v0.1.0** GUI 选择器：浏览 / 编辑 / 验证高亮 / 浏览器抓取
- [x] **v0.2.0** CLI 与库导出导入、抓取截图、`url_pattern` 守卫、断线自愈、`wait` / 集合增强 / iframe
- [x] **v0.2.1** 选择器体验补齐（搜索 / 体检面板 / 分组标题 / 布局记忆）+ `__version__` 动态化 + CI 闸门
- [x] **v0.3.0** 桌面 driver（pywinauto / UIA）：DESK-01 读取 / DESK-02 动作 / DESK-03 抓取 / DESK-04 验证高亮（随 v0.4.0 发布）
- [x] **v0.4.0** 图片 driver（mss + OpenCV）：IMG-01 定位 / IMG-02 动作 + 跨库兜底 / IMG-03 框选抓取（SAP driver 暂缓）
- [x] **v0.5.0** 流程执行器（RUN-01/05）+ 数据驱动（RUN-02）+ JSON/HTML 报告（RUN-03）+ 错误策略（RUN-04）
- [x] **路径 B 驱动**（PROD-01，未发版）`ExtensionBrowserDriver` + 生产桥 `/command` + `browser=` 路由 + `transport` 上报
- [ ] **v1.0.0** 路径 B 收尾（Native Messaging / 双通道回归）、打包分发、托管 CI

## 已知限制

- 桌面 driver 支持 `click / input / read / count`；`wait / assert_that / query / screenshot` 仍只由浏览器实现（桌面目标调用会抛 `UnsupportedAction`）。桌面验证高亮（DESK-04）已完成，但只在 100% 缩放实测，125%/150% 与双屏待验证
- 桌面抓取只能抓**当前屏幕上可见**的控件；被遮挡的控件按屏幕坐标取不到（本来就是「所见即所点」）
- 桌面元素暂不存截图（需要 mss 截屏裁剪，随 IMG-01 一起做），`audit` 不对桌面元素报截图缺失
- `css` / `xpath` 策略不支持 `match`；浏览器仅实现 XPath 1.0（无 `matches()`）
- `texts(scroll_collect=True)` 按文本去重，完全相同的行会合并
- 结构化重写策略链时，紧贴 `strategies:` 的 YAML 注释可能丢失（ruamel 限制），维护笔记建议写文件头部
- 导入 `overwrite` 仅支持同分组同 id；跨分组同 id 请用 `merge`
- 操作管理员权限窗口需要执行器具备同等权限（Windows UIPI）

## 测试

```bash
uv run pytest -q        # 473 项（424 passed / 49 skipped：无 CDP、影刀未开、无显示）
uvx ruff check src tests examples
bash scripts/ci.sh      # 本地完整闸门：frozen 同步 + ruff + pytest，与 CI 同一套命令
```

集成测试依赖 `poc/browser_poc/start_chrome_debug.bat` 启动的调试 Chrome（127.0.0.1:9222）。
