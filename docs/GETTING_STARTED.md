# 上手教程：从抓一个元素到跑通流程

> 目标读者：第一次用 elementRPA 的人。读完应该能自己抓元素，并在代码或流程里用起来。
> 相关文档：元素模型与动作语义见 `DESIGN.md` §2–§6，流程与报告见 §16，打包与路径见 §21。

## 0. 一句话说清全流程

```
抓取（GUI 选择器） → 存成 YAML（library/…） → 用引用串调用 → 代码 / 流程 / CLI 执行
```

元素抓一次就不用再管；之后所有动作都只认那个引用串。

## 1. 准备

### 1.1 源码环境

```bash
uv sync
uv run elementrpa --version      # 应打印 0.8.0 或更高
uv run elementrpa-picker         # GUI 选择器
```

### 1.2 便携版（v0.7.0 起）

解压后先跑一次，它会建库骨架、部署扩展、注册 native host：

```bash
elementrpa.exe setup
```

然后按它打印的提示，在 `chrome://extensions` 手动加载一次扩展（详见
`EXTENSION_INSTALL.md`）。这一步只能在浏览器里点，程序代劳不了。

**打开选择器的第一件事是选项目目录**（v0.8.0 起）：弹框默认停在上次用过的目录，
回车即进入；选一个新目录则会当场建出空库并加载。库就在你选的那个目录下的 `library\`。

```
上次的项目（%LOCALAPPDATA%\elementRPA\picker-last.json）
   ↓ 预填到目录框
选目录 ──取消──> 用默认目录照常打开
   ↓
有 library\ ? ──没有──> 新建空库（状态栏：「新建空元素库」）
   ↓ 有
加载（状态栏：「已加载 N 个元素」）
```

不想每次选：`elementrpa-picker.exe --project "D:\我的项目"` 直接进。

### 1.3 准备一个"能被抓取"的浏览器 ⚠️

**抓取走 CDP，要求 Chrome 带调试端口**，这跟扩展无关：扩展是给执行用的，抓取不经过它。

```bash
elementrpa chrome
```

它会用独立 profile 起一个 Chrome，开好 `127.0.0.1:9222`，**不影响你日常用的浏览器**。

> 为什么必须独立 profile：Chrome 136 起拒绝在默认 profile 上开 `--remote-debugging-port`
> （日志会写 `DevTools remote debugging requires a non-default data directory`），
> 参数被静默忽略，端口根本不打开。这是浏览器的安全设计，绕不过去。

**执行**则三种通道都行，见 §5.4。

## 2. 五分钟：先跑一个现成元素

仓库自带一套 PoC 元素（`library/browser/poc/`），先确认链路通：

```python
from elementrpa import RPA

with RPA(browser="auto") as rpa:          # auto = CDP → native → HTTP 依次探测
    rpa.goto("file:///.../poc/browser_poc/test_page.html")   # 换成你本机的绝对路径
    print(rpa.count("browser/poc/login/登录按钮"))            # 匹配数
    rpa.click("browser/poc/login/登录按钮")
    print(rpa.transport)                   # 实际用了哪条通道
```

跑通了再开始抓自己的。

## 3. 抓元素

### 3.1 启动

```bash
uv run elementrpa-picker                  # 源码：启动时弹目录框
uv run elementrpa-picker --project .      # 源码：直接开当前目录，不弹框
elementrpa-picker.exe                     # 便携版：弹目录框，默认上次的目录
```

弹框里选中（或新建）一个项目目录后，选择器会自动检查 `<目录>/library`：没有就建空库，
有就加载。界面左侧是库树，右侧是选中元素的属性、策略链和操作按钮。

### 3.2 浏览器元素

1. 确保 Chrome 已经用 `elementrpa chrome` 起来（§1.3）
2. 左上角 **浏览…** 选项目根目录（含 `library/`）
3. **新建分组**，例如 `browser/我的站点`（目录名必须 ASCII，中文标题写在 `_group.yaml` 的 `title` 里）
4. 点 **抓取: 浏览器**
5. 切到目标页面，鼠标移到元素上会高亮，点击它
6. 右侧出现候选策略（role / text / css / xpath…，每个都带匹配数）→ 按命中数挑一个 →
   **验证（编辑稿）**（会在页面上画框 2 秒）→ **应用并保存**

### 3.3 桌面元素

1. 点 **抓取: 桌面**，有 3 秒倒计时
2. 把鼠标移到目标控件上点一下
3. 选择器会用 Win32 定窗口 + 「rect 包含点、面积最小」取控件，生成 `app`（窗口标题/进程名）
   和 UIA 策略链
4. 同样先 **验证** 再 **应用并保存**

> 桌面验证的红框是**鼠标穿透、不抢焦点**的，可以一边验证一边操作目标软件。

### 3.4 图片元素

1. 点 **抓取: 图片**，进入全屏框选
2. 框住要识别的区域
3. 模板按**当前屏幕缩放**命名（如 `指令搜索框_100.png`），同一个元素可以在 100% / 125% / 150%
   各抓一次，运行时会按 DPI 自动挑对应变体

### 3.5 抓完的文件长什么样

每个元素一个 YAML，落在 `library/<kind>/<分组>/tgt_数字.yaml`：

```yaml
# library/browser/poc/login/tgt_000001.yaml
id: tgt_000001
name: 登录按钮
kind: browser
expect: one                      # one: 唯一命中；many: 集合
tags: [PoC, 登录]
context:
  url_pattern: "file://*/poc/browser_poc/test_page.html*"   # 错页守卫
