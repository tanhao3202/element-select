# 变更说明

## 未发布 · 2026-12-14 — 桌面通配匹配（contains / regex / glob）

接上一条「桌面 match 显式拒收」：文本类 UIA 引擎现在**真正支持** `match`，
语义与浏览器 text/role 引擎一致（DESIGN §5.2）。

| 引擎 | exact | contains | regex | glob |
|---|---|---|---|---|
| `uia_automation_id` / `uia_name` / `uia_class_name` / `uia_control_type` | ✅（默认） | ✅ | ✅ | ✅ |
| `uia_path` | ❌（结构定位无模糊语义，保持拒收） | | | |

- `Strategy.match` 作用于该策略的**全部**条件键（dict 值 AND 组合时统一生效）——
  与浏览器 `role` 引擎的 `match` 挂在策略上的行为对齐
- glob 用 `core.urls.glob_to_regex`（与浏览器同源，`*` 任意段 / `?` 单字符）
- 非法 regex 报 `ActionFailed: invalid regex pattern …`（与浏览器同一报错风格）

**真机验证**（影刀首页，67 控件）：`automation_id contains "Invite"` 命中邀请按钮、
`name regex "运.+"` 命中运行按钮、`automation_id glob "Invite*"` 命中并 `rpa.count`=1、
`rpa.click` 闭环成功。

## 未发布 · 2026-12-14 — 桌面 match 显式拒收（不再静默忽略）

**背景**：通配匹配只覆盖浏览器通道（role/text/label/placeholder 的
exact/contains/regex/glob）；桌面 UIA 引擎是精确相等比较。此前给桌面元素写
`match: contains` 会被静默忽略、按精确匹配执行——与「css/xpath 拒收并给替代
建议」的行为不一致。

| 变更 | 说明 |
|---|---|
| `_filter` 拒收 match | 桌面策略带 `match` 时抛 `UnsupportedAction`（覆盖 locate / locate_first / count / read / input / build_candidates 全部定位路径），提示去掉 match 或改用浏览器通道 |
| 吞错修复 | `locate_first` / `read` 的「逐策略容忍」原来用裸 `except Exception`，连拒收错误一起吞；现在 `ElementRPAError` 穿透，只有 UIA 暂态错误才跳下一条策略 |

**真机验证**：影刀窗口上 `locate_first` 带 `match: contains` 的策略 → 显式报
`desktop 元素不支持 match：… → 去掉 match 字段；模糊匹配请抓浏览器元素`。

## v0.9.0 · 2026-12-14 — 扩展抓取 + CI 托管 + 技术债清理

**主题**：PROD-06 扩展抓取/页内高亮正式发版；PROD-05 GitHub Actions
四矩阵 CI 接通；三项技术债（native 陈旧 host、扩展指纹、策略链注释）清理。

### 1. 技术债清理：native 自愈 / 扩展指纹 / 策略链注释

| 变更 | 说明 |
|---|---|
| native 管道超时自愈 | 请求超时后主动断开不可信客户端（陈旧 host 占管道不回应），`_serve` 重新 accept；`info` 幂等命令自动重试一次。服务端读改为非阻塞 `PeekNamedPipe` 轮询——同步 `ReadFile` 会让 `DisconnectNamedPipe` 卡死，pywin32 也没有 `CancelIoEx` |
| 双管道交替 accept | 断连重连时客户端按 into → out 顺序打开，原先顺序 await 会互相卡死；改为两个实例交替非阻塞 poll |
| 扩展内容指纹 | `extension_status` 新增 sha256 指纹（相对路径 + 内容），`in_sync` 要求版本与指纹都一致；`native info` 区分「版本漂移」与「版本相同但内容有改动」 |
| 策略链注释保留 | `update_target` 重写 `strategies` 时按 engine 复用旧 `CommentedMap` 节点，条目注释与行尾注释不再丢失 |
| 技术债清账 | ROADMAP §9：YAML 注释、分组改名（已由 `lib rename-group` 覆盖）、native 陈旧 host、扩展漂移四项关闭；UIA 性能实测可接受，参数格式化仍待 DESIGN 定义 |

**验证**：Windows 513 passed / Linux 444 passed，ruff 0 告警。

### 2. CI 托管（PROD-05）

**主题**：仓库镜像到 GitHub（`tanhao3202/element-select`），push 自动触发
`.github/workflows/ci.yml`：ruff 0.17.6 + pytest，py3.12/3.13 × ubuntu/windows。

| 变更 | 说明 |
|---|---|
| 非 Windows 可导入 | `native/install.py` 的 `winreg`、`native/pipe.py` 的 `win32file/win32pipe` 改为条件导入；写操作抛新增的 `NativeUnavailable`（带修复提示），`native info` 只读路径降级返回空 |
| 测试平台化 | DPAPI（`test_credentials` / `test_creds_flow`）、完整性级别（`test_privilege`）、命名管道（`test_native_pipe` / `test_native_host`）加 Windows-only skip；`chrome --help` 断言改为检查 `registered_commands` 与回调签名 |
| 修复 Thread 子类 | 测试辅助 `_Poller` 的 `self._stop` 覆盖了 `threading.Thread._stop()`，新版 CPython 在 join/析构时调用会报 `TypeError: 'Event' object is not callable`；统一改名 `_stop_event` |
| 失败可诊断 | 新增 `scripts/ci_annotate.py`：把 junit 的失败用例转成 check-run 注解（公开仓库匿名可读），junit 仍作为 artifact 上传 |

**验收**：GitHub Actions run #49204138436 —— lint + 四个测试矩阵全部通过。

### 3. 扩展抓取 + 页内高亮（PROD-06）

**范围**：路线图 PROD-06 的 T1~T4 + T6（T5 改为 Python 共享实现，T7 剩真机验收）。
**主题**：让 picker 在**没有调试端口的日常 Chrome** 里也能抓元素、画高亮验证。
**契约**：`DESIGN.md §19.12`（实现要点、为什么不放 JS）。

**验证**：`536 passed / 49 skipped`（共 585 项），`ruff` 0 告警；新增 10 项用例，
其中 3 项是**真 Chromium + 真扩展**（overlay 真的出现在 DOM、pick 超时可取消、候选计数正确）。

#### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|--------------|
| A | `content.js` 新增 `pick_element`（页内 overlay + 捕获阶段点击 + Esc/超时） | 新功能 | 否 |
| B | `content.js` 新增 `highlight`（视口坐标画 2 秒框） | 新功能 | 否 |
| C | `ExtensionBrowserDriver.pick_element() / highlight() / current_url` 落地，两条拒收提示下架 | 新功能 | 否 |
| D | 候选推导抽成 `core/candidates.py`，CDP 与扩展共用一份 | 重构 | 否（对外行为一致） |
| E | picker：CDP 不通时自动改用扩展通道；验证/抓取按通道分支 | 新功能 | 否 |
| F | `BrowserDriver.current_url` 属性（与扩展驱动同名，picker 不再摸 `page`） | 新功能 | 否 |
| G | 拾取/验证**跟随活动标签页**（`follow_active_tab`），不再被旧 `goto` 钉住的 tab 劫持 | 修 bug | 否 |
| G | 拾取/验证**跟随活动标签页**（`follow_active_tab`），不再被旧 `goto` 钉住的 tab 劫持 | 修 bug | 否 |

#### 2. 行为说明

- **抓取**：日常 Chrome（无 9222）里点「抓取: 浏览器」→ 页面出现红框跟随鼠标 →
  点击目标元素 → 生成候选 → 入库并可立即执行。Esc 取消，60 秒超时。
- **高亮验证**：扩展通道用页内绿框代替 Playwright 的 `locator.highlight()`，
  2 秒后自消失；状态栏仍报「匹配 N 个 · 命中策略 #i (engine) · Xms」。
- **候选一致性**：两条通道的候选**推导完全相同**（同一份 Python 代码），差异只在计数引擎。
- **仍未支持**（扩展通道）：iframe 内元素、元素截图、`query()` 集合、右键/双击、文本断言。

#### 3. 真机验收（2026-12-01 23:40）

日常 Chrome（**无调试端口**，扩展 v0.5.0）上跑通 **10/10**：通道选择 / goto / 定位 / 高亮出现与消失 /
点击 / 中文输入 / 候选排序 / **完整抓取→候选** / 拾取取消。

顺带修两处：`/page/*` 加 `Cache-Control: no-store`（改了测试页不生效）；测试页加 `?autoclick=` 钩子
（派发带坐标的 `MouseEvent`，用于无人值守验证抓取）。

#### 4. 变更文件

| 文件 | 说明 |
|------|------|
| `extension/content.js` | `startPick()` / `pickDescribe()` / `highlight()` + 两个命令分支 |
| `src/elementrpa/core/candidates.py` | **新增**：`propose_candidates` / `rank_candidates` / 三张角色表 |
| `src/elementrpa/drivers/browser.py` | `build_candidates` 改为调用共享推导；新增 `current_url` |
| `src/elementrpa/drivers/extension.py` | `pick_element` / `highlight` / `build_candidates` / `current_url`；版本读取容错 |
| `src/elementrpa/picker/app.py` | `_open_browser_driver` 通道选择、`_validate` 分支、抓取线程另建驱动、来源标注 |
| `tests/test_extension_driver.py` | +6：pick 返回/取消、highlight、候选计数与排序 |
| `tests/test_extension_integration.py` | +3：真机 overlay、pick 超时、真页候选 |
| `tests/test_picker_gui_integration.py` | +1：CDP 不通自动回退扩展通道 |

## v0.8.0 · 2026-12-01 — 选择器启动先选项目目录，没库就建

**主题**：把「打开哪个库」从隐式改成显式。以前靠 `--project` 或"程序所在目录"猜，
现在启动就问，并且默认停在上次用过的项目上。

启动流程（`elementrpa-picker`）：

```
上次的项目（<app_dir>\picker-last.json）
    ↓  作为目录框的初始位置
选择项目目录   ──取消──>  用默认目录照常打开
    ↓  确认
<目录>\library 存在？
    ├─ 没有 → 新建空库（browser / desktop / image / flows）→ 状态栏提示「新建空元素库」
    └─ 有   → 加载，状态栏显示「已加载 N 个元素」
```

| 变更 | 说明 |
|---|---|
| 启动即选目录 | 双开时先弹目录框，`--project` 给了就跳过（脚本/测试用） |
| 默认上次的项目 | 新增 `<app_dir>\picker-last.json`：`%LOCALAPPDATA%\elementRPA\` 下，**不在项目里**——"上次是哪个项目"必须在知道项目之前读出来 |
| 没库就建 | 目录是用户自己选的，"没有库"等价于"新项目"，直接建库，不再像 v0.7.1 那样多问一句 |
| 取消不报错 | 取消目录框 = 用默认目录打开，避免"点了取消什么都没发生" |
| 选到 `library` 本身也认 | 少一层 `library/library` 的常见误操作 |
| 路径真的错才报错 | 父目录不存在 → 报「项目目录不存在」，不建任何东西（那是打错路径的信号） |
| 状态栏区分两种结果 | 「新建空元素库（browser, …）」vs「已加载 N 个元素」，空树不再让人怀疑库丢了 |

- `paths.app_dir()`：用户级状态目录（`ELEMENTRPA_HOME` → `%LOCALAPPDATA%\elementRPA` → `~/.elementrpa`），**故意不跟随** `data_root()`——便携包被移动或复制后仍记得上次的项目
- `picker/state.py`：`load_last_project` / `save_last_project`（损坏、被删、不可写一律静默降级）
- `picker/__main__.py`：`initial_project()`（`--project` → 上次 → 数据根）与 `ask_project()`（取消回落到默认）
- `picker/app.py`：`_open_project` 自动建库并记住项目；`_offer_create_library`（v0.7.1 的询问框）随之删除
- 测试：`tests/test_picker_startup.py`（8 项，无 Tk）+ `tests/test_picker_first_run.py`（5 项，gui）

**真机验证**（`.cache/picker_flow_probe.py`，驱动真实窗口）：A 首次启动 → 目录框出现 → ESC → 回落到数据根并建库、记住该目录；B 已有上次项目 P → ESC → 打开 P（数据根未被建库），并再次记住 P。

## v0.7.1 · 2026-12-01 — 修：便携版首次双击选择器报「元素库不存在」

**真实反馈**（v0.7.0 用户操作）：解压后再双击 `elementrpa-picker.exe`，弹出

```
打开元素库失败
library root does not exist: D:\projects\myrpa01\library
  → create it and add browser/ desktop/ image/ groups (or run: elementrpa lib --help)
```

三个问题叠在一起，都不是"用户操作错了"：

| # | 问题 | 修法 |
|---|---|---|
| A | 随包 `使用说明.txt` 把「双击选择器」写成**第 1 步**，`setup` 是第 2 步 —— 照着说明做必然撞墙 | 顺序改成 `setup` → 加载扩展 → 打开选择器；并写明"先双击了也会被问是否当场建库" |
| B | 选择器只会弹错误框，不会自救 | `_open_project` 在库不存在时询问"现在创建一个空的吗？"，选「是」就地建出 `browser / desktop / image / flows` 并继续加载；**项目目录本身不存在**时只报错不建（那是路径打错的信号） |
| C | 报错文案指向 `elementrpa lib --help` —— 它只打印帮助，不会建目录，照做还是打不开 | 改为 `elementrpa setup`（便携版：先跑一次 `elementrpa.exe setup`） |

- `library/library.py`：新增 `SKELETON_DIRS` 与 `create_skeleton(root)`（幂等，返回新建的目录名）；`cli setup` 改为复用它，不再各写一份建目录循环
- `tests/test_picker_first_run.py`（gui）：选「是」建库并加载、选「否」一个目录都不建、项目目录不存在时只报错
- `tests/test_library.py`：覆盖 `create_skeleton` 幂等性与新文案

v0.7.0 → v0.7.1 是覆盖升级，`library/` 与 `reports/` 不受影响。

## v0.7.0 · 2026-12-01（发布摘要）

**主题**：从"源码可用"到"解压可用"。第一个带便携包的版本。

| 范围 | 内容 |
|---|---|
| **便携包（PROD-03）** | PyInstaller onedir 三入口（CLI / 元素选择器 / native host），336 MB（playwright driver 112 MB）。**不带浏览器**——用机器上已有的 Chrome |
| 路径契约 | `bundle_root()`（`_internal/`，只读资源）与 `data_root()`（exe 目录，用户数据）分开，升级只替换程序文件，`library/` 原地保留 |
| 新命令 | `elementrpa chrome`（独立 profile 起可调试 Chrome，替代打包后不存在的 bat）；`elementrpa setup`（建库 + 部署扩展 + 注册 host） |
| 修复 | `RPA` / `run` / picker 三处用 `Path.cwd()` 定位库，打包后双击启动会找错目录 |

**破坏性变更**：无。源码用法完全不变（源码下的数据根仍是 cwd）；已装用户只要不覆盖
`library/`，升级无感。

**已知限制**（都是浏览器侧的安全设计，不是本项目的缺陷）：

- 扩展仍需在 `chrome://extensions` **手动加载一次**：Chrome 137+ 从品牌版删除了
  `--load-extension`，而该页面是特权 WebUI，程序无法代劳。