strategies:                      # 从上往下试，首个命中生效
  - engine: role
    value: { role: button, name: 登录 }
  - engine: text
    value: 登录
  - engine: css
    value: "#login-btn"
```

**策略链是核心**：上面那条最好的语义定位先试，失败才降级。抓取时自动生成的候选就是按这个顺序排列的。

## 4. 引用元素：三种写法

| 写法 | 例子 | 说明 |
|---|---|---|
| **路径** | `"browser/poc/login/登录按钮"` | `kind/分组/name`，最常用，流程 YAML 只能用这种 |
| **id** | `"tgt_000001"` | 写死不变；元素改名后仍可用 |
| **对象链** | `rpa.elements.browser.poc.login.登录按钮` | 有补全、能跳转，适合脚本 |

三种完全等价：

```python
rpa.click("browser/poc/login/登录按钮")
rpa.click("tgt_000001")
rpa.elements.browser.poc.login.登录按钮.click()
```

> 分组**目录名**必须是 ASCII（`login` / `orders`），但元素 `name` 可以是中文，引用时用中文。

## 5. 执行：三种方式

### 5.1 Python 脚本

```python
from elementrpa import RPA

with RPA(browser="auto") as rpa:
    rpa.goto("https://example.com/login")
    rpa.input("browser/poc/login/用户名输入框", "tanhao")   # target 在前，文本在后
    rpa.click("browser/poc/login/登录按钮")
    print(rpa.read("browser/poc/orders/用户名"))

    # 等待与断言
    rpa.wait("browser/poc/login/地图链接", state="appear")
    rpa.assert_that("browser/poc/login/登录按钮", "exists")

    # 集合（元素需 expect: many）
    rows = rpa.query("browser/poc/orders/客户-通配匹配")
    for i in range(rows.count()):
        print(rows.nth(i).text)
```

> 上面除了 `goto` 的网址，其余引用都在仓库自带的 PoC 元素里真实存在，可以逐个对着
> `library/browser/poc/` 核对。

方法一览（`target` 都可以是上表三种写法之一）：

| 方法 | 说明 |
|---|---|
| `click(target, *, button="left", double=False, timeout_ms=None, params=None)` | 点击 |
| `input(target, text, *, clear=True, timeout_ms=None, params=None)` | 录入（CJK 安全，走 Playwright fill） |
| `read(target, *, timeout_ms=None, params=None)` | 读值或可见文本 |
| `count(target, ...)` | 命中数 |
| `wait(target, state="appear")` | 等出现 / 消失 |
| `assert_that(target, condition, *, value=None)` | 断言 `exists` / `visible` / `count` … |
| `query(target) → BrowserCollection` | 惰性集合，`.count()` / `.nth(i)` |
| `screenshot(target)` | 元素截图，返回 PNG bytes |
| `goto(url)` | 导航当前标签页 |

用 `with` 会自动关连接；也可以手动 `rpa.close()`。

### 5.2 流程 YAML

不写代码，把步骤写进 `library/flows/登录.yaml`：

```yaml
name: 登录
description: 打开登录页 → 填用户名 → 提交 → 断言处理按钮的数量与预期一致
vars:
  username: tanhao
defaults:
  timeout_ms: 5000
  retry:
    times: 1
    interval_ms: 500
steps:
  - id: go
    action: goto
    url: "https://example.com/login"
  - id: user
    action: input
    target: browser/poc/login/用户名输入框
    text: "{{username}}"
  - id: submit
    action: click
    target: browser/poc/login/登录按钮
  - id: count_actions
    action: count
    target: browser/poc/tasks/处理按钮
  - id: check
    action: assert_that
    target: browser/poc/tasks/处理按钮
    condition: count
    value: "{{steps.count_actions.matched}}"