- 调试端口必须用**独立 profile**：Chrome 136+ 拒绝在默认 profile 上开
  `--remote-debugging-port`，所以"让你日常用的 Chrome 静默带调试端口"这条路已不存在。
- **干净机器解压即用未做第三方环境验证**：本机装有 Python，只能证明产物自带运行时可用，
  不能证明在完全没有开发环境的 Win10/11 上也能跑。

**验收**：560 项测试（485 passed / 36 skipped / 39 deselected）+ ruff 0；三个 exe 真机
跑通；v0.6.0 → v0.7.0 覆盖升级演练后库文件数量、体积与内容哈希均未变，且版本号正确。

## v0.7.0 · 2026-12-01 — PROD-03：PyInstaller 便携包（onedir）

**范围**：把项目打成可解压直用的目录，**不带浏览器、不带 Chromium**。浏览器用用户
机器上已有的 Chrome，`elementrpa chrome` 负责以可调试方式启动它。契约见 DESIGN §21。

| # | 变更 | 说明 |
|---|------|------|
| A | `paths.py` 分出两个根 | `bundle_root()`（冻结时 `_internal/`，放只读资源）与 `data_root()`（exe 所在目录，放 `library/`）；`ELEMENTRPA_HOME` 可覆盖后者 |
| B | 库定位改走数据根 | `RPA.__init__` / `run` / picker 三处不再用 `Path.cwd()` —— 双击快捷方式时 cwd 不可预测，打包版会把库定位到错误目录 |
| C | `elementrpa chrome` | 用独立 profile 启动 Chrome 并开 CDP 端口，替代打包后不存在的 `start_chrome_debug.bat`。Chrome 136+ 不允许默认 profile 开调试端口，这条命令解决的就是它 |
| D | `elementrpa setup` | 首次安装一条命令：建 `library/{browser,desktop,image,flows}` + 部署扩展 + 注册 native host，最后打印"只能在浏览器里手动完成"的那一步 |
| E | `packaging/` | `elementrpa.spec`（三入口 + playwright driver + 扩展随包）、`build.py`（清理/构建/重命名/自检/生成使用说明）、`entry/` 三个入口脚本 |
| F | 产物自带 `使用说明.txt` | 三步开始用 + 目录说明 + 升级注意事项，避免用户第一眼看到 `library root does not exist` |
| G | **升级后版本号读旧版（修复）** | 覆盖式升级会残留旧的 `element_select_rpa-0.6.0.dist-info`，`importlib.metadata` 可能命中它，导致 0.7.0 报成 0.6.0。改为优先读 `_internal/elementrpa/_version.txt`（定名文件，就地覆盖）。**升级演练发现，单元测试覆盖不到** |

**产物**：`elementrpa.exe`（CLI）、`elementrpa-picker.exe`（GUI）、`elementrpa-native-host.exe`
（native host，隐藏控制台）+ `_internal/` + `使用说明.txt`，共 336 MB（playwright driver 112 MB）。

**三个打包陷阱**（DESIGN §21.3 有完整说明，改 spec 前必读）：

1. 入口脚本名与包同名会遮蔽包 → CLI 构建为 `elementrpa-cli.exe`，构建后重命名。
2. `EXE(pyz, a.scripts, ...)` 让三个 EXE 都跑第一个入口（picker 会打印 Typer 的 Missing command）。
3. 按名筛脚本会丢掉 `pyi_rth_*` runtime hooks → GUI 失去 `TCL_LIBRARY`，报 `Can't find a usable init.tcl`。

**真机验收**：`--version` → 0.7.0；picker 窗口正常打开；杀掉 host 后 Chrome 按新
manifest 拉起打包的 host，`native info` 报「扩展在线」；`chrome --port 9334` 端口就绪；
`setup` 建出库骨架并注册。

**升级演练**（v0.6.0 → v0.7.0，覆盖式解压）：`library/` 30 个文件 / 23179 字节 / 标记
元素哈希全部不变。演练**暴露了一个真 bug** —— 残留的旧 dist-info 会让 `--version`
读成旧版本（见变更 G）；修完后在同一个"新旧 dist-info 并存"的最坏状态下重演，
版本正确变为 0.7.0，库依旧不变。

测试 **560 项 = 485 passed / 36 skipped / 39 deselected**，ruff 0。

## v0.6.0 · 2026-12-01 — 扩展本体迁到 `extension/`

**范围**：目录整理，为 PROD-03 打包铺路。**没有**改扩展行为、没有改版本号（仍是 0.4.0）。

| # | 变更 | 说明 |
|---|------|------|
| A | `poc/browser_ext/{manifest,background,content,config}` → **`extension/`** | 用 `git mv` 迁移，历史连续；`extension/` 现在就是可加载的扩展本体 |
| B | `poc/browser_ext/` 保留 `bridge.py` / `serve.py` / `run_poc.py` / `RESULT.md` | 这些是 PoC 的 Python 工具，不是扩展的一部分 |
| C | `install.py::extension_source_dir` | `extension/` 为正式位置；`poc/browser_ext` 仅作旧分支兼容兜底；错误消息只提 `extension/` |
| D | 文案与路径同步 | `cli.py` / `client.py` / `drivers/extension.py` 的提示、`serve.py` 与 `run_poc.py` 的复制源、5 个测试的 `EXT` 常量、`scripts/parity_3way.py` |

**为什么现在迁**：DESIGN 从 §19 起就写着「扩展目录最终是 `extension/`」，但代码一直读
`poc/browser_ext`——提示文案里"打包后为 `extension/`"这种括号越攒越多。PROD-03 要打包，
再迁就得同时改打包脚本和代码，不如先把目录定死，打包只处理"把 `extension/` 塞进产物"。

**验证**：458 passed / 36 skipped / 39 deselected，`ruff` 0；`elementrpa native install`
从 `extension/` 部署到安装目录（`extension_source_dir()` 实测返回仓库根 `extension`）；
`scripts/parity_3way.py` 复跑，三通道仍逐字段相同（locate：cdp 0.14s / extension 0.81s / native 0.02s）。

## v0.6.0 · 2026-12-01（发布摘要）

P3 产品化的两块（PROD-01 扩展通道、PROD-04 凭据与权限）加上 PROD-02 Native Messaging 三步
（S1/S2/S3）一并发布。浏览器侧至此有 **CDP / native / HTTP 三条可互换通道**：
有调试端口走 Playwright，没端口走扩展，扩展还能选择不要端口的 native 通道。
**533 项测试**（458 passed / 36 skipped 无 CDP / 39 deselected），`ruff` 0，`scripts/ci.sh` 全绿。

| 范围 | 内容 |
|------|------|
| 扩展通道（PROD-01） | `ExtensionBrowserDriver`（12 方法 + 能力拒收，不支持的能力显式 `UnsupportedAction` 而非静默降级）；生产桥 `/info` `/command`；`RPA(browser="auto"\|"cdp"\|"extension")` 路由；`ActionResult.transport` 进报告「通道」列 |
| 凭据与权限（PROD-04） | DPAPI **整文件加密**的凭据库（名字与值都进密文）+ 流程里 `{{creds.name}}` + `cred set/list/rm` + 操作管理员窗口前的 UIPI 完整性检查 |
| 原生消息（PROD-02 S1） | 4 字节长度帧 codec + 两条**半双工**命名管道 + host（Chrome 拉起，纯透传）+ `native install/uninstall/info`，注册全在 HKCU 不需要管理员 |
| 原生消息（PROD-02 S2） | `NativeMessagingClient`（与 HTTP 客户端同接口）+ `browser="native"` + `transport="native"`；`auto` = CDP(0.3s) → native(1s) → HTTP(1s)，回落写 `RPA.notes` |
| 原生消息（PROD-02 S3） | 三通道一致性（8 项确定性用例 + `scripts/parity_3way.py` 真机逐字段比对）+ 三条故障用例（没注册 / ID 不符 / host 崩溃，另加"活着但沉默"对照） |
| 扩展部署 | 加载目录与版本库解耦：`%LOCALAPPDATA%\elementRPA\extension` 由 `native install` 部署，部署时校验 `key`→ID 并报告版本漂移（DESIGN §20.11） |
| 排障与工程化 | 端口归属契约（§18.7）：第二个桥直接 WinError 10048，不再静默双绑；`ci.sh` 的 basetemp 改为每次唯一目录（固定名会让 pytest 在启动时 rmtree 失败，误报 200 个 setup 错误） |
| **破坏性变更** | 扩展升到 **0.4.0**：manifest 加了固定 `key`，**ID 从"按路径派生"改为"按 key 派生"**（`mbccbedmfmfagdkjkchgndkokmkdcfdf`）。已装用户必须**移除后重新加载**，只点「重新加载」ID 不会变，host 的 `allowed_origins` 会对不上。加载目录也从 `poc/browser_ext` 改为安装目录 |
| 未包含 | PROD-03 打包分发、PROD-05 托管 CI、SAP-00~02（需 BASIS 开服务器端 scripting） |

## v0.6.0 · 2026-12-01 — PROD-02 S3：三通道一致性 + 故障用例

**范围**：把 PROD-02 的验收补齐（DESIGN §20.6）。不改传输、不改驱动、不加原语。

| # | 交付 | 说明 |
|---|------|------|
| A | `tests/test_transport_consistency.py`（8 项，默认跑） | **传输层一致性**：一个脚本化 DOM，前面同时挂真 HTTP 桥与真命名管道，native 与 extension 两个驱动逐字段比较 |
| B | `tests/test_native_faults.py`（4 项） | 三条故障 + 一条对照：没注册 host、扩展 ID 不符、host 中途崩溃、host 活着但沉默 |
| C | `scripts/parity_3way.py` | **定位实现一致性**：真机起一个 Chromium（同时开调试端口与扩展），cdp / extension / native 三条通道访问同一个 URL |

**为什么拆两层**：两层的变量不同。传输层只有一个变量（通道本身），共用同一个驱动与同一份
content script，所以能确定性断言并进 CI；跨通道则是三种定位实现（Playwright / content script）
之间的比较，必须真浏览器，且 `extension` 与 `native` 共用一个 SW，`pinnedTabId` 会互相踩，只能串行。

**故障用例的关键判断**：

- **扩展 ID 不符只能静态守卫**——Chrome 的 `Access to the specified native messaging host is
  forbidden` 只在 Chrome 把 port 交给扩展那一刻报给**扩展**，驱动永远收不到；
- **"host 崩溃"必须有对照**——它与"host 活着但不回话"在传输层是同一个 `PipeTimeout`，
  只靠 `server.connected` 区分；没有对照，那条用例可能只是因为超时不够才通过。

**真机结果（Chromium + 扩展 0.4.0 + 已注册 host）**：

| 通道 | engine | idx | matched | 点击前 | 点击后 | locate |
|------|--------|-----|---------|--------|--------|--------|
| cdp | css | 0 | 1 | 0 | 1 | 0.12s |
| extension | css | 0 | 1 | 0 | 1 | 0.65s |
| native | css | 0 | 1 | 0 | 1 | **0.02s** |

三者逐字段相同。`native` 比 `extension` 快约 30 倍——没有"桥 + 120ms 轮询"这一层，
正好印证 §20.1 的动机。

## v0.6.0 · 2026-12-01 — PROD-02 S2：`NativeMessagingClient` + `browser="native"`

**范围**：把驱动接到 native 通道上（DESIGN.md §20.2 / §20.5）。**没有**改扩展、没有改指令协议、
没有删 HTTP 桥——三通道并存，`auto` 按契约顺序探测。

| # | 变更 | 说明 |
|---|------|------|
| A | `native/client.py::NativeMessagingClient` | 与 `ExtensionBridgeClient` 同接口（`info` / `is_alive` / `send`）；懒起 `PipeServer`，`close()` 只释放自己的管道 |
| B | `drivers/extension.py` | 新增 `BridgeClient` Protocol（三方法）；`transport` 变构造参数，`ActionResult.transport` 改读实例值（同一类服务两种通道） |
| C | `actions/api.py` | `BROWSER_MODES` 加 `native`；`auto` = CDP(0.3s) → **native(1s)** → HTTP(1s)；回落写 `RPA.notes` 供事后解释"为什么慢 1s" |
| D | `core/runner.py` | 报告「通道」列白名单加 `native`（`goto` / `wait` 这类无 `ActionResult` 的步骤也要能标通道） |
| E | 测试 +12 | 三种失败语义（没 host / host 沉默 / 命令中途 host 死）、`PipeBusy`、transport 透传、门面路由与报错文案 |

**三种失败必须分清**（native 排障的全部难度所在）：

| 现象 | 抛出 | 判据 |
|------|------|------|
| host 一直没连上 | `ContextGone` | `wait_for_client` 超时，消息给 `native install` / `chrome://extensions` / `native info` |
| host 在、扩展沉默 | `BridgeTimeout` | `PipeTimeout` 且管道仍连着 |
| 命令中途 host 死了 | `ContextGone` | `PipeTimeout` 且管道已断——修法完全不同 |

**真机验收（真 Chrome 158 + 扩展 0.4.0，全程未起 HTTP 桥）**：

```
transport=native version=0.4.0
attached in 0.24s
goto -> {'url': 'https://example.com', 'id': '717682459', 'active': True}
locate -> engine=css idx=0 matched=6
read -> '该域名仅用于文档示例，无需获得许可…'
click -> action=click matched=1 transport=native
```

`attached in 0.24s` 说明 host 是常驻的（不是每次重连），1s 探测预算绰绰有余。

**两处测试修复（环境相关，不是回归）**：

- `test_cli_native` 桩掉 `PipeServer`：本机 Chrome 真开着时，真实 host 会抢先连上测试里的管道，
  把 `info` 的退出码从 1 变成 0；
- `test_extension_driver` 的两个 `auto` 用例 patch `_native_driver`：否则会真的探测 native
  （又多 1s，还依赖本机 host 状态）。

**兼容性**：CDP 可用时 `auto` 行为不变；CDP 不可用时最多多花 1s 探测 native。Python API 无破坏性变化。

## v0.6.0 · 2026-12-01 — 扩展部署到固定目录 + `native info` 漂移检测

**范围**：修掉「重启 Chrome 后扩展消失」的真机故障，并把「手工复制扩展」收进 `native install`。
**没有**改指令协议、没有改扩展本体（仍是 0.4.0）、没有动 HTTP 桥。

| # | 变更 | 说明 |
|---|------|------|
| A | `native/install.py`：`extension_install_dir` / `extension_source_dir` / `deploy_extension` | 部署到 `%LOCALAPPDATA%\elementRPA\extension`；跳过 `*.py` `*.md` `__pycache__` `_metadata`；部署后**重新校验 `key` 派生 ID == `EXTENSION_ID`**，不一致直接报错 |
| B | `status()` 新增 `extension` 段 | `installed_dir` / `installed` / `version` / `source_version` / `in_sync` |
| C | `elementrpa native install` | 先部署扩展再写注册；打印扩展目录与文件数；提示改为「加载安装目录（不要选 `poc/browser_ext`）」 |
| D | `elementrpa native info` | 多打一行「扩展目录：…（v0.4.0，与源一致 / 源已到 vY → 重新 install）」 |
| E | 测试 +6 | 部署白名单 / 幂等升级 / `key` 不一致报错 / 漂移检测 / 未部署 / 源目录可定位；`test_cli_native` 改为桩掉管道（本机 Chrome 真开着时会被真实 host 抢先连上，退出码从 1 变 0） |