```

步骤结果可以用 `{{steps.<步骤 id>.matched}}` 引用 —— 上面前一步数出来的值，后一步拿去断言。

可用动作：`click` / `input` / `read` / `count` / `wait` / `assert_that` / `screenshot` /
`scroll` / `goto` / `sleep`（后两个不需要 `target`）。

### 5.3 CLI 执行 + 数据驱动

```bash
elementrpa run 登录                          # 用 vars 里的默认值
elementrpa run 登录 --var username=lisi      # 覆盖变量
elementrpa run 登录 --data rows.csv          # 每行跑一次
elementrpa run 登录 --data rows.xlsx --sheet 订单 --limit 5
```

`--data` 会给每行写一份报告，失败行带截图，整体退出码非 0。报告默认写进 `reports/`。

### 5.4 三条浏览器通道怎么选

| `browser=` | 需要什么 | 适用 |
|---|---|---|
| `"cdp"` | Chrome 带调试端口（`elementrpa chrome`） | 能力最全 |
| `"extension"` | 扩展 + `elementrpa bridge serve` | 不想改 Chrome 启动方式 |
| `"native"` | 扩展 + `elementrpa native install` | 同上，且不要端口（最快） |
| `"auto"`（默认） | — | 依次探测 CDP → native → HTTP，第一个通的就用 |

注意：**抓取只走 CDP**，另外两条通道只影响执行。所以抓元素时一定要有调试端口。

## 6. 参数化

### 6.1 元素内占位符 —— 同一个元素复用到多处

策略值里写 `{{占位符}}`，调用时传 `params`：

```python
# 元素里的策略写成 value: "{{menu}}"，同一个元素就能点不同菜单项
rpa.click("browser/我的站点/菜单项", params={"menu": "订单管理"})
```

```yaml
# 元素 YAML 里的策略
strategies:
  - engine: text
    value: "{{menu}}"
```

> `我的站点` 只是占位，表示你要自己抓的那个分组；仓库里没有这个元素。

### 6.2 流程变量

流程顶部 `vars` 定义，步骤里用 `{{名字}}`，运行时用 `--var` 覆盖。

### 6.3 数据驱动

`--data rows.csv` 时，CSV 的列名就是变量名，每行执行一次流程。

## 7. 命令速查

```bash
# 环境
elementrpa chrome                    # 起带 9222 调试端口的 Chrome（独立 profile）
elementrpa setup                     # 首次安装：建库 + 部署扩展 + 注册 host
elementrpa native info               # 扩展通道是否在线

# 库
elementrpa lib list                  # 列出所有元素
elementrpa lib tree browser          # 树形查看分组
elementrpa lib audit                 # 体检：坏策略、缺模板、重名
elementrpa lib export browser/poc -o poc.zip
elementrpa lib import poc.zip --group browser/shared/poc
elementrpa lib rename-group browser/poc/login browser/poc/signin

# 执行
elementrpa run <流程名> [--var k=v] [--data rows.csv]

# 桌面 / 图片
elementrpa desk windows              # 枚举窗口
elementrpa desk dump -w 影刀          # 导出控件树（-w 按窗口标题子串匹配）
elementrpa img match image/poc/指令搜索框 --json   # 未命中退出码 1
```

## 8. 排障

| 现象 | 原因与处理 |
|---|---|
| `端口未就绪` / 连接被拒 | Chrome 没带调试端口。先 `elementrpa chrome`；检查是不是日常 Chrome 占着 9222 |
| 抓取时页面没反应 | 同上 —— 抓取必须连 CDP 通道 |
| **扩展装好了还是抓不到元素** | **扩展只服务「执行」，抓取走 CDP，跟扩展无关**。真机复核：Chrome 已在跑、扩展卡片显示 0.4.0，但进程没有 `--remote-debugging-port`、9222 未监听 → 选择器连不上。改用 `elementrpa.exe chrome` 起的独立 profile，在那个新窗口里打开目标页再抓；Chrome 136+ 不允许日常默认 profile 开调试端口 |
| `找不到元素` / `LocateTimeout` | 打开选择器看策略链命中数；多半是策略写太死，加一条 `text` 或 `css` 兜底 |
| 元素在别的页面上匹配到了 | 给元素补 `context.url_pattern`（错页守卫会抛 `ContextMismatch` 而不是乱点） |
| 桌面元素报"缺少 window_title" | 元素缺 `app`，重抓一次或手工补 |
| 图片在 125% 缩放下失效 | 在该缩放比例下再抓一次模板（会生成 `_125` 变体），运行时按 DPI 自动挑 |
| 便携版 `library root does not exist` | v0.8.0 起不会出现了：启动先选目录，缺库就当场建。若仍见到（旧版本），跑 `elementrpa.exe setup` 或在提示里确认建库 |
| 升级后 `--version` 还是旧的 | v0.7.0 已修（改用定名 `_version.txt`）。更干净的做法：删掉 `_internal\` 再解压，**别删 `library\`** |

## 9. 下一步

- 元素库的组织方式、策略链优先级、集合与兜底：`DESIGN.md` §2–§6
- 流程、重试、报告格式：`DESIGN.md` §16
- 浏览器三条通道与能力差异：`DESIGN.md` §19–§20
- 打包与升级：`DESIGN.md` §21
- 待办与版本规划：`ROADMAP.md`