**故障成因（详情见 `DESIGN.md §20.11`）**：用户在 Chrome 里加载的是 `poc/browser_ext`，
而 manifest 后来从「无 `key`」改成「有 `key`、版本 0.3.0 → 0.4.0」。于是同一 `path` 上留下两条
`UNPACKED` 记录——`bcmilmfl…`（路径派生 id）与 `mbccbed…`（`key` 派生 id）。Chrome 启动时
加载前者发现登记 id 与 manifest id 不符 → 丢弃；后者路径已被占用 → 也丢弃。两个都没了，
而幽灵条目在 `chrome://extensions` 里看不见、点不到「移除」。

**验证**：全量 **433 passed / 36 skipped / 39 deselected（508 项）**，`ruff` 0。
真机：`native install` → 从安装目录加载 → 重启 Chrome → `native info` 输出
「扩展目录：…（v0.4.0，与源一致）」+「扩展：在线，版本 0.4.0」。

**兼容性（需要动作）**：之前按旧文档加载 `poc/browser_ext` 的机器，要改成加载
`%LOCALAPPDATA%\elementRPA\extension`（先跑一次 `elementrpa native install` 生成）。
Python API 无变化。

## v0.6.0 · 2026-12-01 — PROD-02 S1：native messaging host 骨架

**范围**：`DESIGN.md §20` 的第一步。让扩展与 Python 之间多一条**不需要端口**的通道：
Chrome 拉起 host 进程 → host 连驱动的命名管道 → 帧透传。
**没有**改驱动、没有改指令协议、没有删 HTTP 桥（三通道共存，§20.1）。

| # | 变更 | 说明 |
|---|------|------|
| A | `native/frames.py` | 4 字节长度 + JSON 帧；1 MiB 上限；截断/空帧/非对象 → `FrameError` |
| B | `native/pipe.py` | 驱动 ↔ host 的两条半双工命名管道；`FILE_FLAG_FIRST_PIPE_INSTANCE` 拒绝第二个驱动 |
| C | `native/host.py` + 入口 `elementrpa-native-host` | 由 Chrome 拉起；stdout 只写帧，日志进 `%LOCALAPPDATA%\elementRPA\native\host.log` |
| D | `native/install.py` + `elementrpa native install/uninstall/info` | manifest 与注册表都写在 HKCU（**不需要管理员**）；`info` 会真起一次管道与 host 握手 |
| E | 扩展 **0.4.0** | `key` 固定 ID `mbccbedm…`、新增 `nativeMessaging`、`background.js` 挂 native 通道 |

**验证**：全量 **427 passed / 36 skipped / 39 deselected（502 项）**，`ruff` 0，`ci.sh` 绿。
新增 23 项：帧 10 / 管道 3 / host 透传 2（真进程）/ 注册 6 / CLI 2。

**两个实测坑**（都写进了代码注释）：pywin32 的阻塞 `ConnectNamedPipe` 不释放 GIL → 改
`PIPE_NOWAIT` 轮询；同步管道句柄读写互相串行 → 拆成两条半双工管道。

**兼容性（需要动作）**：
- 扩展加了 `key`，**ID 从路径派生改为 key 派生**（`mbccbedmfmfagdkjkchgndkokmkdcfdf`）——
  已装的用户要在 `chrome://extensions` **移除后重新加载**，光点「重新加载」不够；
- 扩展 0.4.0 新增 `nativeMessaging` 权限，重装后 Chrome 会再问一次；
- HTTP 轮询通道保持不变（`config.js` 的 `native_host` 留空即可只走 HTTP）。
- Python API 无变化：S1 只加 CLI 与新模块，`RPA(browser="native")` 属 **S2**。

## v0.6.0 · 2026-12-01 — 端口归属与提示文案修复

**范围**：修掉三处「按提示操作会走错路」的不一致（不是新功能，都是排障成本）。
**主题**：让「连不上」的四种原因各自说清楚，并把 8765 收敛到唯一一份桥实现。

| # | 问题（修前实测） | 修法 |
|---|------------------|------|
| A | PoC 的 `serve.py` 与生产桥同占 `8765` / `dev-poc`，但 PoC 桥没有 `/info` → `elementrpa bridge info` 报「/info 返回 404」，提示却让人「启动桥」——桥明明在跑 | `serve.py` 改为复用**生产桥**（`elementrpa.extension.bridge`），端口/令牌从生产桥直接取；PoC 桥只服务 `run_poc.py`（端口 0），文件头写明不得占 8765 |
| B | Windows 上 `HTTPServer.allow_reuse_address = True` 映射为 `SO_REUSEADDR`，**第二个桥能绑同一端口**（实测绑定成功），两个桥静默共存、请求随机落到其中一个 | 新增 `_BridgeServer.allow_reuse_address = False`：端口被占直接 `OSError`（WinError 10048），CLI / 驱动提示「已有桥在跑，直接复用」 |
| C | 提示文案写「Chrome 里加载 `extension/`」，但该目录不存在（实际是 `poc/browser_ext`，PROD-03 才搬） | `client.py` / `cli.py` / `drivers/extension.py` 三处改为实际目录 +（打包后为 `extension/`）+ 指向 `docs/EXTENSION_INSTALL.md` |

**验证**：全量 **401 passed / 36 skipped / 39 deselected（476 项）**，`ruff` 0，`ci.sh` 绿。
新增 3 项测试：`test_bridge_refuses_to_share_its_port`（端口严格绑定）、
`test_client_blames_the_port_not_a_missing_bridge_on_info_404`（404 不再说成「桥没起」）、
`test_serve_py_runs_the_production_bridge` + `test_config_js_matches_the_production_bridge_defaults`
（防止两个默认值再次漂移）。三条诊断均为本机实测输出，见 DESIGN §18.7。

**兼容性**：Python API 无变化。行为变化一处：以前第二个桥能静默绑同一端口，现在报错——
这正是想要的（两个桥共存时"时好时坏"比直接报错难查得多）。

## v0.6.0 · 2026-11-30 — 浏览器扩展通道驱动（PROD-01）

**范围**：路线图 PROD-01 的 Python 侧收尾——`ExtensionBrowserDriver` + 生产桥 + 门面路由 +
通道可观测。契约见 `DESIGN.md §19`（实现落点 §19.11）。
**主题**：免调试端口操作 Chrome（路径 B），与 CDP 并列而不是替换。

**验证**：新增 **43 项**测试（`tests/test_extension_bridge.py` 7 / `tests/test_extension_driver.py` 27 /
`tests/test_extension_integration.py` 9，后者用真 Chromium 加载仓库扩展），
`ruff` 0 告警；不需要 Chrome（假扩展实现协议、按策略值查注册表）。
真机一致性（同一套用例两通道各跑一遍）留给 **PROD-02**。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|--------------|
| A | 新增 `ExtensionBrowserDriver`（12 公共方法 + 能力显式拒收） | 新功能 | 否 |
| B | 桥提升为包内模块：新增 `/info`（存活）与 `/command`（驱动入口） | 新功能 | 否 |
| C | `RPA(browser="auto"/"cdp"/"extension")` + `rpa.transport` | 新功能 | 否（默认 `auto`；CDP 在线时行为不变） |
| D | `ActionResult.transport` → `StepResult.transport` → 报告 JSON/HTML「通道」列 | 新功能 | 否（默认 `cdp`） |
| E | CLI `elementrpa bridge serve` / `bridge info` | 新功能 | 否 |
| F | 扩展：`use_tab` 固定标签页、支持任意 http(s) 页、`index` 选取 | 行为变更 | **是**（见 §2，需重载扩展并重新授权） |

### 2. 兼容性说明（只有 F 需要动作）

- 扩展 `manifest.json` 的 `host_permissions` 从 `http://127.0.0.1/*` 扩到 `http(s)://*/*`，
  版本号 0.3.0。**升级后 Chrome 会要求重新授权**：`chrome://extensions` → 该扩展 → 重新启用。
- `targetTab()` 不再只认 `127.0.0.1`：以前只服务 PoC 测试页，现在对任意 http(s) 页面生效。
- 内容脚本 `click/read_text/input` 新增可选 `index`：不传时行为与 PoC 完全一致（多命中报歧义）。
- Python 侧无破坏性变更：`RPA()` 默认 `browser="auto"`。

### 3. 用法

```python
from elementrpa import RPA

with RPA("D:/Project/elementSelect") as rpa:          # auto：CDP 优先，再扩展
    rpa.goto("https://erp.example.com/orders")
    rpa.click("browser/erp/orders/编辑按钮")
    print(rpa.transport)                              # "cdp" 或 "extension"

with RPA(browser="extension") as rpa:                 # 只走扩展；桥不存在时自启
    rpa.use_tab(url="erp.example.com")
    rpa.input("browser/erp/orders/搜索框", "SO-2026")
```

```bash
elementrpa bridge serve          # 手动起桥（多脚本共用）
elementrpa bridge info           # 退出码 0=桥+扩展都在线，1=不通
```

### 4. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/extension/bridge.py` | **新增**：生产桥（`/poll` `/result` `/page/*` `/info` `/command`），token + 路径穿越防护 |
| `src/elementrpa/extension/client.py` | **新增**：HTTP 客户端，错误映射（403 token / 503 无扩展 / 504 超时 / 连不上） |
| `src/elementrpa/extension/__init__.py` | **新增**：包导出 |
| `src/elementrpa/drivers/extension.py` | **新增**：`ExtensionBrowserDriver` + `ExtensionHandle` + 能力拒收表 |
| `src/elementrpa/core/urls.py` | **新增**：`url_matches` / `glob_to_regex`，两通道共用一个 URL 守卫 |
| `src/elementrpa/core/result.py` | `ActionResult.transport`（默认 `cdp`） |
| `src/elementrpa/core/runner.py` | `StepResult.transport` + `_absorb` 透传 |
| `src/elementrpa/core/report.py` | HTML 增加「通道」列与「浏览器通道」汇总 |
| `src/elementrpa/actions/api.py` | `browser=` 模式、`transport` 属性、`auto` 探测（CDP 300ms → `/info` 1000ms） |
| `src/elementrpa/cli.py` | `bridge serve` / `bridge info` |
| `poc/browser_ext/{manifest,background,content}.js(on)` | `use_tab`、任意 http(s) 页、`index` 选取、`scroll` 支持 `dx/dy`；manifest 0.3.0 |
| `tests/test_extension_bridge.py` / `test_extension_driver.py` / `test_extension_integration.py` | **新增** 43 项（协议 / 假扩展 / 真机） |

## v0.6.0 · 2026-11-30 — 浏览器扩展桥 PoC（PROD-01 前置验证）

**范围**：MV3 扩展骨架 + **八个原语**（`find / click / read_text / input / scroll / wait_for /
list_tabs / eval`）+ 本地 HTTP 桥 + 一键运行的 PoC 脚本；
**验证"策略链能不能翻成 DOM 查询 + 原语够不够用"，不是 PROD-01 完成**（还差 Python 驱动）。

**验证**：`python poc/browser_ext/run_poc.py` → **17/17 PASS**（Chromium headless 480×420）：
role / text / css 三条策略在 `#login-btn` 上得到完全相同的矩形；`click` 让计数 `0 → 1 → 2`；
`input` 整段写入中文 `中文用户-42`；`scroll` 让 `scrollY=359`；`wait_for` 出现即返回、
400ms 超时如实报错；`css=button` 命中 6 个时 `click` 报「歧义 6 个（不猜）」。

### 1. 概览

| # | 变更 | 类型 |
|---|------|------|
| A | `poc/browser_ext/manifest.json`（MV3）+ `content.js`（7 引擎翻译）+ `background.js`（轮询桥） | PoC |
| B | `poc/browser_ext/bridge.py`：零依赖 HTTP 桥（`/poll` `/result` `/page/*`，token 保护、路径穿越防护） | PoC |
| C | `poc/browser_ext/run_poc.py`：启动 Chromium + 扩展，跑 13 项检查并打印结论 | PoC |
| D | `poc/browser_ext/RESULT.md`：结果表 + 三个坑 + 语义对齐记录 | 文档 |
| E | DESIGN §18：新增 §18.5「PoC 结论」（含品牌版 Chrome 限制） | 契约 |
| F | `tests/test_ext_bridge.py`：8 项传输层契约测试（无需 Chrome） | 测试 |
| G | 补 `input` / `scroll` / `wait_for` 三原语（`input` 整段设值 + 派发 input/change，中文安全） | PoC |
| H | **分发方式定为「手动加载」**（`chrome://extensions` → 加载已解压扩展），写入 DESIGN §18.6 | 决策 |

### 2. 三条会改变后续实现的结论

- **品牌版 Chrome 已禁止 `--load-extension`**（M137+）→ 交付形态只能是"手动加载 / 商店 / 企业策略"，
  这直接影响 PROD-03 的打包与安装引导；
- **headless 下命令行 URL 不可靠** → 由扩展 `chrome.tabs.create` 打开目标页；
- **`match` 在 `Strategy` 上，不在 `value` 里** → 扩展必须读 `strategy.match`；
  `text` 引擎要取**最深命中**才与 Playwright 的 `text=` 一致。

## v0.6.0 · 2026-11-30 — 凭据与权限（PROD-04）

**范围**：DPAPI 加密的凭据库 + `{{creds.name}}` 渲染 + `elementrpa cred set/list/rm` +
`rpa.cred()`；桌面驱动 attach 时检查 UIPI 完整性级别，高于本进程直接拒绝并给提权路径。

**验证**：真机在影刀控制台搜索框上验证：`{{creds.erp_pwd}}` → `input` → 控件读回
`'凭据真机-2026'`（与密文来源一致），随后清空；报告 JSON 里**搜不到明文**，该步 `text` 记为
`<cred:erp_pwd>`。417 项测试（343 passed / 35 skipped / 39 deselected），`ruff` 0，`ci.sh` 绿。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 新增 `core/credentials.py`：`CredentialStore`（DPAPI 整文件加密，`%LOCALAPPDATA%\elementRPA\credentials.dat`） | 新功能 | 否 |
| B | 流程渲染新增 `{{creds.<name>}}` 命名空间（`vars` / `steps` 之外的第三个） | 契约扩展 | 否 |
| C | 新增 CLI `elementrpa cred set / list / rm`（`set` 只能交互输入，不接受命令行明文） | 新功能 | 否 |
| D | 新增 `RPA.cred(name)`，脚本里可直接取回密码 | 新增 API | 否 |
| E | 报告脱敏：用到凭据的步骤，`text` 记为 `<cred:name>`，明文不进 JSON/HTML | 新功能 | 否 |
| F | UIPI：`DesktopDriver.attach` 校验目标进程完整性级别，高于本进程抛 `PrivilegeRequired` | 新功能 | 否 |
| G | 新增错误 `CredentialUnavailable` / `CredentialMissing` / `PrivilegeRequired` | 新增 API | 否 |
| H | `ELEMENTRPA_CRED_FILE` 可覆盖凭据库位置（便携/测试） | 工程化 | 否 |

### 2. 行为说明

- **整文件加密**：名字、用户名、密码一起进 DPAPI blob——只加密 value 会泄漏"这台机器连哪些系统"。
- **绑定 Windows 用户 + 机器**：库可以拷给别人，凭据不跟着走；换机器/换账号要重录（刻意取舍）。
- **`cred set` 不收 `--value`**：命令行明文会进 shell history 和进程参数列表；只做隐藏输入两次确认。
- **缺凭据报可用名单**：`CredentialMissing` 列出已有名字（不含值）与修复命令。
- **报告脱敏**：`text` 记为 `<cred:erp_pwd>`——看得出"用了哪条凭据"，但看不到密码。
- **UIPI 先检测再报错**：读不到完整性级别时放行（不能因为读不到就把正常窗口挡在门外）；
  目标更高时明确说"用同等权限启动"，**不做提权/注入绕过**。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/core/credentials.py` | **新增**：DPAPI 封装、`CredentialStore`（set/get/names/remove）、名字与空密码校验、原子写 |
| `src/elementrpa/core/errors.py` | 新增 `CredentialUnavailable` / `CredentialMissing` / `PrivilegeRequired` |
| `src/elementrpa/core/flows.py` | `lookup()` 支持 `creds.` 命名空间（凭据库由上下文注入） |
| `src/elementrpa/core/runner.py` | 注入 `CredentialStore`；凭据步骤 `text` 脱敏为 `<cred:name>` |
| `src/elementrpa/actions/api.py` | `RPA.cred(name)` |
| `src/elementrpa/cli.py` | `cred set/list/rm` 子命令组 |
| `src/elementrpa/drivers/desktop.py` | `integrity_level()` + `_ensure_privilege()`（attach 时校验） |
| `tests/test_credentials.py` | **新增** 11 项（读写、替换、密文不含明文、缺名报名单、非法名/空密码、损坏文件、路径覆盖） |
| `tests/test_creds_flow.py` | **新增** 12 项（渲染、缺凭据、runner 输入与脱敏、CLI set/list/rm、`rpa.cred`） |
| `tests/test_privilege.py` | **新增** 7 项（自身级别、不可读进程、提权拒绝、同级/低级放行、未知放行） |
| `docs/DESIGN.md` | 新增 §17（存储 / 引用 / 录入 / UIPI / 已知限制） |

## v0.5.0 · 2026-11-30（发布摘要）

P2 执行层补齐并发布：流程模型 + 执行器 + 数据驱动 + JSON/HTML 报告 + 错误策略；
桌面与图片补齐 `screenshot` / `wait` / `assert_that`。
387 项测试（313 passed / 35 skipped 无 CDP / 39 deselected），`ruff` 0，`scripts/ci.sh` 全绿。

| 范围 | 内容 |
|------|------|
| 流程（RUN-01） | `library/flows/*.yaml`：10 种动作、两层渲染、加载期校验；`FlowRunner` 逐步日志 / 重试 / 失败截图 / abort |
| 数据驱动（RUN-02） | `--data`（CSV / xlsx）+ `--sheet` + `--limit`；表头即变量，**缺列在跑第一行前报错**并指明列名与行号 |
| 报告（RUN-03） | JSON（`steps` 或 `rows`）+ **自包含 HTML**（内联 CSS、离线可开、命中策略分布、截图缩略） |
| 错误策略（RUN-04） | 重试曲线 `none/linear/exponential` + `max_interval_ms`；图片 DPI 漂移时重采样兜底（标注 degraded），仍失败则 `EnvironmentMismatch` |
| 三库动作 | 桌面 / 图片支持 `screenshot` / `wait` / `assert_that`（能力按 kind 收窄，不支持的条件直接拒收） |
| 兼容性 | 无破坏性变更；新增可选字段 `strategies[].value.rescale`、`retry.backoff` / `max_interval_ms`；JSON 报告新增 `rows` / `html` / `degraded` |
| 未包含 | P3 产品化（PROD-01~05）、SAP-00~02、`on_error: continue` 语义 |

## v0.5.0 · 2026-11-30 — 数据驱动 + 报告 + 错误策略（RUN-02/03/04）

**范围**：`--data` 表格驱动（CSV / xlsx）、JSON + 自包含 HTML 报告、重试曲线、
图片 DPI 漂移的重采样兜底与 `EnvironmentMismatch`。

**验证**：真机 `run 数据-桌面计数 --data rows.csv` → 2/2 行 ok（2797 / 945ms），产出
`run-20261130-151547.{json,html}`；把期望值改成 2 → 第 1 行 failed、`row1_step-3_expect_rows.png`
截图落盘、HTML 该行 `<details open>` 且 `<img>` 指向截图、CLI 退出码 1。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 新增 `core/data.py`：`read_table` / `check_columns` / `DataRow` / `DataTable` | 新功能 | 否 |
| B | CSV 走 `utf-8-sig` 且全程按文本读（`0012` 不变 `12`）；xlsx 用 openpyxl 只读取缓存值 | 新功能 | 否 |
| C | CLI `--data` / `--sheet` / `--limit`；缺列退出码 2，且**在任何动作之前** | 新功能 | 否 |
| D | 新增 `core/report.py`：自包含 HTML（内联 CSS、无 JS/CDN、截图相对链接、逐行 `<details>`） | 新功能 | 否 |
| E | JSON 报告：批量时为 `rows[]`，单次仍是 `steps[]`；新增 `html` / `degraded` 字段 | 契约扩展 | 否 |
| F | `RetrySpec.backoff`（`none` / `linear` / `exponential`）+ `max_interval_ms` 截断 | 契约扩展 | 否 |
| G | 图片 DPI 漂移（>5%）时按 `current/captured` 重采样最接近的变体再匹配一次，命中标 `degraded` | 新功能 | 否 |
| H | 重采样仍不中 → `EnvironmentMismatch`（给出抓取/当前缩放与重抓建议） | 新功能 | 否 |
| I | `TemplatePayload.rescale`（默认 `true`）可关掉降级路径 | 契约扩展 | 否 |
| J | 新增依赖 `openpyxl`（xlsx）；本地闸门 `--basetemp=.cache/pt` | 依赖/工程化 | 否 |

### 2. 行为说明

- **数据是文本**：`0012`、`2026-11-30`、`12` 都按文本传给元素参数——订单号少一位零是事故。
- **缺列在跑之前报**：`check_columns` 拿 `{{vars.x}}` 与表头比对，错误消息含列名、行号、表头清单；
  跑完 20 行才发现少一列等于白跑。
- **行值优先于流程 `vars`**：默认值写在流程里，数据列给它换值；缺列但有默认值可以通过。
- **HTML 必须自包含**：排障现场常常没有网络，报告要能双击打开；截图用相对路径，
  整个 `reports/run-*` 目录可以直接打包发人。
- **重采样是"最后手段"**：与 §13.3「挑变体时别缩放」不冲突——没有对应 DPI 的变体时，
  重采样是唯一能命中的办法，但必须标 `degraded` 并写进报告，不能冒充干净命中。
- **退避曲线是为"等界面缓过来"**：`exponential` 让第 2、3 次重试拉开距离，
  避免三次重试挤在同一秒里一起失败。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/core/data.py` | **新增**：CSV/xlsx 读取、文本化、表头校验、缺列报错 |
| `src/elementrpa/core/report.py` | **新增**：HTML 渲染 + `write_report`（JSON + HTML 双写，失败不影响运行） |
| `src/elementrpa/core/flows.py` | `RetrySpec.backoff` / `max_interval_ms` / `delay_ms`；`flow_var_names` |
| `src/elementrpa/core/runner.py` | `run_batch` / `RowResult` / `BatchResult`；按行前缀存截图；报告改走 `write_report` |
| `src/elementrpa/core/models.py` | `TemplatePayload.rescale` |
| `src/elementrpa/drivers/image.py` | `_env_drift` / `_rescan_degraded`；`Hit.degraded` / `ImageHandle.degraded`；`EnvironmentMismatch` |
| `src/elementrpa/cli.py` | `run --data/--sheet/--limit`；批量输出与 HTML 路径；数据错误退出码 2 |
| `tests/test_data.py` | **新增** 17 项（CSV 编码/文本/去空行、xlsx 数字日期空值、表头校验、缺列） |
| `tests/test_report.py` | **新增** 9 项（自包含、徽章、统计、相对链接、逐行折叠、转义、写盘失败） |
| `tests/test_image_dpi.py` | **新增** 6 项（漂移阈值、重采样降级、可关闭、环境不匹配、无漂移普通超时） |
| `tests/test_runner.py` | 新增 8 项（批量逐行/中止/缺列/行前缀截图/HTML、退避 sleep 序列） |
| `tests/test_cli_run.py` | 新增 5 项（数据驱动、缺列退出码 2、limit、JSON rows、数据文件缺失） |
| `scripts/ci.sh` | `--basetemp=.cache/pt`（临时目录留在项目内，便于清理） |

## v0.5.0 · 2026-11-30 — 流程执行器（RUN-01 / RUN-05）

**范围**：新增 `library/flows/*.yaml` 流程（步骤模型 + 校验 + 渲染）、`core/runner.py`
执行器（步骤日志 / 重试 / 失败截图 / abort）、`elementrpa run` 子命令与 JSON 报告；
补齐桌面与图片的 `screenshot` / `wait` / `assert_that`；`lib audit` 覆盖流程。

**验证**：339 项测试（265 passed / 35 skipped / 39 deselected），`ruff` 0，`scripts/ci.sh` 绿。
真机：`elementrpa run 示例-桌面搜索框` → 3 步全 ok（2101 / 320 / 321ms），报告落到
`.cache/reports/run-20261130-141009.json`；`lib audit` → 「16 个元素 · 1 个流程无问题」。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 新增 `core/flows.py`：`Flow` / `FlowStep` / `RetrySpec` / `FlowDefaults` / `FlowLibrary` | 新功能 | 否 |
| B | 流程放在 `library/flows/<名字>.yaml`，不参与元素索引（只扫 `tgt_*.yaml`） | 契约 | 否 |
| C | 步骤动作 10 种：`click / input / read / count / wait / assert_that / screenshot / scroll / goto / sleep` | 新功能 | 否 |
| D | 两层渲染：`{{vars.x}}` / `{{steps.<key>.text|matched|count|engine}}` → 元素参数 `{{name}}`；整串单占位保留类型 | 契约 | 否 |
| E | 加载期校验：占位符前向引用、id / 引用名重复、`target` 解析不到、YAML 打错键，全部报 `FlowInvalid` | 新功能 | 否 |
| F | 新增 `core/runner.py`：`FlowRunner` / `FlowResult` / `StepResult`（耗时、尝试次数、engine、matched、text、截图） | 新功能 | 否 |
| G | 执行语义：顺序执行、`1 + retry.times` 次、失败即 abort（后续标 `skipped`）、失败截图（先元素后全屏） | 新功能 | 否 |
| H | `elementrpa run <流程> [-v k=v] [--report-dir] [--no-shot] [--json]`，退出码 0/1/2 | 新功能 | 否 |
| I | 桌面 / 图片 `screenshot`（按 rect 裁屏）、`wait`（appear/disappear）、`assert_that`（exists/not_exists/visible/count/count_at_least） | 新功能 | 否 |
| J | `lib audit` 增加流程体检；`elementrpa lib audit` 输出改为「N 个元素 · M 个流程」 | 新功能 | 否 |
| K | 新增错误 `FlowInvalid` / `StepFailed` | 新增 API | 否 |

### 2. 行为说明

- **流程跟着库走**：整库导出会带上 `flows/`，一次导出就是"元素 + 流程"的完整方案。
- **引用只能向后看**：`{{steps.x}}` 必须指向已经出现过的步骤，加载期就报错——
  前向引用只会在运行时炸，且炸在第 5 步而第 1 步已经点过按钮。
- **渲染在重试之外**：变量缺失属配置错误（`FlowInvalid`），重试没有意义；
  渲染一次、重试 N 次，避免同一份数据被渲染成不同结果。
- **失败默认中止**：本版不提供 `continue`（用户决策）——没有汇总报告时"继续跑"
  只会把错误状态叠成一片假象，等 RUN-03 能说清"哪些步踩在错误状态上"再放开。
- **截图失败不影响失败本身**：截图是证据，证据取不到时只丢截图，不掩盖原始异常。
- **桌面/图片的动作收窄**：`wait` 只认 `appear` / `disappear`，`assert_that` 不认文本类
  条件——像素与 UIA 没有可信的语义，拒收比假装比对更安全。
- **报告字段一次定死**：`flow / started_at / elapsed_ms / status / steps[]`，
  每步含 `index / id / action / target / status / attempts / elapsed_ms / engine /
  strategy_index / matched / text / error / screenshot`（RUN-03 的 HTML 直接消费它）。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/core/flows.py` | **新增**：流程模型、校验、渲染、`FlowLibrary`（加载/保存/audit） |
| `src/elementrpa/core/runner.py` | **新增**：`FlowRunner` + `StepResult` / `FlowResult` + JSON 报告 |
| `src/elementrpa/core/errors.py` | 新增 `FlowInvalid` / `StepFailed` |
| `src/elementrpa/actions/api.py` | `screenshot` / `wait` / `assert_that` 支持桌面与图片；`_shotter` 缓存；护栏文案更新 |
| `src/elementrpa/cli.py` | 新增 `run` 子命令与 `_parse_vars`；`lib audit` 覆盖流程 |
| `tests/test_flows.py` | **新增** 22 项（schema 11 + 渲染 5 + 加载 6） |
| `tests/test_runner.py` | **新增** 13 项（顺序/报告/数据流/失败/截图/重试/分发） |
| `tests/test_cli_run.py` | **新增** 9 项（退出码 0/1/2、变量、JSON、audit） |
| `tests/test_facade_screen.py` | **新增** 15 项（裁屏、全屏回退、超时、状态/条件拒收） |
| `library/flows/示例-桌面搜索框.yaml` | **新增**：只读示例（wait → count → assert_that） |
| `docs/DESIGN.md` | 新增 §16（存放 / schema / 渲染 / 执行语义 / 报告 / 错误 / 限制）；§5 三库动作对照表 |

## v0.4.0 · 2026-11-30（发布摘要）

桌面线与图片线合并发布，**三库（浏览器 / 桌面 / 图片）均可交付**；SAP 线仍暂缓（外部开关未确认）。
280 项测试（206 passed / 35 skipped 无 CDP / 39 deselected），`ruff` 0，`scripts/ci.sh` 全绿。

| 范围 | 内容 |
|------|------|
| 桌面（原目标 v0.3.0） | DESK-01~04：UIA 接入与控件树 dump、5 个 UIA 引擎 + locate/count/read/click/input、倒计时点选抓取、验证高亮（穿透 / 不抢焦点 / DPI） |
| 图片（原目标 v0.4.0） | IMG-01~03：mss + OpenCV 定位、图片点击与链尾跨库兜底、全屏框选抓取；抓取位置作为搜索先验 |
| 修复 | 图片验证把红框画到别处（搜索无先验 + 编辑稿丢 `capture` / `app`）；抓屏在锁屏时返回全黑帧 |
| 未包含 | SAP-00~02（外部确认）、P2 执行层（RUN-01~05）、P3 产品化（PROD-01~05） |
| 兼容性 | 无破坏性变更；新增可选字段 `capture.rect`、`strategies[].value.hint`、`Strategy.timeout` |
| 工具 | 新增 `elementrpa --version` / `-V`（读包元数据，与 `__version__` 同源） |
| 工具 | 新增 `elementrpa --version` / `-V`（读包元数据，与 `__version__` 同源） |
| 版本注记 | `v0.2.1` 当时未打 tag，本次在发布提交上一并补打；`v0.3.0` 内容随本版一次性发布 |

## v0.4.0 · 2026-11-30 — 修复：图片验证把红框画到别处（IMG-03 修复）

**现象**：框选抓取一张图片后点「验证（编辑稿）」，红框出现的位置不是自己框的区域。

**实测根因**：模板 195×34、横跨「深色列表项 + 浅色空白」两个平面。全屏 `matchTemplate`
在完全无关的窗口边缘给出 `0.978`，而在真正抓取的位置只有 `0.156` —— 红框按最高分画到了
假命中上。第二处根因是 `_draft_target()` 只用控件字段重建 Target，把 `capture` / `app`
丢了，所以验证阶段既没有抓取矩形（搜索先验），桌面元素也丢了窗口选择器。

**修复后真机结果**（影刀设计器左栏，100% 缩放）：

```
未命中：屏幕上没有达到阈值的匹配
  抓取位置附近最高分 0.422（阈值 0.85）；全屏最高分 0.978 @ (917, 340, 1112, 374) 已忽略
  —— 疑似同款外观，已拒绝以免点错控件（hint: false 可全屏匹配）
  抓取位置：(86, 506, 281, 540)
```
同一区域重新抓取（记录 `capture.rect`）后：`rect=[86,506,281,540]`、`score=1.0`、
`hinted: true` —— 命中的就是框选的那个矩形。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | `Capture.rect`：记录抓取矩形（`[left, top, right, bottom]` 物理像素），带 4 值 / 非退化校验 | 契约扩展 | 否 |
| B | `TemplatePayload.hint`（默认 `true`）：只在抓取矩形附近搜索；别处命中一律丢弃 | 契约扩展 | 否 |
| C | `hint_rect()` 纯函数：抓取矩形外扩 `max(64px, 0.5×长边)`，裁剪到屏幕 | 新增 API | 否 |
| D | `ImageDriver.last_note` + 全屏探针：未命中时说明「抓取位置附近最高分 / 全屏最高分 @ 位置 已忽略」 | 新功能 | 否 |
| E | `ImageHandle.hinted`：告诉调用方这次是「抓取位置附近」还是「全屏」命中 | 新增 API | 否 |
| F | 验证未命中：橙色边框（无填充）画在 `capture.rect` 上，状态栏给同一条诊断 | 新功能 | 否 |
| G | **截图时机**：`pick_rect(snapshot=...)` 在主窗口仍隐藏时截图 + 80ms 重绘等待 | 修复 | 否 |
| H | **编辑稿保真**：`_draft_target()` 以存盘目标为底，只覆盖可编辑字段 | 修复 | 否 |
| I | 抓取质量守门：模板灰度 std < 8 时对话框红字提示「近乎纯色，容易误匹配」 | 新功能 | 否 |
| J | CLI `img match`：命中报「抓取位置附近 / 全屏」，未命中输出诊断与抓取矩形；`--json` 增 `hinted` / `note` | 新功能 | 否 |

### 2. 行为说明

- **抓取位置是搜索先验**：UI 元素不会瞬移，而弱模板到处都是。`hint: true` 把搜索限制在
  抓取矩形外扩后的窗口里；窗口外即使 1.000 也不返回，只写进错误信息。
- **为什么拒绝而不是取最高分**：`click` 是破坏性动作，0.9 的假命中点在别的按钮上，
  比"没找到"严重得多。代价是窗口被拖动后会判失败——重新框选即可，报错里写清了原因。
- **`multi: true` 永远全屏**：计数语义不能只看家门口。
- **`hint: false` 是显式逃生门**：元素确实会移动（浮窗、随机位置弹窗）时打开。
- **截图发生在窗口隐藏态**：选择器销毁后、主窗口 `deiconify` 前截屏，并等 80ms 重绘，
  否则可能截到半透明叠层（整图偏暗）或刚显示出来的选择器本身。
- **编辑稿不再丢结构字段**：`capture`（抓取矩形）/ `app`（桌面窗口选择器）/ `context` / `sap`
  从前被静默丢弃，导致桌面元素验证报「缺少 window_title / window_re」。
- **未命中也有锚点**：橙色框 = 抓取时的位置，是"没找到"时唯一可核对的坐标。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/core/models.py` | `Capture.rect`（+ 校验）、`TemplatePayload.hint` |
| `src/elementrpa/drivers/image.py` | `hint_rect` / `HINT_MARGIN_*`、`_search_area` / `_scan` / `_probe_offsite` / `_peek`、`last_note`、`Hit.hinted` / `ImageHandle.hinted` |
| `src/elementrpa/picker/screen_pick.py` | `pick_rect(snapshot=...)`：隐藏态回调 |
| `src/elementrpa/picker/grab.py` | `image_capture` 写 `rect`、`template_contrast`、`grab_outline`、`FLAT_TEMPLATE_STD` |
| `src/elementrpa/picker/highlight.py` | `MISS_COLOR`（未命中橙色） |
| `src/elementrpa/picker/app.py` | 隐藏态截图、`ImageGrabDialog(contrast=...)`、`_validate_image` 未命中橙色框、`_draft_target` 保真 |
| `src/elementrpa/cli.py` | `img match` 输出命中区域与未命中诊断 |
| `tests/test_image_hint.py` | **新增** 23 项（schema 5 + hint 几何 3 + 搜索先验 4 + 诊断 2 + 锚点 4 + 对比度 2 + 其它） |
| `tests/test_picker_draft.py` | **新增** 4 项（`gui`：编辑稿保真 2 + 橙色框 2） |
| `tests/test_cli.py` | 新增 1 项（未命中诊断与抓取矩形） |
| `library/image/grab/tgt_000015.yaml` | 补 `capture.rect`（原数据只有文字 note，无法参与 hint 搜索） |
| `docs/DESIGN.md` | 新增 §13.6（搜索先验）、§15.6（未命中锚点 / 截图时机 / 编辑稿保真）；§4 补 `rect` / `hint` |

## v0.4.0 · 2026-11-30 — 图片抓取（IMG-03，图片库闭环）

**范围**：`IMG-03` —— 选择器新增「抓取: 图片」：全屏拖拽框选 → 截图 → 写
`tpl/<名称>_<缩放>.png` → 入库（`kind: image` + `capture` 记录 DPI/缩放/主题）；同名再抓
默认追加为变体；图片元素的「验证（编辑稿）」也从占位提示改为真实匹配 + 高亮。版本号不变，
跟随 v0.3.0 发布。

**验证**：`test_image_grab.py` 17 项（纯逻辑 12 + `gui` 5）；全量
**180 passed / 35 skipped / 35 deselected**；`ruff` 0 告警。真机（影刀搜索框区域）走
与 GUI 相同路径：截图 → `tpl/图片元素-94x24_100.png` → 入库 → `rpa.count`=1、`rpa.click` 命中。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 新增 `picker/screen_pick.py`：`ScreenSelector`（半透明叠层 + 橡皮筋框选）、`pick_rect`、`normalise_drag` | 新功能 | 否 |
| B | `highlight.py` 新增 `to_physical_box`（逻辑→物理）与 `screen_scale` | 新增 API | 否 |
| C | `grab.py` 新增 `suggest_image_name` / `template_filename` / `image_capture` / `image_target` / `append_variant`（全部纯函数） | 新增 API | 否 |
| D | 新增 `ImageGrabDialog`：预览 + 名称 + 分组 + 阈值 + 「追加为第 N 个变体」 | 新功能 | 否 |
| E | 工具栏「抓取: 图片」从占位提示接到真实实现（`_grab_image` / `_finish_image_grab`） | 新功能 | 否 |
| F | `ImageDriver.png_bytes()`：裁切区域直接编码成 PNG 字节（预览与落盘共用） | 新增 API | 否 |
| G | 图片元素「验证（编辑稿）」改为真实匹配：2 秒红框 + `score` / 命中模板 / 耗时 | 新功能 | 否 |
| H | 模板文件命名规则：`tpl/<元素名>_<缩放>.png`，非法字符替换、中文保留 | 行为约定 | 否 |
| I | `capture` 记录 `dpi_scale` / `resolution` / `theme`（图片元素抓取即写入） | 契约落地 | 否 |
| J | 删除 `_grab_notice` 占位方法与 `KIND_LABELS` 在该文件的无用引入 | 内部清理 | 否 |

### 2. 行为说明

- **框选在逻辑像素里发生**，落盘与定位在物理像素里：转换只在框选结束（`to_physical_box`）
  与高亮绘制（`to_logical_box`）两处，125%/150% 有纯函数测试。
- **小于 4×4 的拖拽视为误点**：不关闭叠层，提示"区域太小，请重画"，避免手抖生成垃圾模板。
- **默认名 `图片元素-<宽>x<高>`**；文件名用元素名 + 缩放百分比，分组内元素名唯一 ⇒ 不会撞名。
- **同名元素存在时默认追加变体**（不是新建同名元素）：变体本就是"同一目标的不同外观/缩放"，
  分开存会让 `expect: one` 变含糊。
- **中文文件名可用**：模板读取走 `np.fromfile + cv2.imdecode`（IMG-01 已解决 `cv2.imread`
  的多字节路径问题），所以不必把中文名拼音化。
- **框选会抢焦点**（`grab_set`）与高亮叠层的"不抢焦点"不同：框选是交互，高亮是展示。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/picker/screen_pick.py` | **新增**：`ScreenSelector` / `pick_rect` / `normalise_drag` / `MIN_SIZE` |
| `src/elementrpa/picker/highlight.py` | 新增 `to_physical_box` / `screen_scale` |
| `src/elementrpa/picker/grab.py` | 新增图片抓取的 5 个纯函数与 `TEMPLATE_DIR` |
| `src/elementrpa/picker/app.py` | 「抓取: 图片」接线、`ImageGrabDialog`、`_validate_image`；移除占位提示 |
| `src/elementrpa/drivers/image.py` | 新增 `png_bytes()`；`save_png()` 复用之 |
| `tests/test_image_grab.py` | **新增** 17 项（命名/形状/变体 11 + 几何 2 + gui 5） |
| `docs/DESIGN.md` | 新增 §15（流程 / 两套坐标 / 命名 / 变体 / 限制） |

## v0.4.0 · 2026-11-30 — 图片动作与跨库兜底（IMG-02）

**范围**：`IMG-02` —— 图片元素可 `click`（点 rect 中心）；浏览器/桌面元素链尾的
`engine: image, ref: tgt_xxx` 在语义定位全部超时后降级为像素定位；`Strategy.timeout`
给兜底独立预算；物理→逻辑坐标换算。版本号不变，跟随 v0.3.0 发布。

**验证**：`test_image_fallback.py` 17 项；全量 **168 passed / 35 skipped / 30 deselected**；
`ruff` 0 告警。真机：主策略必失败的桌面元素 `rpa.click()` → `engine="image"`、
`strategy_index=1`、warning 提示兜底；纯图片点击后 UIA 读回 `has_keyboard_focus()==True`。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | `ImageDriver.click()`：定位后点 rect 中心，返回 `ActionResult` | 新功能 | 否 |
| B | `Rect.center` 属性（物理像素中心点） | 新增 API | 否 |
| C | `click_physical()`：Win32 `SetCursorPos` + `mouse_event` 单击 | 新增 API | 否 |
| D | `physical_to_input()`：物理→逻辑坐标换算（纯函数，100/125/150% 有测试） | 新增 API | 否 |
| E | 门面：图片目标 `click` 路由到图片驱动；`input` / `read` 仍抛 `UnsupportedAction` | 新功能 | 否 |
| F | 门面：浏览器/桌面 `click` 在 `LocateTimeout` 后按链尾 `image` 策略兜底，`strategy_index` 报兜底位置 | 新功能 | 否 |
| G | 门面：`count` 同链路兜底（含桌面 `count` 返回 0 时的补位） | 新功能 | 否 |
| H | `Strategy.timeout`：兜底独立预算，默认 2000ms（`DEFAULT_FALLBACK_TIMEOUT_MS`） | 契约扩展 | 否 |
| I | `Target` 加载校验：`image` 策略**必须在链尾**；`lib audit` 复查 | 契约收紧 | **是**（越位 YAML 现在会拒收） |
| J | 抓屏防呆加短重试（3 次 / 50ms），避免窗口切换瞬间 `GetForegroundWindow()==0` 误判 | 修复 | 否 |
| K | 图片样本补第二个同缩放变体（图标态 / 纯文字态） | 数据 | 否 |

### 2. 行为说明

- **兜底只在最后一道**：主链全部引擎超时（`LocateTimeout`）才触发；桌面 `count` 返回 0
  时也补一次（它按约定不抛异常）。命中后 `engine="image"` + `strategy_index` 指向兜底，
  `warnings` 写明用了哪个图片元素。
- **独立超时**：`strategy.timeout`（默认 2000ms）只给兜底用，不与主链共享预算——
  否则一次失败要等两轮主链超时，流程体感极差。
- **点击坐标**：图片 rect 是物理像素，本进程 DPI-unaware，注入前除以 `system_scale()`
  换算成逻辑像素；`scale=1.0` 时是恒等映射。
- **动作边界**：图片目标 `input` / `read` 抛 `UnsupportedAction`（像素没有读写语义）；
  兜底 click 只支持左键单击，`double=True` / 右键直接报错。
- **校验前移**：`image` 策略越位现在在 `Target` 校验阶段就报错（YAML 拒收），
  避免"后面那个引擎永远不会赢"的静默错误。
- **样本变体**：影刀搜索框在「带放大镜图标」与「纯文字」两种外观间切换过，样本因此存了两个
  同缩放变体；实测旧变体失效时自动落到新变体（`score=0.937`）。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/drivers/image.py` | 新增 `click` / `click_physical` / `physical_to_input` / `_wait_for_desktop` 与 `DEFAULT_FALLBACK_TIMEOUT_MS` |
| `src/elementrpa/drivers/desktop.py` | `Rect.center` |
| `src/elementrpa/core/models.py` | `Strategy.timeout`；`Target` 校验 `image` 必须在链尾 |
| `src/elementrpa/actions/api.py` | 图片 click 路由；`_image_fallback` / `_click_by_image` / `_count_by_image`；浏览器/桌面兜底接线 |
| `src/elementrpa/library/library.py` | `audit()` 增加「image 策略不在链尾」 |
| `tests/test_image_fallback.py` | **新增** 17 项（坐标换算 4 + 点击 3 + 契约 2 + 兜底 8） |
| `tests/test_facade_image.py` | `click` 由「被拒」改为「路由到图片驱动」；补 `FakeImageDriver.click` |
| `tests/test_facade_desktop.py` | 原「图片 click 被拒」改为「图片 read 被拒」 |
| `library/image/poc/tgt_000014.yaml` + `tpl/搜索指令_100_b.png` | 第二个同缩放变体 |
| `docs/DESIGN.md` | 新增 §14（链条规则、点击原语与 DPI 换算、错误表、限制）；§11.7 动作矩阵 |

## v0.4.0 · 2026-11-30 — 图片定位（IMG-01）

**范围**：`IMG-01` 图片定位 —— 新增 `image` driver（`mss` 抓屏 + OpenCV 模板匹配 + NMS）
与 `template` 引擎；门面 `RPA.count` 支持图片目标；CLI 新增 `elementrpa img match`；
库体检新增模板文件校验。版本号不变，跟随 v0.3.0 发布。

**验证**：`test_image_match.py` 25 + `test_facade_image.py` 6 + `test_cli.py` 新增 4；
全量 **151 passed / 35 skipped / 30 deselected**；`ruff` 0 告警。
真机（影刀设计器搜索框，100% 缩放）：命中 `rect=(172,165,266,189)` 与 UIA 完全一致、
`score=1.000`、`matched=1`；**最小化影刀后同一命令返回「未命中」退出码 1**（证明读的是实时屏幕）。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 新增 `drivers/image.py`：`ImageDriver`（`screen` / `grab` / `save_png` / `locate` / `locate_first` / `locate_all` / `count`）+ `ImageHandle` | 新功能 | 否 |
| B | `Engine` 新增 `template` 引擎：**图片库内部**匹配（`value: {templates, grayscale, region, multi}`） | 契约扩展 | 否 |
| C | `Engine.image` 语义收窄：只作**跨库引用**（`ref: tgt_xxx`，IMG-02），不再兼本库匹配 | 契约澄清 | 否 |
| D | 新增 `TemplateVariant` / `TemplatePayload` 模型（阈值、缩放、灰度、区域、多命中的校验） | 新增 API | 否 |
| E | `Capture` 新增 `dpi_scale` / `resolution` / `theme`（替代 DESIGN 草案的 `capture_env`） | 契约扩展 | 否 |
| F | 新增错误 `ImageUnavailable` / `TemplateMissing` | 新增 API | 否 |
| G | 门面：`RPA.count` 支持图片目标；`click` / `input` / `read` 在图片元素上抛 `UnsupportedAction`（提示 IMG-02） | 新功能 | 否 |
| H | 新增 CLI `elementrpa img match <ref> [--threshold] [--timeout] [--shot] [--json]`（未命中退出码 1） | 新功能 | 否 |
| I | `lib audit` 新增「模板文件缺失」与「template 引擎用在非 image 元素」两条检查 | 新功能 | 否 |
| J | 新增依赖 `opencv-python-headless` / `mss`（含 `numpy`） | 依赖 | 否 |
| K | 新增 pytest marker `screen`（需要可交互桌面），CI 排除 | 工程化 | 否 |
| L | **抓屏防呆**：会话锁屏 / 远程断开时 `GetForegroundWindow()==0`，`grab()` 直接报错而不是返回全黑图 | 修复 | 否 |

### 2. 行为说明

- **两个引擎语义不混**：`template` 用于图片库内部匹配（必须带 `templates`），`image` 只作
  跨库兜底引用（必须带 `ref`）。早期草案两者同名，会让 `Strategy` 校验自相矛盾。
- **变体选择而非缩放模板**：按当前系统缩放挑变体（精确 → 通用 → |Δscale| 升序），
  没有精确变体时全部依次尝试，不因缩放不符直接判失败（`pick_variants` 纯函数）。
- **region 相对裁剪**：`[x1,y1,x2,y2]` 是屏幕比例，换算成物理像素后只在该区域搜索；
  提速 3~5 倍，并显著降低同图标在别处出现导致的误匹配。
- **坐标一律物理像素**：`mss` 与 UIA `rect` 同坐标系；高亮叠层再做逻辑像素换算。
- **多命中用 NMS 去重**（IoU > 0.3 视为同一目标，留 score 最高者）；`multi: false` 取全局最高分。
- **模板路径相对元素 YAML 所在目录**：门面按目标所在分组目录创建/复用驱动，跨分组不会串。
- **非 ASCII 路径**：`cv2.imread` 在 Windows 上读不了中文路径，改用 `np.fromfile + cv2.imdecode`，
  因此 `tpl/搜索指令_100.png` 这种文件名也可用（本机样本即中文名）。
- **全黑帧视为环境故障**：屏幕锁定 / 远程会话断开时 GDI 返回纯黑，黑模板会与黑屏「完美匹配」
  （score 1.0），因此抓屏前先判定桌面是否可交互。
- **图片元素暂不支持动作**：`click` / `input` / `read` 抛 `UnsupportedAction`（IMG-02 补齐）。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/drivers/image.py` | **新增**：`ImageDriver` / `ImageHandle` / `Hit` + 纯函数 `pick_variants` / `region_rect` / `nms` / `iou` / `system_scale` / `has_interactive_desktop` |
| `src/elementrpa/core/models.py` | `Engine.TEMPLATE`；`TemplateVariant` / `TemplatePayload`；`Capture` 加 `dpi_scale` / `resolution` / `theme` |
| `src/elementrpa/core/errors.py` | 新增 `ImageUnavailable` / `TemplateMissing` |
| `src/elementrpa/drivers/__init__.py` | 导出 `ImageDriver` / `ImageHandle` |
| `src/elementrpa/actions/api.py` | `count` 路由图片目标；`_image()` 按分组目录缓存驱动；`close()` 释放抓屏后端；图片动作护栏改为提示 IMG-02 |
| `src/elementrpa/cli.py` | 新增 `img` 子命令组（`match`）+ `_with_threshold()` |
| `src/elementrpa/library/library.py` | `audit()` 校验模板文件存在与 `template` 引擎的 kind 约束 |
| `tests/test_image_match.py` | **新增** 25 项（变体选择 4 + 几何/NMS 5 + schema 6 + 合成帧匹配 8 + 环境守卫 2） |
| `tests/test_facade_image.py` | **新增** 6 项（路由 / 目录绑定 / 驱动复用 / 动作护栏 / 释放） |
| `tests/test_cli.py` | 新增 4 项（`img match` 命中 / 未命中退出码 / 非图片元素拒收 / audit 报模板缺失） |
| `library/image/poc/` | **新增**：`tgt_000014.yaml`（指令搜索框）+ `tpl/搜索指令_100.png` + `_group.yaml` |
| `docs/DESIGN.md` | 新增 §13 图片驱动实现；重写 §4 图片库 schema；§5 / §11.7 动作矩阵 |
| `pyproject.toml` / `uv.lock` | 新增 `opencv-python-headless` / `mss` 依赖与 `screen` marker |
| `.github/workflows/ci.yml` / `scripts/ci.sh` | 测试命令排除 `screen` marker |

## v0.4.0 · 2026-11-30 — 桌面链路打通（DESK-01/02/03/04）+ 抓取参数化（UX-01）

**范围**：P1 的 `DESK-01`（窗口枚举 / 控件树 dump / 句柄缓存）+ `DESK-02`（定位 / 计数 /
读取 / 点击 / 输入 + actions 门面按 kind 路由）+ `DESK-03`（桌面抓取：倒计时点选 → 控件 →
候选策略 → 入库）+ P4 的 `UX-01`（抓取对话框把选中片段设为参数）。
版本号不变，跟随 v0.3.0 发布。
**验证**：`test_desktop.py` 9 + `test_desktop_locate.py` 14 + `test_facade_desktop.py` 14
+ `test_desktop_grab.py` 17 + `test_highlight.py` 7 + 抓取参数化 4；
全量 **131 passed / 35 skipped / 15 deselected**（181 项）；
`ruff` 0 告警；影刀设计器 252 控件 dump **1128ms**；最小化窗口 `restore=True` 后 65 控件 / **345ms**。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 新增桌面 driver：`DesktopDriver.windows / attach / dump / wrapper_of` | 新功能 | 否 |
| B | 新增 CLI `elementrpa desk windows` 与 `desk dump`（均支持 `--json`） | 新功能 | 否 |
| C | 新增依赖 `pywinauto>=0.6.9`，仅 Windows（`sys_platform` 标记） | 依赖 | 否 |
| D | 新增错误 `DesktopUnavailable` / `WindowNotFound` / `WindowMinimized` / `UnsupportedAction` | 新增 API | 否 |
| E | 新增 pytest marker `desktop`，CI 排除（需要真实业务窗口） | 工程化 | 否 |
| F | 抓取对话框「设为参数…」：策略值里拖选片段 → `{{name}}` + 自动登记 `ParamSpec` | 新功能 | 否 |
| G | `slice_to_placeholder()` 落在 `core/render.py`（纯函数，GUI / CLI / API 均可复用） | 新增 API | 否 |
| H | `Engine` 新增 5 个 UIA 引擎：`uia_automation_id` / `uia_name` / `uia_class_name` / `uia_control_type` / `uia_path` | 新增 API | 否 |
| I | `DesktopDriver` 加 `for_target` / `locate` / `count` / `read` / `click` / `input`，新增 `DesktopHandle` | 新功能 | 否 |
| J | **歧义不猜**：多命中即跳过并报「歧义 N 个」；`read` 作为只读例外取第一个 | 行为约定 | 否 |
| K | **`RPA` 按 `target.kind` 路由**：`desktop` 目标走 UIA 驱动，脚本无需区分驱动 | 新功能 | 否 |
| L | 新增门面 `RPA.count(...)`（浏览器与桌面均可回报匹配数） | 新增 API | 否 |
| M | 桌面 `click` 只支持单击；`button="right"` / `double=True` 抛 `UnsupportedAction` | 行为约定 | 否 |
| N | 最小化窗口：`attach` 抛 `WindowMinimized`，`restore=True` 代为还原 | 行为约定 | 否 |
| O | **桌面抓取（DESK-03）**：3 秒倒计时 → 点选 → 控件 → 候选策略 → 写入 `library/desktop/` | 新功能 | 否 |
| P | `DesktopDriver.window_at / control_at / build_candidates`（Win32 定窗 + rect 最小面积取控件） | 新增 API | 否 |
| Q | **所有 `uia_*` 引擎的 value 都接受 dict**（AND 组合），不再只有 `uia_automation_id` | 契约扩展 | 否 |
| R | 新增错误 `NoControlAtPoint`；新增 `picker/grab.py`（纯函数组装 Target）与 `picker/desk_pick.py`（倒计时取点） | 新增 API | 否 |
| S | `GrabDialog` 改收预格式化的 `summary` / `source`，浏览器与桌面共用同一个确认对话框 | 内部重构 | 否 |
| T | 库中新增首个桌面样本 `desktop/shadowbot/指令搜索框`（`tgt_000012`）+ 分组中文标题 `影刀设计器` | 数据 | 否 |
| U | **修复**：抓取对话框把分组硬编码为 `browser/`，桌面元素一律无法入库；改为按元素 kind 校验 | 修复 | 否 |
| V | **桌面元素可验证**：`_validate` 按 kind 分派，桌面走 `locate_first` + 2 秒红框 + 匹配数 | 新功能 | 否 |
| W | `DesktopDriver.locate_first()`：预览用宽松定位（歧义不报错，动作仍要唯一） | 新增 API | 否 |
| X | 高亮叠层加 `WS_EX_TRANSPARENT` / `WS_EX_NOACTIVATE` / `SWP_NOACTIVATE`，DPI 换算，定时器互斥 | 修复 | 否 |
| X | 高亮叠层加 `WS_EX_TRANSPARENT` / `WS_EX_NOACTIVATE` / `SWP_NOACTIVATE`，DPI 换算，定时器互斥 | 修复 | 否 |

### 2. 行为说明

- **惰性导入**：非 Windows 或缺少 `pywinauto` 时抛 `DesktopUnavailable` 并附安装命令，
  `import elementrpa` 在 Linux/macOS 上不受影响。
- **path 格式**：`Window[0]/Button[3]`，`index` 是同 `control_type` 兄弟内序号；
  同一窗口同一状态重复 dump 路径稳定（有测试固定该契约）。
- **句柄缓存**：按 window handle 复用 COM 连接，探活（读 `process_id`）失败自动重连。
- **CI 隔离**：Linux 与 Windows runner 均排除 `desktop` marker——用例依赖真实业务窗口。
- **抓取参数化（UX-01）**：抓取对话框选中一行 → 「设为参数…」→ 在只读文本里拖选片段 →
  填参数名 → 策略值改写为 `{{name}}`，匹配数置为 `?`（原值上的命中数已失效，需试值验证），
  参数（含示例值）随入库写入 `params`。片段为空、参数名非法、名重复、片段不存在均被拒。
- **门面路由**：`rpa.click/input/read/count` 接收 `browser` 与 `desktop` 目标；`wait` /
  `assert_that` / `query` / `screenshot` / `scroll` 目前仅浏览器，对桌面目标抛
  `UnsupportedAction`（不静默返回）。同一 `app` 选择器复用同一个桌面驱动与控件树缓存。
- **最小化语义**：默认报错而不擅自还原窗口（会抢焦点、改桌面状态），需要时
  `DesktopDriver.attach(..., restore=True)`。
- **桌面抓取不采信 `ElementFromPoint`**：实测影刀按钮中心反查返回覆盖层 `TaskBarView`。
  改为 Win32 `WindowFromPoint` 定窗口 + 「rect 包含该点、面积最小、更深优先」取控件
  （DESIGN.md §12.2），点空白处抛 `NoControlAtPoint`。
- **倒计时期间不接点击**：3 秒内用于把目标窗口点到前台的那一下不被捕获；提示窗自身
  区域的点击也被忽略；Esc 取消、60 秒超时。
- **桌面元素不存截图**：需要 mss 截屏裁剪，随 IMG-01 一起做；`audit` 不对桌面元素报
  「截图缺失」。
- **桌面验证（DESK-04）**：选中桌面元素点「验证（编辑稿）」→ 屏幕上画 2 秒红框 + 状态栏报
  匹配数与命中策略。框用 UIA 物理坐标，按 `physical/logical` 换算到 Tk 逻辑坐标；
  叠层鼠标穿透、不抢焦点（Tk 映射的强制激活会被立即归还）。
- **图片元素**：验证仍提示「IMG-01 未实现」，不伪造结果。
- **首个桌面样本**：`rpa.count` = 1、`read` 空串、`input("条件")` 后 `read` = `"条件"`、
  清空后 `""`、`click` 返回 `ok`。其 `capture.note` 如实标注「程序化抓取」——本会话注入
  点击不可观测（`mouse_event` / `SendInput` 均无效），倒计时点选仍需人工走一次。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/drivers/desktop.py` | **新增**：`Rect` / `WindowInfo` / `ControlNode` / `DesktopDriver` / `format_tree` |
| `src/elementrpa/core/errors.py` | 新增 `DesktopUnavailable` / `WindowNotFound` / `WindowMinimized` / `UnsupportedAction` |
| `src/elementrpa/cli.py` | 新增 `desk` 子命令组（`windows` / `dump`） |
| `src/elementrpa/drivers/__init__.py` | 导出桌面类型 |
| `tests/test_desktop.py` | **新增** 9 项（单元 5 + 集成 4） |
| `src/elementrpa/core/render.py` | 新增 `slice_to_placeholder()` 与 `PARAM_NAME` 正则 |
| `src/elementrpa/picker/app.py` | 新增 `ParamSliceDialog`；`GrabDialog` 加「设为参数…」按钮与参数回传 |
| `tests/test_grab.py` | 新增 4 项（3 纯逻辑 + 1 对话框参数回传）；对话框测试改用共享 `tk_root` fixture |
| `src/elementrpa/core/models.py` | `Engine` 加 5 个 `uia_*` 引擎 |
| `src/elementrpa/core/result.py` | `ActionResult.ok` 只读属性（失败一律抛异常） |
| `src/elementrpa/drivers/desktop.py` | 新增 `DesktopHandle`；`DesktopDriver` 加 `for_target` / `locate` / `count` / `read` / `click` / `input`、`_ready`（最小化判定）及过滤辅助 |
| `src/elementrpa/actions/api.py` | **按 `target.kind` 路由**；新增 `RPA.count` 与 `count` 代理；`_browser_ref` 护栏；桌面驱动按窗口缓存 |
| `src/elementrpa/picker/grab.py` | **新增**：`desktop_target` / `browser_target` / `desktop_app` / `desktop_capture` / `suggest_desktop_name` / `interpret_click`（纯函数，无 Tkinter） |
| `src/elementrpa/picker/desk_pick.py` | **新增**：`pick_point()` 置顶倒计时窗 + `GetAsyncKeyState` 取点 |
| `src/elementrpa/picker/app.py` | 「抓取: 桌面」接入 `_grab_desktop` / `_finish_desktop_grab`；`_persist` 统一入库；`GrabDialog(summary, source)` |
| `tests/test_desktop_grab.py` | **新增** 17 项（几何/候选/入库/取点判定 14 + `gui` 1 + 真机 `desktop` 1，含 1 项 gui 排除） |
| `library/desktop/shadowbot/` | **新增**：`tgt_000012.yaml`（指令搜索框）+ `_group.yaml`（title 影刀设计器） |
| `tests/test_desktop_locate.py` | **新增** 14 项（模型 3 纯逻辑 + 定位/读取/动作 8 集成 + 最小化 3 fake） |
| `tests/test_facade_desktop.py` | **新增** 14 项（路由 5 + 驱动缓存 2 + 护栏 4 + 库路径串 1 + 真实窗口 1） |
| `docs/DESIGN.md` | §3 引擎表与多条件说明；§5 按 kind 分派；§11.7 定位 / 动作 / 最小化 / 门面路由 |
| `pyproject.toml` / `uv.lock` | 新增 `pywinauto` 依赖与 `desktop` marker |
| `.github/workflows/ci.yml` / `scripts/ci.sh` | 测试命令排除 `desktop` marker |

## v0.2.1 · 2026-11-30 — 选择器体验补齐 + 工程化收尾

**范围**：路线图 P4 的 4 项体验优化（UX-02 / UX-03 / UX-04 / UX-05）+ 三项工程化收尾
（版本号动态化、CI 闸门、解释器声明）。P4 本身不改变版本门禁，但**版本号仍从 0.2.0 升到
0.2.1**：master 上的代码已包含 4 项新功能，继续沿用 0.2.0 会让同一个版本号对应两种不同的
代码状态，CHANGELOG 与 tag 的边界也会随之模糊。
**主题**：元素搜索 · 库操作菜单 + 体检面板 · 分组中文标题 · 界面状态记忆 · 工具栏重排 ·
`__version__` 修复 · CI 闸门。
**验证**：`66 passed / 35 skipped / 12 deselected`（无 CDP 9222 时的完整结果，合计 113 项）、
`ruff 0.17.6` 0 告警；界面实测（1196×799 窗口，三行工具栏无溢出、无遮挡）。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 工具栏搜索框：按名称/标签/策略值/分组中文标题实时过滤 | 新功能 | 否 |
| B | 「库操作 ▾」菜单：导出所选分组 / 导出整库 / 导入 zip / 体检 | 新功能 | 否 |
| C | 「库体检」页签：列出 `audit()` 问题，双击跳到元素 | 新功能 | 否 |
| D | 库树分组显示 `_group.yaml` 的中文 `title`（`PoC 验证 (poc)`） | 新功能 | 否 |
| E | 界面状态记忆：窗口位置/大小、分栏位置、策略表列宽 | 新功能 | 否 |
| F | 工具栏改为三行（项目 / 库操作 / 搜索），消除 1180px 宽度溢出 | 修复 | 否 |
| G | 修复 `texts(scroll_collect=True)` 的时序抖动（虚拟列表偶发漏行） | 修复 | 否 |
| H | `elementrpa.__version__` 改为从包元数据动态读取（原硬编码 `0.1.0`，与 `0.2.0` 不符） | 修复 | 否 |
| I | 新增 CI：GitHub Actions + 本地闸门 `scripts/ci.sh`（PROD-05） | 工程化 | 否 |
| J | 新增 `.python-version`（`3.13`），声明开发解释器 | 工程化 | 否 |

### 2. 行为说明

- **搜索**：大小写不敏感子串匹配，命中范围含引用路径、`name`、`id`、`tags`、
  `aliases`、策略 `value`/`ref` 与祖先分组中文标题；计数显示 `命中/总数 个元素`。
  `↑`/`↓` 在结果间移动，`Esc` 清空。过滤刷新**不会**覆盖未保存的编辑稿。
- **导入固定 merge**：GUI 里不做 conflict 选择，冲突 id 一律安全重映射（不覆盖现有
  元素），状态栏汇总 `导入 N · 跳过 M · 重映射 K`；需要 skip/overwrite 仍走 CLI。
- **状态文件**：`<project>/.cache/picker-ui.json`（已 gitignore）。损坏、字段非法、
  目录不可写都只回退默认值，不会让选择器启动失败。测试通过 `state_path=` 注入临时路径。
- **无 API 变更**：本轮只动 `picker/`，`core` / `library` / `drivers` 签名未改。

### 3. 变更文件

| 文件 | 说明 |
|------|------|
| `src/elementrpa/picker/state.py` | **新增**：`PickerState` 加载校验 + 原子写盘 |
| `src/elementrpa/drivers/browser.py` | `texts(scroll_collect)` 收尾改为「两轮静止且无新增」才停，消除虚拟列表漏行 |
| `src/elementrpa/picker/app.py` | 三行工具栏、搜索过滤、键盘遍历、库操作菜单、体检页签、状态采集/恢复 |
| `tests/test_ui_state.py` | **新增** 8 项：缺文件/损坏/非对象/非法字段/bool 拒绝/往返/写失败/版本号 |
| `tests/test_picker_gui_integration.py` | **新增** 7 项：分组标题、搜索（含分组标题命中）、键盘导航、体检跳转、体检通过、列宽持久化 |
| `src/elementrpa/__init__.py` | `__version__` 改为 `importlib.metadata.version()` 动态读取（未安装时兜底 `0.0.0+unknown`） |
| `pyproject.toml` / `uv.lock` | 版本 `0.2.0` → `0.2.1`；lock 仅改本项目一行，未改任何源地址 |
| `.github/workflows/ci.yml` | **新增**：ruff + pytest（py3.12/3.13 × ubuntu/windows），`--frozen` 装依赖，失败上传 junit |
| `scripts/ci.sh` | **新增**：本地闸门，与 workflow 同一套命令（`--quick` 跳过 ruff） |
| `.python-version` | **新增**：`3.13`，供 uv / IDE 解析开发解释器 |
| `.gitignore` | 忽略 `reports/`（CI junit 产物） |
| `docs/DESIGN.md` | 新增 §10.7（检索 / 体检 / 状态记忆契约） |
| `docs/ROADMAP.md` / `docs/PROGRESS.md` / `README*.md` | 勾选与测试数同步（98 → 113） |

## v0.2.0 · 2026-11-30 — 库资产化与浏览器链路收尾

**范围**：路线图 P0 全部 11 项（LIB-01~05 / CAP-01 / BR-01~05）。
**主题**：CLI 与库导入导出 · 抓取截图 · URL 守卫 · 断线自愈 · `wait`/`assert_that`/`scroll` ·
集合增强 · 多标签与 iframe。
**验证**：`98 passed`（单元 + 真实 Chrome 集成 + GUI），`ruff` 0 告警。

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | CLI：`elementrpa lib list/tree/audit/export/import/rename-group` | 新功能 | 否 |
| B | 库导出/导入：zip + `manifest.yaml`（SHA256）+ id 重映射 | 新功能 | 否 |
| C | 抓取时保存元素截图（`shots/<id>.png` + `capture.screenshot`） | 新功能 | 否（字段早已存在） |
| D | `url_pattern` 真正生效，错页抛 `ContextMismatch` | **行为收紧** | **是**（见 §2） |
| E | `ContextGone` 后自动重连一次 | 行为变更 | 否 |
| F | `wait` / `assert_that` / `scroll` 落地 | 新功能 | 否 |
| G | 集合增强：`query().filter()` / `texts(scroll_collect=True)` | 新功能 | 否 |
| H | 多标签 `switch_tab()` / iframe `frame_path` 生效 | 新功能 | 否 |
| I | 分组标题：`_group.yaml.title` 在库层与 CLI `tree` 生效 | 新功能 | 否 |
| J | 修复选择器抓取默认分组为中文导致保存必然失败 | 修复 | 否 |

### 2. 兼容性说明（只有 D 需要注意）

带 `context.url_pattern` 的元素，**现在会在定位前校验当前页面**；不匹配直接抛
`ContextMismatch`，而不是继续尝试策略链（旧行为可能误点同选择器的别页元素）。

三种处理方式：

```python
# 1) 切到正确的标签页（推荐）
rpa.switch_tab(url="erp.example.com/orders")
rpa.click("browser/erp/orders/编辑按钮")

# 2) 修正元素记录的 url_pattern
# 3) 有意跨页的元素，关闭守卫
```

```yaml
context:
  url_pattern: "https://erp.example.com/orders"
  strict_url: false
```

匹配规则：含 `*` / `?` 按 glob 全串匹配；否则以 `scheme://host/path` 为前缀域
（`/orders` 覆盖 `/orders/42?tab=1`，不含查询串）。

其余均为增量：库格式、YAML schema、现有 API 签名不变。

### 3. 功能明细

#### 3.1 CLI（`elementrpa`）

```
elementrpa --project D:\proj lib list [group] [--json]
elementrpa --project D:\proj lib tree [group]
elementrpa --project D:\proj lib audit
elementrpa --project D:\proj lib export browser/poc/orders -o orders.zip
elementrpa --project D:\proj lib import orders.zip --group browser/shared/orders
elementrpa --project D:\proj lib rename-group browser/poc/login browser/poc/signin
```

- 全局 `--project` 接受项目根或 `library/` 自身；缺库时退出码 **2** 并给出创建提示。
- `audit` 有问题时退出码 **1**（可用于 CI 门禁）。
- `tree` 显示 `中文标题 (ascii目录名)`；`list --json` 便于脚本消费。

#### 3.2 导出包结构

```
orders.zip
├── manifest.yaml            # format / version / root / created_at / target_count / files[]
└── payload/
    └── browser/poc/orders/
        ├── _group.yaml
        ├── tgt_000007.yaml
        └── shots/tgt_000007.png
```

`manifest.yaml` 逐文件记录 `sha256` 与 `size`；导入时**先全量校验再写盘**——校验和、
文件清单多/少、路径穿越（`..`、绝对路径、反斜杠）任一不通过即整包拒收。

#### 3.3 导入语义

| 模式 | id 冲突 | 同名冲突 | 适用 |
|------|------|------|------|
| `merge`（默认） | 整包重映射到新 id 段，`strategies[].ref` 与 `shots/<id>.png` 同步改名 | 追加 ` (2)` 后缀 | 安全复制，不丢数据 |
| `skip` | 跳过该元素 | 跳过 | 只补齐缺失元素 |
| `overwrite` | 同分组同 id 直接覆盖；跨分组同 id 报错 | 不同 id 报错 | 更新自己维护的分组 |

写盘使用 `library/.import-<uuid>/` 暂存 + 原文件备份，失败回滚；校验阶段零写入。

#### 3.4 抓取截图（CAP-01）

入库前按候选策略定位并截图，写入 `<分组>/shots/<新id>.png`，`capture.screenshot` 指向
相对路径。截图失败不阻断入库，但 `audit` 会列为待补项。

#### 3.5 断线自愈（BR-02）

`locate` 内捕获 `ContextGone` → `close` + `connect` **重试一次** → 仍失败则抛出，
错误信息保留 CDP 地址与 `start_chrome_debug.bat` 提示。不做无限重连，避免掩盖故障。

#### 3.6 `wait` / `assert_that` / `scroll`

```python
rpa.wait("browser/erp/list/加载完成", state="appear", timeout_ms=30_000)
rpa.wait("browser/erp/list/加载中", state="disappear")
rpa.assert_that("browser/erp/list/订单行", "count_at_least", value=1)
rpa.assert_that("browser/erp/list/保存按钮", "enabled")
rpa.scroll("down", 600)                       # 滚轮
rpa.scroll("browser/erp/list/第20行")          # 滚动到元素可见
```

`assert_that` 支持：`exists` / `not_exists` / `visible` / `hidden` / `enabled` /
`disabled` / `text_contains` / `text_equals` / `value_equals` / `count` /
`count_at_least`；超时抛 `AssertionFailed`（与 `LocateTimeout` 区分）。

#### 3.7 集合增强

```python
rows = rpa.query("browser/erp/list/订单行")
pending = rows.filter(has_text="待处理")
for handle in pending.iter(mutation_safe=True):
    rpa.click(handle)

texts = rows.texts(scroll_collect=True)   # 虚拟滚动：滚动收集
```

`scroll_collect` 会滚动最近的滚动容器（无则滚窗口），按文本去重——**完全相同的两行会
合并**，这是该快路径的已知限制，逐项处理仍用 `nth(i)`。

#### 3.8 多标签与 iframe

```python
rpa.switch_tab(url="dynamic_page")          # 或 title= / index=
rpa.click("browser/erp/list/编辑")
```

```yaml
context:
  frame_path: "#outer > iframe.inner"       # 或 ["#outer", "iframe.inner"]
```

逐层 `frame_locator`，支持嵌套，无需 `switch_to_frame`。

### 4. 文件级变更

**新增**

| 文件 | 内容 |
|------|------|
| `src/elementrpa/cli.py` | typer CLI：6 个 `lib` 子命令 |
| `src/elementrpa/paths.py` | 项目根 ↔ `library/` 解析（API/CLI 共用） |
| `tests/test_cli.py` | 9 项：list/tree/audit/export/import/skip/损坏包/rename/缺库 |
| `tests/test_export_import.py` | 13 项：往返、重映射+跨元素引用、截图改名、三种冲突、校验和/路径/清单拒收 |
| `tests/test_browser_extras.py` | 14 项：URL 守卫、wait/assert、filter、虚拟滚动、嵌套 iframe、多标签、重连、截图、scroll |
| `poc/browser_poc/virtual_list.html` | 60 行虚拟滚动测试页 |
| `poc/browser_poc/frame_page.html` / `outer_frame.html` / `inner_frame.html` | 两层 iframe 测试页 |

**修改**

| 文件 | 变更 |
|------|------|
| `library/library.py` | `export` / `import_` / `ImportResult` / `group_title` / `rename_group` / `create_target(screenshot=)` / `attach_screenshot` / `ref_of` |
| `drivers/browser.py` | URL 守卫、重连、`use_tab`/`tabs`、`frame_path`、`wait`/`assert_that`/`scroll`/`screenshot`、`filter`/`scroll_collect` |
| `actions/api.py` | 门面新增 `wait`/`assert_that`/`scroll`/`screenshot`/`switch_tab`/`tabs`；`ElementProxy` 同步 |
| `core/errors.py` | `ContextMismatch`、`AssertionFailed`（并补回误删的 `ActionFailed`） |
| `core/models.py` | `BrowserContext.strict_url`、`frame_path: str \| list[str]`、`frame_selectors` |
| `picker/app.py` | 抓取入库写截图；默认分组 `browser/抓取` → `browser/grab`（原值违反 ASCII 规则，保存必失败） |
| `pyproject.toml` | `elementrpa` 入口；版本 0.2.0 |

### 5. 验证结果

```
$ uv run pytest -q
98 passed in 40.77s

$ uvx ruff check src tests examples poc
All checks passed!
```

关键实测：

- 虚拟滚动：初始仅渲染 13 行 → `texts(scroll_collect=True)` 收集 **60/60**；
- 嵌套 iframe：`frame_path=["#outer", "#inner"]` 输入后读回「帧内文本」；
- URL 守卫：在 `dynamic_page.html` 上点 `test_page.html` 的元素 → `ContextMismatch`；
- 导入重映射：5 个元素 id 全部改名，`strategies[].ref` 与截图文件名同步，`audit` 干净。

### 6. 已知限制

1. BR-02 的"杀掉 Chrome 再启动"场景**未自动化**（会中断用户浏览器），当前测试覆盖
   `close() → locate()` 的重连路径；建议发布前手工做一次重启验证。
2. `texts(scroll_collect=True)` 按文本去重，完全相同的行会合并。
3. `overwrite` 只允许同分组同 id；跨分组同 id 会报错，请用 `merge`。
4. 桌面 / 图片 driver 仍未实现（v0.3.0 / v0.4.0），对应元素只能存储、不能执行。
5. `frame_path` 只接受 CSS 选择器；xpath 定位 iframe 需自行转成 CSS 或等后续扩展。

### 7. 升级步骤

```bash
uv sync                                  # 注册新的 elementrpa 命令
uv run elementrpa lib audit              # 确认库健康
uv run elementrpa lib list               # 确认元素可读
```

无需迁移库文件；旧元素如因 URL 守卫失败，按 §2 处理。

---

## v0.1.x · 2026-11-29（浏览器基线）

**范围**：浏览器元素库从"能跑通"推进到"可日常使用"的第三轮迭代。
**主题**：参数化定位 · 验证高亮 `2s` 自动消失 · 存储路径 ASCII 化 · 对象式访问 API。
**验证**：`62 passed`（单元 + 真实 Chrome 集成 + GUI 闭环），`ruff` 0 告警。

---

### 1. 概览

| # | 变更 | 类型 | 是否破坏兼容 |
|---|------|------|------|
| A | 参数化定位（`{{name}}` 占位符、多参数、`match` 通配模式、XPath 引号安全） | 新功能 | 否（纯增量） |
| B | 浏览器验证高亮 2 秒后自动清除 | 行为变更 | 否 |
| C | 元素库**存储路径强制 ASCII**，中文保留在 `name` / `_group.yaml.title` | **破坏性** | **是** |
| D | 对象式访问 `lib.browser.poc.login.登录按钮` / `rpa.elements...click()` | 新功能 | 否（纯增量） |

> 升级前请先读 **§2 破坏性变更与迁移**。

---

### 2. 破坏性变更与迁移（升级前必读）

#### 2.1 分组目录必须是 ASCII

- 规则：目录名匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$`；元素文件名固定 `tgt_NNNNNN.yaml`。
- 校验点：库扫描（`_load_file`）、`create_target`、GUI「新建分组」。
- 影响：**含中文目录的旧库会在加载时直接抛 `LibraryError`**（错误信息含违规片段与改法），
  不再静默加载。
- 中文去哪了：元素 `name` 字段（不变）+ 新增 `_group.yaml` 的 `title` 字段。

```
library/browser/poc/                 # 目录：ASCII
├── _group.yaml                      # title: PoC 验证        ← 中文显示名
├── login/
│   ├── _group.yaml                  # title: 登录表单
│   ├── tgt_000001.yaml              # name: 登录按钮（中文，字段内）
│   └── shots/tgt_000001.png
├── tasks/
└── orders/
```

#### 2.2 引用字符串中的分组段变为 ASCII

```diff
- rpa.click("browser/采购系统/登录页/登录按钮")
+ rpa.click("browser/purchase/login/登录按钮")      # 分组 ASCII，元素名仍可中文
```

#### 2.3 迁移步骤

```bash
# 1) 目录改名（示例）
mv "library/browser/采购系统"      "library/browser/purchase"
mv "library/browser/purchase/登录页" "library/browser/purchase/login"

# 2) 给每个分组写中文标题
printf '# 分组元信息\ntitle: 采购系统\nnote: ""\n' > library/browser/purchase/_group.yaml
printf '# 分组元信息\ntitle: 登录页\nnote: ""\n'   > library/browser/purchase/login/_group.yaml

# 3) 批量替换脚本/文档里的旧引用
grep -rl "browser/采购系统" --include="*.py" . \
  | xargs sed -i 's#browser/采购系统#browser/purchase#g'

# 4) 重新加载验证
uv run elementrpa-picker --project .
```

> 迁移工具尚未提供（可后续加 `elementrpa lib rename-group`）；目前按上面 4 步手工完成。

---

### 3. 功能变更明细

#### 3.1 参数化定位（A）

**数据结构**（`core/models.py`）

```yaml
params:
  - name: order_no
    label: 订单号
    example: SO-20261129-002     # 仅 GUI 试值，runtime 不拿它顶替
    default: null                # 可选：固定值场景
    required: true
strategies:
  - engine: xpath
    value: "//tr[td[1][normalize-space()='{{order_no}}']]//button[normalize-space()='编辑']"
```

**渲染**（新增 `core/render.py`）：`resolve` 之前替换，引擎层永远看不到占位符。

- `{{name}}`、`{{name|兜底文本}}`；可出现在任意策略值（含 role 的 dict）。
- **多参数**：一次传入、各自独立替换；缺失时**一次报全**（`MissingParam.missing` 列表）。
- **XPath 引号安全**：占位符被引号包裹时连同引号整体替换——值为 `O'Brien` 自动改用
  双引号字面量，两种引号都有则生成 `concat('a', "'", 'b"c')`，避免 `''值''` 语法错误。

**调用方式**（`actions/api.py`）

```python
rpa.click("browser/poc/orders/订单行-编辑按钮", params={"order_no": "SO-20261129-002"})
rpa.read ("browser/poc/orders/订单行-状态",   params={"order_no": "SO-20261129-002"})

# 绑定一次、复用多次
row = rpa.target("browser/poc/orders/订单行-编辑按钮", order_no="SO-20261129-002")
rpa.click(row)

# 多参数
rpa.read("browser/poc/orders/订单行-按客户与状态",
         params={"customer": "苏州乙公司", "status": "待处理"})
```

**`match` 匹配模式**（`Strategy.match`，可选；不写 = 引擎原生行为）

| 引擎 | `exact` / `contains` | `glob` | `regex` |
|------|------|------|------|
| `text` / `label` / `placeholder` / `role`(name) | ✅ | ✅ | ✅ |
| `css` | — | ❌ | ❌（用 `[id^=]` / `[id$=]` / `[id*=]`）|
| `xpath` | — | ❌ | ❌（用 `contains()` / `starts-with()`）|

```yaml
- engine: text
  value: "*公司"
  match: glob          # * 任意串，? 单字符，锚定整串
- engine: text
  value: "^SO-2026112\\d-00[12]$"
  match: regex
```

> 浏览器仅实现 XPath 1.0，**没有 `matches()` 函数**；`css`/`xpath` 上写 `match` 会在该策略
> 报 `ActionFailed` 并降级到下一条（不中断整条链）。

**GUI**：详情面板新增「参数试值」区——按 `params` 声明生成输入框；编辑稿里出现但未声明的
占位符也会列出（标注"保存时自动登记"），保存时自动补 `ParamSpec`。

#### 3.2 验证高亮改为 2 秒自动消失（B）

- `HIGHLIGHT_MS = 2000`（`picker/app.py`）；`highlight()` 后 `root.after` 调
  `locator.hide_highlight()`。
- 连续验证会先 `after_cancel` 旧定时器，避免"旧定时器把新高亮提前关掉"。
- `shutdown()` 取消定时器并主动熄灭残留高亮。
- 原因：Playwright 的高亮走 **CDP Overlay**（不是 DOM 节点），不主动 `hide_highlight()`
  会一直停在页面上。

#### 3.3 对象式访问（D）

```python
# 形态一：路径字符串（不变）
rpa.click("browser/poc/login/登录按钮")

# 形态二：对象属性链 —— 元素库.分组.元素
rpa.lib.browser.poc.login.登录按钮                  # -> Target（纯数据）
rpa.elements.browser.poc.login.登录按钮.click()      # -> ElementProxy（带动作）
rpa.elements.browser.poc.login.用户名输入框.input("admin")
rpa.elements.browser.poc.orders["订单行-编辑按钮"].bind(order_no="SO-001").click()

# 形态三：下标（名称含 "-" / 空格，或与分组方法同名时）
rpa.lib.browser.poc.orders["订单行-编辑按钮"]
rpa.lib.browser.poc.login.target("登录按钮")

# 形态四：id（回放日志 / 重命名免疫）
rpa.click(rpa.lib.get("tgt_000001"))
```

- `GroupView`：`groups()` / `targets()` / `all_targets()` / `target()` / `len()` / `in`。
- `ElementProxy`：`click` / `input` / `read` / `query` / `bind`，其余属性透传给 `Target`。
- `rpa.click(proxy)` 也可直接使用（`_resolve` 接受代理）。
- 找不到时给出上下文错误：`browser/purchase has no child named 'nope';
  groups=['login'] targets=[...]`。

---

### 4. 文件级变更

#### 新增

| 文件 | 说明 |
|------|------|
| `src/elementrpa/core/render.py` | 占位符渲染、`xpath_literal`、`MissingParam` 判定、`undeclared_params` |
| `tests/test_render.py` | 渲染单测 14 项（多参数、引号、默认值、match 默认值） |
| `tests/test_params_integration.py` | 参数化集成测试 11 项（真实 Chrome） |
| `library/browser/poc/orders/tgt_000007.yaml` | 单参数行锚点（订单行-编辑按钮） |
| `library/browser/poc/orders/tgt_000008.yaml` | 同参数状态单元格（订单行-状态） |
| `library/browser/poc/orders/tgt_000009.yaml` | **双参数**（客户 + 状态 → 订单号） |
| `library/browser/poc/orders/tgt_000010.yaml` | 通配符示例（`*公司` / 正则） |
| `library/browser/poc/*/_group.yaml` ×4 | 分组元信息（中文 `title`） |
| `poc/browser_poc/dynamic_page.html` | 动态订单表（4 行，供参数化验证） |
| `poc/params_demo.py` | GUI 参数化演示（自动选中 + 填值 + 验证） |
| `poc/capture_bmp.py` | 零依赖窗口截图工具（ctypes → BMP） |
| `examples/params_quickstart.py` | 参数化端到端示例 |
| `docs/CHANGELOG.md` | 本文 |

#### 修改

| 文件 | 变更 |
|------|------|
| `core/models.py` | `MatchMode`、`ParamSpec`、`Strategy.match`、`Target.params` |
| `core/errors.py` | 新增 `MissingParam` |
| `core/__init__.py` | 导出新模型与渲染函数 |
| `drivers/browser.py` | `locate/click/input/read/query` 支持 `params`；`match` 四种模式；`_glob_to_regex`（不用 `fnmatch.translate`，其 `\Z` JS 不支持） |
| `actions/api.py` | `ElementProxy`、`RPA.elements`、`RPA.el()`、`params` 透传 |
| `library/library.py` | ASCII 分组校验（`check_group_path`/`_check_group_segments`）；`GroupView`；`child_groups/child_targets/leaves_under`；`update_target(params=)` |
| `library/__init__.py` | 导出 `GroupView` |
| `picker/app.py` | 参数试值区；`HIGHLIGHT_MS` + 自动清除；新建分组走 ASCII 校验 |
| `picker/__main__.py` | 新增 `--select <ref>` 启动后自动选中元素 |
| `tests/test_library.py` | fixture 改 ASCII 分组；新增 ASCII 拒绝、对象访问、分组遍历、报错信息 4 项 |
| `tests/test_browser_integration.py` | 路径更新；新增对象 API 测试 |
| `tests/test_picker_gui_integration.py` | 路径更新；新增高亮自动清除测试 |
| `tests/test_grab.py` | 分组字符串更新 |
| `examples/browser_quickstart.py` | 路径更新；追加对象调用演示 |
| `examples/params_quickstart.py` | 路径更新；追加 `bind().click()` 演示 |
| `docs/DESIGN.md` | §5.2 参数化/多参数/match 矩阵；§9.1 ASCII 规则；§9.2/§9.2.2 四种引用形态与对象视图；§10.4 高亮时长 |
| `docs/PROGRESS.md` | 决策记录 + 里程碑 + 测试数 |
| `library/browser/**`（存量） | `PoC验证/登录表单` → `poc/login`、`任务列表` → `poc/tasks`、`订单列表` → `poc/orders` |

---

### 5. 验证结果

```bash
uv run pytest -q
# 62 passed

uvx ruff check src tests examples poc
# All checks passed!

uv run python examples/params_quickstart.py
# SO-20261129-001: 待处理 -> 已编辑 (engine=xpath, matched=1)
# SO-20261129-003: 待处理 -> 已编辑 (engine=xpath, matched=1)
# SO-20261130-004: 待处理 -> 已编辑 (engine=xpath, matched=1)
# 未处理行 SO-20261129-002 当前状态: 待处理
# 对象调用后状态: 已编辑
```

GUI 实测状态栏：`验证通过：匹配 1 个 · 命中策略 #0 (xpath) · 参数 1 个 · 52ms`。

---

### 6. 已知限制

1. `css` / `xpath` 不支持 `match`；浏览器无 XPath 2.0 的 `matches()`。
2. 结构化重写策略链时，**紧贴 `strategies:` 的 YAML 注释可能丢失**（ruamel 能力边界）；
   维护笔记建议写文件头部。
3. 参数值统一按 `str()` 处理，不做类型转换（数字/日期格式化请在调用侧完成）。
4. 分组改名无自动迁移工具；旧中文目录需按 §2.3 手工迁移。
5. `GroupView` 的属性访问要求名称是合法 Python 标识符；含 `-` 用下标。
6. 桌面 / 图片 driver 仍未实现，`kind=desktop|image` 的元素只能存储、不能验证。

---

### 7. 后续建议

- `elementrpa lib` CLI（`export/import/audit/list/tree/rename-group`）——目前这些能力只有库层
  方法与 GUI 入口，缺命令行通道。
- 抓取对话框增加「把选中片段设为参数」按钮：抓到 `id="row-8823"` 时一键生成 `{{order_no}}`。
- 桌面 driver（pywinauto/UIA）与图片 driver（OpenCV + mss），补齐三库。
