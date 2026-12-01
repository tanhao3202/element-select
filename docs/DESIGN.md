# elementSelect RPA — 核心设计：Locator Schema 与 Action 层

> 状态：设计稿（v0.1），待用户审阅。本文不含任何可执行代码，仅为数据结构与接口契约的定义。

## 1. Target 统一信封（三库通用外壳）

元素库中每一条记录 = 一个可定位目标（Target）。无论哪种库，公共信封一致。
**存储格式为 YAML**（§2~§4 的策略字段以结构示意展示，实际存储同为 YAML）：

```yaml
id: tgt_000001
name: 登录页-用户名输入框
kind: browser                  # browser | desktop | image
created_at: "2026-11-29T04:00:00+08:00"
tags: [登录流程, ERP]
aliases: []                    # 重命名后的旧名兼容（可选，见 §9.2.1）
capture:
  screenshot: shots/tgt_000001.png
  app_version: "Chrome 130 / ERP v2.3"
  note: 抓取器自动记录采集环境，便于失效追溯
strategies: []                 # 定位策略链（见 §2~§4）
expect: one                    # one | many —— 匹配语义（many = 集合型元素，见 §5.1）
params: []                     # 参数声明：动态值用 {{name}} 引用（见 §5.2）
# 注释区：维护笔记（调优历史 / 失效原因，程序改写时保留）
```

`strategies` 是**定位策略链**：按序尝试、首个命中即返回、全部失败抛 `LocateTimeout`。
这是"选元素还是选图片"的实现基础——不是二选一，而是链式降级。

## 2. 浏览器元素库 schema（kind = browser）

```json
{
  "kind": "browser",
  "context": {
    "url_pattern": "https://erp.example.com/login*",
    "strict_url": true,
    "frame_path": null,
    "shadow_host_path": null
  },
  "strategies": [
    { "engine": "role",   "value": { "role": "textbox", "name": "用户名" } },
    { "engine": "text",   "value": "用户名" },
    { "engine": "css",    "value": "#login-form input[name='username']" },
    { "engine": "xpath",  "value": "//input[@id='username']" },
    { "engine": "image",  "ref": "tgt_000042" }
  ],
  "assertions": [
    { "type": "visible" },
    { "type": "enabled" }
  ]
}
```

设计要点：

- **selector 引擎顺序即优先级**：role/text 语义化、最抗 DOM 重构；css/xpath 兜底；
  最后可挂图片策略（引用图片库 target id）形成跨库降级。
- **url_pattern 限定作用域（v0.2.0 已生效）**：定位前校验当前页；不匹配抛
  `ContextMismatch`（**不降级、不误点**）。匹配规则：含 `*` / `?` 按 glob 全串匹配，
  否则以 `scheme://host/path` 为前缀域（`/orders` 覆盖 `/orders/42?tab=1`）。
  有意跨页的元素设 `strict_url: false` 关闭守卫。
- **iframe 穿透（v0.2.0 已实现）**：`frame_path` 是从外到内的选择器列表；字符串用
  `>` 分隔（`"#outer > iframe.inner"`），列表形式等价。driver 逐层 `frame_locator`，
  无需 `switch_to_frame`。
- **shadow_host_path** 字段保留（尚未强制校验）。
- **assertions 声明前置条件**：action 执行前统一校验，避免"点了但控件 disabled"的假成功。

## 3. 桌面元素库 schema（kind = desktop）

```json
{
  "kind": "desktop",
  "app": {
    "process_name": "EXCEL.EXE",
    "window_title": "影刀应用设计器",
    "window_re": ".*订单管理.*",
    "window_class": "XLMAIN",
    "launch": "excel.exe /订单模板.xltx"
  },
  "strategies": [
    { "engine": "uia_automation_id", "value": "btnSubmit" },
    { "engine": "uia_automation_id",
      "value": { "automation_id": "myAppsView", "class_name": "MyApps2View" } },
    { "engine": "uia_name",         "value": "提交订单" },
    { "engine": "uia_class_name",   "value": "Button" },
    { "engine": "uia_control_type", "value": "Edit" },
    { "engine": "uia_path",         "value": "Window[0]/Button[3]" },
    { "engine": "image",            "ref": "tgt_000043" }
  ],
  "sap": null
}
```

### 定位引擎（5 个）

| 引擎 | 值形态 | 语义 | 何时用 |
|------|--------|------|--------|
| `uia_automation_id` | str 或 dict | AutomationId 精确匹配；dict 为 AND 组合 | **首选**：开发者显式设置，唯一性最好 |
| `uia_name` | str | UIA Name 精确匹配 | 次选：语言/主题变化会失效 |
| `uia_class_name` | str | 控件类名（`Button` / `TextBox`） | 消歧：同一 id 被多个控件复用时 |
| `uia_control_type` | str | UIA 控件类型（`Edit` / `Text` / `Button`） | 按类型取控件（如「第一个输入框」） |
| `uia_path` | str | 层级路径，两种写法见下 | 兜底：前四者都不唯一时 |

`uia_automation_id` 的 dict 形态支持这些键（全部 AND）：

```yaml
- engine: uia_automation_id
  value: { automation_id: myAppsView, class_name: MyApps2View }
```

**路径两种写法都接受**：`Window[0]/Button[3]`（DESK-01 dump 产出）与
`pane>tab>button#3`（早期写法）。解析统一为「control_type + 同级序号」，
`[n]` 与 `#n` 等价，分隔符 `/` 与 `>` 等价。

### SAP 子类型（桌面库内的特殊 driver）

```json
{
  "kind": "desktop",
  "app": {
    "process_name": "saplogon.exe",
    "window_re": "SAP GUI"
  },
  "sap": {
    "connection": "PRD",
    "transaction": "VA01",
    "element_id": "wnd[0]/usr/ctxtVBAK-AUART",
    "type": "ctxt"
  }
}
```

设计要点：

- **AutomationId 优先、Name 兜底**：Name 随语言/主题变化，AutomationId 工程更稳。
- **窗口定位独立于控件定位**：`app.window_title`（子串）→ `window_re`（正则）→
  `process_name` 逐级匹配，先锁定窗口（缓存句柄），再在窗口子树内找控件。
  多条命中时取第一个，并在 `ActionResult` 里注明匹配数。
- **多条件组合用 dict**：实测影刀把同一个 `automation_id` 用在不同控件上
  （`MyApps2View` / `DevelopedAppView` 都叫 `myAppsView`），单条件会歧义；
  dict 形态把 `class_name` / `control_type` / `name` 作为附加约束。
- **SAP 走 Scripting API 而非 UIA**：`element_id` 直接对应 `session.findById()`；
  归桌面库管理但路由到独立 driver（pywin32）。
- **launch 字段可选**：目标软件未运行时按此拉起（RPA 流程的第一步常是"打开应用"）。

## 4. 图片库 schema（kind = image）

```json
{
  "kind": "image",
  "capture": {
    "dpi_scale": 1.0,
    "resolution": [1920, 1080],
    "theme": "light",
    "rect": [86, 506, 281, 540]
  },
  "strategies": [
    {
      "engine": "template",
      "value": {
        "templates": [
          { "file": "tpl/login_btn_100_light.png", "threshold": 0.85, "scale": 1.0 },
          { "file": "tpl/login_btn_125_light.png", "threshold": 0.85, "scale": 1.25 }
        ],
        "grayscale": true,
        "region": [0.5, 0.2, 1.0, 0.8],
        "multi": false
      }
    }
  ]
}
```

### 两个引擎，语义不混（IMG-01 定稿）

| 引擎 | 归属 | 值形态 | 语义 |
|------|------|--------|------|
| `template` | **图片库内部** | `dict`（见上） | 屏幕截图与模板做匹配，返回 rect / score |
| `image` | 浏览器 / 桌面策略链**末尾** | `ref: tgt_xxx` | 跨库兜底：前序引擎全失败后借图片库定位（IMG-02） |

早期草案把两者都叫 `image`，实测建模时立刻冲突：`Strategy` 对 `image` 强制要求 `ref`，
而库内匹配需要的是模板列表。拆开后「本库匹配」与「跨库引用」各自有唯一形态，
校验规则也各自成立（`template` 必须带 `templates`，`image` 必须带 `ref`）。

`template.value` 的字段：

| 字段 | 必填 | 默认 | 含义 |
|------|------|------|------|
| `templates` | ✅ | — | 变体列表，至少 1 项 |
| `templates[].file` | ✅ | — | **相对元素 YAML 所在目录**的路径（`tpl/x.png`） |
| `templates[].threshold` | | `0.85` | 单变体阈值，覆盖策略级 `threshold` |
| `templates[].scale` | | `null` | 该变体抓取时的系统缩放（100% = 1.0） |
| `grayscale` | | `true` | 先转灰度再匹配（抗主题色差、快 3 倍） |
| `region` | | `null` | `[x1, y1, x2, y2]` **相对**屏幕比例，只在该区域内搜索 |
| `multi` | | `false` | 是否允许返回多个命中（对应库层 `expect: many`） |
| `hint` | | `true` | 只搜 `capture.rect` 附近，拒绝别处的疑似同款（§13.6） |

**变体选择规则**（`pick_variant`，纯函数）：按当前 `scale` 精确匹配的变体优先；
没有精确匹配时按 |Δscale| 升序取**全部**变体依次尝试（宁可多跑一次，也不要直接判失败）。
`scale` 为 `null` 的变体视为「通用」，永远入选且在精确匹配之后。

**多命中去重**：`multi: true` 时同一目标可能匹配出相邻的重叠框，用 NMS
（IoU > 0.3 视为重复，保留 score 最高者）去重；`multi: false` 只取全局最高分。

**坐标一律物理像素**：`mss` 抓的是物理像素，与 UIA 的 `rect` 同一坐标系；
高亮叠层再做逻辑像素换算（§10.4），调用方拿到的始终是物理坐标。

设计要点：

- **多模板变体**：同一目标按 DPI（100%/125%/150%）与主题（深/浅）存多张模板，
  运行时按当前环境选模板，先做候选集过滤再匹配。
- **region 相对裁剪**：只在屏幕相对区域内搜索（左上角坐标 + 宽高比例），提速 + 抗误匹配。
- **`capture` 记录 `dpi_scale` / `resolution` / `theme`**：换机器不匹配的第一嫌疑就是
  DPI 不一致，没这组字段排障只能靠猜（复用 `Capture`，不另开 `capture_env`）。
- **OCR 暂不做**（`ocr_text` 引擎）：模板因动态渲染不稳定时才需要，属后续增量，
  不影响 schema——多引擎链本来就是「失败才往下走」。

## 5. Action 语义层接口契约（伪签名）

```
click(target, *, button="left", double=False, timeout=10s, params=None) -> ActionResult
input(target, text, *, mode="clipboard"|"keyboard", clear=True, timeout=10s, params=None) -> ActionResult
read(target, *, timeout=10s, params=None) -> str
count(target, *, timeout=10s, params=None) -> int                        # 当前匹配数
wait(target, *, state="appear"|"disappear"|"enabled"|"disabled"|"stable", timeout=30s, params=None) -> None
assert_that(target, condition, *, value=None, timeout=10s, params=None) -> None
scroll(target_or_direction, amount=500) -> None
query(target, *, timeout=10s, params=None) -> ElementCollection   # 集合查询（见 §5.1）
screenshot(target, *, timeout=10s) -> bytes                       # 元素截图（抓取溯源）
switch_tab(*, title=None, url=None, index=None) -> None           # 多标签页
```

**按 kind 分派**：以上动作接收 `browser` / `desktop` / `image` 目标，由 `target.kind`
路由到对应驱动：

| 动作 | browser | desktop | image |
|------|---------|---------|-------|
| `click` / `input` / `read` / `count` | CDP | UIA | 仅 `click` / `count`（像素没有读写语义） |
| `screenshot` | 元素截图 | 按 UIA `rect` 裁屏 | 按命中 `rect` 裁屏（未命中截全屏） |
| `wait` | 全部 state | 仅 `appear` / `disappear` | 仅 `appear` / `disappear` |
| `assert_that` | 全部 condition | `exists` / `not_exists` / `visible` / `count` / `count_at_least` | 同桌面 |
| `query` / `scroll` / `switch_tab` | CDP | `UnsupportedAction` | `UnsupportedAction` |

不支持的动作与选项一律**报错，不静默降级**：桌面/图片把 `enabled`、`text_equals`
这类需要语义的条件直接拒收，并在消息里列出"支持哪些"。详见 §11.7、§13 与 §16。

### 5.1 集合型元素与循环操作（多目标场景）

RPA 高频需求（表格逐行处理、列表逐个点击）需要「先取列表、再循环」。设计约定：

- **`expect: many` 声明集合语义**（§1 信封字段）：同一 target 合法匹配多个元素，
  验证时 N>1 不算歧义（§10.4）。
- **`query()` 返回惰性集合**，不返回句柄快照：

```
ElementCollection:
    count() -> int                 # 当前匹配数（每次实时查询）
    nth(i) -> Handle               # 每次按最新 DOM 重新 resolve（防 stale）
    iter(mutation_safe=False)      # 逐项惰性产出；True 时反向遍历防索引漂移
    texts(scroll_collect=False)    # 批量读取；True 时滚动收集虚拟列表全量文本
    filter(has_text=None, has_not_text=None) -> ElementCollection
```

- **`assert_that` 支持的 condition**：`exists` / `not_exists` / `visible` / `hidden` /
  `enabled` / `disabled` / `text_contains` / `text_equals` / `value_equals` /
  `count` / `count_at_least`（轮询至超时，失败抛 `AssertionFailed`）。
- **`texts(scroll_collect=True)` 的已知限制**：按文本去重，完全相同的两行会合并为一条；
  这也是它只作为"批量读取快路径"、不替代逐项 `nth(i)` 的原因。
  终止条件为**连续两轮「容器不再滚动且没有新增文本」**（v0.2.x 加固）：只判断"滚不动"
  会把上一屏尚未渲染完的行漏掉。

- **循环安全模式（写入设计，driver 实现须遵守）**：
  - 边遍历边删除场景：禁止用 `range(count)` 正序索引（删除会致索引漂移）；
    推荐 `while count(): nth(0)` 或反向遍历 —— 由 `iter()` 的 `mutation_safe=True`
    参数自动选择策略。
  - 虚拟滚动 / 分页列表：`texts()` 支持 `scroll_collect=True`（滚动收集全量文本），
    循环操作则按"取一批、处理、再取"的批次模式进行。
- **集合元素在 GUI 的验证反馈**：`expect: many` 时显示「匹配 N 个 · 可循环操作」（绿），
  `expect: one` 时 N>1 才是歧义警告（黄）。

执行管线（所有 action 统一）：

```
resolve(target) → 句柄（BrowserElementHandle | DesktopElementHandle | ScreenPoint）
  → 校验 assertions → 执行动作 → （可选）验证动作后状态 → ActionResult
```

- **resolve 是唯一多态分叉点**：上层（流程编排 / 录制回放）完全不感知三库差异。
- **input 的中文默认走剪贴板模式**（clipboard + Ctrl+V），键盘模式仅用于快捷键场景。
- **ActionResult** 统一记录：耗时、命中的策略序号（可观测性：统计哪级策略常命中，
  反哺库的调优）、失败快照路径。

### 5.2 参数化元素（属性值是变化值时怎么定位）

有些元素的属性值天然随数据变化：表格每行的 id、订单号、日期、动态生成的 name。
处理原则是**先分辨它是哪一种变化**，再选策略——不要一开始就给值加通配符：

| 情形 | 例子 | 正确做法 |
|------|------|------|
| **值有业务含义、每次不同** | 订单行 `id="row-SO-20261129-002"`、客户名 | **参数化**：把变化段写成 `{{param}}`，运行时注入 |
| **值是随机噪声**（无业务含义） | `id="el_8f3a2c"`、`class="css-1x9k"` | **不要用它**：换语义锚点（role/text/label）或相对结构 |
| **只有一部分变化** | `placeholder="请输入 SO-20261129-002"` | **参数化 + `match: glob/regex`** |
| **整行/整块同构** | 20 行都有「编辑」按钮 | **行锚点 + 参数**：先按行首列文本锁定行，再取行内按钮 |

**机制（已实现）**：Target 增加 `params` 声明，策略值里用 `{{name}}` 占位；
**渲染发生在 resolve 之前**，引擎层永远看不到占位符。

```yaml
id: tgt_000007
name: 订单行-编辑按钮
kind: browser
expect: one
params:
  - name: order_no
    label: 订单号
    example: SO-20261129-002
    required: true
    description: 表格首列文本，用于锁定具体一行
strategies:
  # 行锚点：先按首列文本锁定行，再取该行按钮——订单号变了只换参数，不换元素
  - engine: xpath
    value: "//tr[td[1][normalize-space()='{{order_no}}']]//button[normalize-space()='编辑']"
  - engine: xpath
    value: "//tr[td[1][contains(normalize-space(),'{{order_no}}')]]//button"
```

```python
rpa.click("browser/poc/orders/订单行-编辑按钮", params={"order_no": "SO-20261129-002"})
rpa.read("browser/poc/orders/订单行-状态", params={"order_no": "SO-20261129-002"})

# 绑定一次、复用多次（同一行连续操作）
row = rpa.target("browser/poc/orders/订单行-编辑按钮", order_no="SO-20261129-002")
rpa.click(row)
```

- **缺参数不留悬念**：未提供且无默认值时抛 `MissingParam`（列出缺哪些、已声明哪些），
  不静默退化成 `{{order_no}}` 字面量去撞页面。
- **默认值**：`params[].default` 供「固定值」场景使用；`example` 只用于 GUI 试值，
  runtime 绝不拿 example 顶替（避免"看起来能跑"的假成功）。
- **占位符可写在任意策略值里**（含 role 的 dict：`{role: button, name: "删除-{{row}}"}`）。
- **保存即自描述**：GUI 保存时把编辑稿里出现的、未声明的占位符自动登记为 ParamSpec。

**多参数**：`params` 支持任意个数，一次传入、各自独立替换（同一策略里可同时出现多个）：

```yaml
params:
  - name: customer
    label: 客户
    example: 苏州乙公司
  - name: status
    label: 状态
    example: 待处理
strategies:
  - engine: xpath
    value: "//tr[td[2][normalize-space()='{{customer}}'] and td[3][normalize-space()='{{status}}']]/td[1]"
```

```python
rpa.read("browser/.../订单行-按客户与状态", params={"customer": "苏州乙公司", "status": "待处理"})
rpa.click(ref, params={"customer": c, "status": s})     # 循环里逐行喂不同组合
```

- **缺失一次性报全**：两个都缺 → `MissingParam: needs parameter(s): customer, status`，
  不会「先报一个、改完再报下一个」。
- **参数可跨策略复用**：同一条链里第 1 条用 `{{a}}`、第 2 条用 `{{a}}{{b}}` 均可。
- **XPath 引号安全**：占位符被引号包住时（`td='{{name}}'`），渲染会**连同引号整体替换**
  为合法 XPath 字面量——值含 `'` 自动改用双引号，同时含两种引号则生成
  `concat('a', "'", 'b"c')`，不会产生 `''值''` 这类语法错误。

**match 修饰（匹配模式）** —— 值只能部分确定时使用：

```yaml
- engine: text
  value: "SO-*-003"
  match: glob        # * 任意串，? 单字符；锚定整串
- engine: text
  value: "^SO-2026112\\d-00[12]$"
  match: regex       # 原生正则（Playwright 在页面上下文编译）
- engine: label
  value: 用户名
  match: exact       # 精确相等（避开 get_by_text 默认子串匹配）
- engine: role
  value: {role: button, name: 处理}
  match: contains    # 显式声明"子串匹配"（默认行为，写出来更自证）
```

适用矩阵（通配符不是万能的，看引擎）：

| 引擎 | `exact` / `contains` | `glob` | `regex` |
|------|------|------|------|
| `text` / `label` / `placeholder` / `role`(name) | ✅ | ✅ | ✅ |
| `css` | — | ❌ | ❌（用属性选择器 `[id^=...]` / `[id$=...]` / `[id*=...]`）|
| `xpath` | — | ❌ | ❌（用 XPath 1.0 函数：`contains()` / `starts-with()` / `normalize-space()`）|

- 未写 `match` = 引擎原生行为（向后兼容既有元素库）。
- 在 `css` / `xpath` 上写 `match` 会在该策略上报 `ActionFailed`（策略链继续降级下一条）
  ——浏览器只实现 XPath 1.0，**没有 `matches()` 函数**，正则只能走 `text/role` 引擎。

**GUI 支撑**：详情面板的「参数试值」区按声明生成输入框（未声明的占位符也会显示并
标注「保存时自动登记」），填值后点【验证（编辑稿）】即按真实替换结果试匹配，
状态栏给出「匹配 N 个 · 命中策略 · 参数 N 个 · 耗时」。

## 6. 错误分类与重试语义
| 异常 | 含义 | 默认处置 |
|------|------|------|
| `LocateTimeout` | 策略链全部失败 | 重试至 timeout，失败后截图留证 |
| `ContextGone` | 窗口/标签页消失 | 尝试按 app.launch / url 重拉起（可配置） |
| `ActionFailed` | 定位成功但动作未生效（如 disabled） | 不重试，直接报错 |
| `EnvironmentMismatch` | DPI/主题与模板环境不符 | 自动换对应模板变体重试 |
| `MissingParam` | 参数化元素缺少必需的 `{{name}}` 值 | 不重试，立即报错（列出缺失与已声明参数）|

## 7. PoC 验收标准（Definition of Done）

### PoC-A 浏览器（路径 A，M1）

- [ ] Chrome 以 `--remote-debugging-port=9222` + 独立 `user-data-dir` 启动成功
- [ ] `connect_over_cdp` attach 成功，能枚举已打开的 tab
- [ ] 在已存在页面上执行 click / input，结果可被页面状态验证（非盲点）
- [ ] 记录：Chrome 版本（确认 ≥136 时的参数行为）
- 产出物：`poc/browser_poc/`（启动脚本、验证脚本、本地测试页、结果记录）

### PoC-B 桌面（M2）

- [ ] pywinauto(UIA) 枚举目标业务软件窗口并输出控件树
- [ ] 通过 AutomationId / Name 定位一个真实控件并 invoke 成功
- [ ] 量化：控件树遍历耗时（评估缓存策略必要性）
- 产出物：`poc/desktop_poc/` + 一份控件树 dump 样本

### PoC-C SAP（M3）

- [ ] 确认服务器 `sapgui/user_scripting` 状态（**需要 BASIS 配合，风险最前置**）
- [ ] win32com 连接 SAP GUI → 拿到 session → findById 读取一个字段值 → 写回验证
- 产出物：`poc/sap_poc/` + 连接参数记录

## 8. 阶段路线图

| 阶段 | 内容 | 产出 | 状态 |
|------|------|------|------|
| P0 | 方案与设计 | ARCHITECTURE / DESIGN / PROGRESS | ✅ 完成 |
| P1 | 三个 PoC（A→B→C） | poc/ 三个子目录 + 验证记录 | 待批准启动 |
| P2 | 内核：Locator 抽象 + 三 driver + Action 层 | src/ 分层实现 + 单测 | 未开始 |
| P3 | 抓取器（code-gen / UIA Inspector 集成 / 截图框选） | 抓取工具 + 库文件格式落地 | 未开始 |
| P4 | 流程编排与运行报告（步骤级日志 + 失败截图） | Runner + Report | 未开始 |
| P5 | 浏览器路径 B 扩展桥 + 打包分发 | Chrome 扩展 + NM host | 未开始 |

P2 起的 src/ 分层（预告，届时细化）：

```
src/elementrpa/
├── core/          # Target / Strategy / Action 接口与错误体系
├── drivers/       # browser / desktop / image / sap 四个 driver
├── library/       # 三库的存储与检索（JSON 文件起步，可换 SQLite）
├── actions/       # 语义层实现
└── runner/        # 流程执行与报告
```

## 9. 元素库实现设计：存储与引用

### 9.1 存储形态（v0：文件系统 + YAML，不引入数据库）

**位置约定**：每个项目的元素库固定存放在**该项目根目录下的 `library/` 文件夹**——
`RPA()` 默认加载该位置（可显式覆盖参数，但约定优先，杜绝随处乱放）。

**记录格式：YAML**（相对 JSON 的决定性优势：**支持注释**——元素调优笔记、失效原因、
维护历史直接写在记录里；ruamel.yaml round-trip 改写不丢注释）。

```
library/                              # 项目根/library —— 元素库唯一合法位置
├── browser/                          # 一级固定：kind（driver 路由 + schema 校验依据）
│   └── purchase/                     # 二级起：自定义分组（**目录名 ASCII**，任意深度嵌套）
│       ├── _group.yaml               # 分组元信息（title 可写中文：登录表单 / 负责人 / 说明）
│       ├── _index.yaml               # 分组索引：name → tgt_id（可重建，非权威）
│       ├── login/
│       │   ├── tgt_000001.yaml       # 一个元素一条记录（schema 见 §1~§4，name 可中文）
│       │   └── shots/tgt_000001.png  # 采集截图（人读 + 溯源）
│       └── orders/
│           └── tgt_000002.yaml
├── desktop/
│   └── finance/
└── image/
    └── common/
        ├── tgt_000201.yaml
        └── tpl/*.png                 # 模板变体（DPI × 主题）
```

元素记录样例（YAML——注释即维护笔记）：

```yaml
# tgt_000001.yaml
id: tgt_000001
name: 采购登录账号框
kind: browser
tags: [采购系统, 登录]
aliases: []                      # 旧名兼容（可选）
capture:
  screenshot: shots/tgt_000001.png
  app_version: "Chrome 130"
  captured_at: 2026-11-29
context:
  url_pattern: "https://erp.example.com/login*"
strategies:
  - engine: role
    value: { role: textbox, name: 用户名 }
  - engine: text
    value: 用户名
  - engine: css
    value: "#login-form input[name='username']"
assertions:
  - { type: visible }
# ---- 维护笔记（YAML 注释，程序改写时保留）----
# 2026-12-01: role 策略命中率 98%，css 仅旧版页面兜底
```

设计要点：

- **kind 是唯一固定层级**（browser / desktop / image），用于路由到 driver 和决定 schema
  校验规则；**其余层级完全自定义**，支持任意深度嵌套——按业务系统 / 按流程 / 按页面
  组织均可。
- **存储路径强制 ASCII**：分组目录名必须匹配 `[A-Za-z0-9][A-Za-z0-9._-]*`，元素文件名固定
  `tgt_NNNNNN.yaml`。理由：跨平台/zip/git/CLI 不踩编码坑，`tar`、CI、日志都能直接用。
  **中文不丢**：元素的 `name` 字段、`_group.yaml` 的 `title` 都支持中文（显示层）。
  违规目录在加载期直接报错（错误信息指出违规片段与改法），不做静默兜底。
  例：目录 `login` + `_group.yaml` 里 `title: 登录表单`。
- **组织与定位解耦**：应用定位信息（浏览器 `url_pattern`、桌面 `process_name`、SAP
  `connection` 等）都在 Target 记录内部字段（§2 §3），**不依赖目录名**——分组改名、
  移动元素不破坏定位能力。
- **文件粒度：单元素单文件（推荐）**：重命名 / 调优 / 抓取写入是文件级原子操作，
  git diff 一次变更一目了然，删除一个元素 = 删一个文件。备选「单分组单文件」浏览
  方便，但元素一多 diff 噪音大、抓取器整文件重写有并发冲突——**集中浏览交给工具**
  （CLI 的 `lib list / tree` 输出视图），不靠文件聚合。
- **二进制独立子目录**（shots/ tpl/）：YAML 保持纯文本，diff 干净。
- **YAML 风险与对策**：①缩进错误 → 加载期 pydantic 严格校验（报错定位到行）；
  ②YAML 1.1 布尔陷阱（no/yes/on/off 被解析为 bool）→ 字符串值一律加引号 + 类型
  校验兜底；③解析性能 → 见下条与 §9.3 编译缓存；④**注释保留边界（实测）**：
  ruamel round-trip 能保留文件头部/字段旁注释（改值、加字段均安全），但**结构性
  重写序列（strategies 增删/替换）会丢失紧贴该段的注释**——维护笔记建议写在文件头部
  （GUI 界面已提示）。
- **运行时性能（YAML vs JSON 量化结论）**：单元素文件（~2KB）解析耗时 JSON ≈0.05ms、
  YAML ≈1~2ms——差一个数量级，但两者都只发生在**首次加载**（懒加载 + LRU）；
  运行时真正的大头是定位动作本身（CDP 查询 DOM / UIA 遍历控件树 / 截图模板匹配，
  毫秒~秒级），文件解析在端到端耗时中占比 <1%。**格式选择以人因价值（注释）为准，
  运行时效率交给缓存层**（见 §9.3），两层解耦。
- **`_index.yaml` 只做导航加速**，运行时以目录扫描为准（索引缺失可重建）。
- **SQLite 演进时机**：元素过万、或需要按 tag / 名称模糊检索 / 并发写时再迁移；
  Target schema 不变，仅换存储引擎与 Library 实现内部。

### 9.2 Python 引用形态（四种，全部指向同一 Target 对象）

```python
from elementrpa import RPA

rpa = RPA()

# 形态一：路径式字符串 = kind / 分组路径 / 名称（存储 ASCII，元素名可中文）
rpa.click("browser/purchase/login/用户名输入框")
rpa.input("browser/purchase/login/用户名输入框", "admin")

# 形态二：对象属性链（推荐日常使用：IDE 自动补全、拼写错误立刻报错）
rpa.lib.browser.purchase.login.用户名输入框              # -> Target（纯数据）
rpa.elements.browser.purchase.login.用户名输入框         # -> ElementProxy（带动作）
rpa.elements.browser.purchase.login.用户名输入框.input("admin")
rpa.elements.browser.purchase.orders["订单行-编辑按钮"].bind(order_no="SO-001").click()

# 形态三：下标引用（名称含 - / 空格 / 与分组方法同名时用）
rpa.lib.browser["purchase"]["login"]["用户名输入框"]
rpa.lib.browser.purchase["login"]["用户名输入框"]

# 形态四：id 引用（回放日志 / 精准定位，永不受重命名影响）
rpa.click(rpa.lib.get("tgt_000001"))
```

#### 9.2.2 对象视图（GroupView / ElementProxy）

- `lib.browser` / `lib.desktop` / `lib.image` 返回 **`GroupView`**；任意深度的分组都可以
  用属性链下钻，叶子返回 `Target`。
- `rpa.elements` 是**绑定会话的同构视图**，叶子返回 **`ElementProxy`**（`click` / `input`
  / `read` / `query` / `bind`；其余属性透传给 `Target`，所以 `el.name` 依然可用）。
- 名称不是合法 Python 标识符（含 `-`、空格）或与 `groups()/targets()/target()/ref`
  同名时，用 `group["名称"]` 或 `group.target("名称")`。
- 找不到时的报错自带上下文：`AttributeError: browser/purchase has no child named 'nope';
  groups=['login'] targets=[...]`，不用翻文档猜。
- `GroupView` 同时提供 `groups()` / `targets()` / `all_targets()` / `len()` / `in`，可用于
  写"遍历某分组下所有元素"的脚本。

### 9.2.1 重命名与移动（用户需求）

```python
# 重命名：更新记录 name 字段 + 分组索引，热重载后立即生效
rpa.lib.rename("browser/purchase/login/用户名输入框", "采购登录账号框")
rpa.click("browser/purchase/login/采购登录账号框")      # 用新名调用

# 移动分组：定位不受影响（组织与定位解耦）
rpa.lib.move("browser/purchase/login/采购登录账号框", "browser/prod/login")
```

重命名语义：

- **id 永不变**：形态三（id 引用）与历史回放日志永远不受重命名影响。
- **旧名默认失效**：Target 信封预留可选 `aliases` 数组，旧名可登记为别名保持向后
  兼容；不登记则强制引用方更新（避免别名无限膨胀）。
- **同分组内名称唯一**：违反在加载期报错，不把歧义留到运行时。
- **trade-off**：形态一（字符串引用）与重命名天然耦合。流程脚本建议把常用引用
  变量化一处定义（`LOGIN = "browser/purchase/login/用户名输入框"`），重命名后只改一处。


### 9.3 加载器（ElementLibrary）职责

1. **懒加载 + 缓存（两层）**：第一层内存 LRU（进程内，Target 按需加载）；
   第二层**库编译缓存**——首次全库扫描后把 Target 字典编译为单一缓存文件
   （`.cache/library.bin`，git ignore），此后启动 = 一次文件读入；各 YAML 的 mtime
   作为失效键（stat 校验极快），仅变更文件局部重编译。效果：N 次文件 IO + N 次
   YAML 解析 → 1 次读缓存。抓取器 / rename / move 写入后自动重编译。
   （缓存层与存储格式解耦：JSON 存储同样受益。）
2. **热重载**：文件 mtime 变化即失效缓存（重命名 / 手改 YAML 立即生效，注释保留）。
3. **唯一性约束**：同分组内名称唯一（重名在加载时报错，而非运行时歧义）。
4. **结构规范校验**：加载期校验 kind 一级合法、文件命名规范（`tgt_*.yaml`）、
   schema（pydantic）——不合规即报错定位，防止手工乱放。
5. **导入导出**：见 §9.5（标准化唯一通道）。
6. **健康检查**：提供 `rpa.lib.audit()`——扫描全库，报告截图缺失 / 模板文件不存在 /
   策略链为空 / 别名指向失效 / 结构漂移（疑似手工拷贝）等坏记录。

### 9.4 抓取器 = 库的写入口

三库各配一个抓取器（浏览器 Playwright codegen 增强 / 桌面 UIA 点选 / 图片框选），
**所有元素记录默认经抓取器产生**（自动补全 capture 环境信息，存入用户指定的自定义
分组）；手工编辑 YAML 是合法的调优手段（含写注释），但结构性操作（建组 / 迁移 /
导入导出）应走标准化工具。

### 9.5 导出 / 导入（跨项目复用）—— 标准化唯一通道

**原则：库的迁移与共享必须经标准化工具（CLI / API 同一实现），禁止手工拷贝
`library/` 目录**——手工拷贝无法保证 id 全局唯一、跨元素引用一致与结构规范；
`audit()` 会检出此类结构漂移。

API 形态：

```python
# 导出：分组（或整库）打包 zip——YAML + shots/ + tpl/ 资产自洽
rpa.lib.export("browser/purchase", "purchase_lib.zip")

# 导入：在另一个项目挂到指定分组下
rpa.lib.import_("purchase_lib.zip", group="browser/shared/purchase")
```

CLI 形态（typer 驱动，供脚本 / CI / 不写代码的同事使用）：

```
elementrpa lib export browser/purchase -o purchase_lib.zip
elementrpa lib import purchase_lib.zip --group browser/shared/purchase
elementrpa lib audit
elementrpa lib list / tree / rename / move / new-group
```

- **导出包结构**：原目录结构 + `manifest.yaml`（包格式版本、元素清单、文件 SHA256
  校验和、导出时间）——导入先验完整性，损坏即拒收。
- **id 重映射（导入的关键设计）**：导入时检测与目标库 id 冲突 → 整包 id 映射到
  新 id 段，并**同步更新包内跨元素引用**（如浏览器元素策略链中的
  `{engine: "image", ref: "tgt_xxx"}` 及 aliases）→ 导入后引用关系无损。
- **冲突策略（v0.2.0 实现）**：
  - `merge`（默认，安全）：与目标库冲突的 id **整包重映射**到新 id 段，包内
    `strategies[].ref`、`capture.screenshot` 文件名同步改写；同名元素自动追加
    ` (2)` 后缀。**不丢任何已有数据**，重复导入得到一份副本。
  - `skip`：id 或同名冲突的元素跳过，其余按原 id 导入；全部跳过时返回"0 导入 / N 跳过"
    而非报错。
  - `overwrite`：**仅同一分组内同 id** 直接覆盖（保留 id 与文件位置）；id 存在于其他分组
    或同名不同 id 时报错并提示改用 merge——避免制造重复 id / 重名。
- **导入事务性**：先校验 manifest + 全部 SHA256 与文件清单（多/少文件都拒收），再在
  `library/.import-<uuid>/` 暂存，逐文件 `os.replace` 并备份原文件；写盘失败回滚新建文件、
  恢复备份。校验阶段失败不产生任何写入。
- **capture 环境随包迁移**：采集时间 / DPI / 应用版本等溯源信息一并带走。

## 10. GUI 元素选择器（ElementPicker）

> 即路线图 P3「抓取器」的完整形态：**元素库管理 + 抓取 + 验证高亮**，一体化桌面工具。

### 10.1 功能清单（用户需求）

1. 打开 / 选择项目目录 → 查看其 `library/` 元素库（树形浏览）
2. 元素五操作：**查看 / 抓取 / 保存 / 修改 / 删除**（修改含重命名、策略链编辑、
   YAML 源码编辑——注释保留）
3. 分组管理：新建分组 / 重命名分组 / 导入 / 导出
4. **验证元素**：按策略链实际 resolve；验证存在 → **高亮元素区域**；状态栏提示
   **匹配到的元素个数**、命中策略序号、耗时

### 10.2 界面布局（三栏 + 状态栏）

```
┌──────────────────────────────────────────────────────────┐
│ 工具栏: 项目目录 · [抓取:浏览器] [抓取:桌面] [抓取:图片] · 导入导出 · 刷新 │
├────────────┬─────────────────────────────────────────────┤
│ 元素库树     │ 元素详情 / 编辑                                 │
│ ▾ browser  │  元信息（id / kind / 采集时间）                  │
│  ▾ purchase  │  策略链表（引擎 · 值 · 实时匹配数 · 勾选启用）      │
│    ▾ login │  YAML 源码编辑（mono 字体，注释保留）             │
│ ▾ desktop  │  [验证元素] [保存] [删除]                         │
│ ▾ image    │  截图预览（capture.screenshot）                  │
├────────────┴─────────────────────────────────────────────┤
│ 状态栏: ✓ 验证通过 · 匹配 1 个元素 · 命中策略 #1 (role) · 320ms  │
└──────────────────────────────────────────────────────────┘
```

### 10.3 技术选型（高亮与 GUI 界面分开决策）

**A. 屏幕高亮（已定）：Tkinter 叠层，零第三方依赖。**

- 实现（`picker/highlight.py` 的 `ScreenHighlighter`）：四条细边框 + 一块半透明填充的
  无边框置顶 `Toplevel` 窗口（overrideredirect + topmost + alpha），2 秒后自动销毁。
- 关键认知：**高亮是独立的视觉层，与界面框架解耦**——浏览器/桌面/图片元素共用同一
  组件，只需给出屏幕矩形。
- 备选（记录在案）：ctypes 调 Win32 分层透明窗（`WS_EX_LAYERED|TRANSPARENT` +
  `SetLayeredWindowAttributes`）——若将来 GUI 换框架或需要逐帧更新再采用。
- `SetProcessDpiAwareness` / 坐标换算在 desktop driver 阶段统一处理（浏览器元素
  高亮走 Playwright 原生 `locator.highlight()`，不占屏幕坐标）。

**B. GUI 界面框架（已定）：Tkinter（标准库，零依赖）。**

- `ttk.Treeview` 做库树（browser/desktop/image 分组着色）、`ttk.Notebook` 做
  详情/YAML 双视图、`Text` + mono 字体做 YAML 源码编辑（保留注释）、`ttk.Button`
  触发验证/保存/删除。
- 界面朴素是可接受代价：ElementPicker 是开发期辅助工具，非交付终端用户的产品界面。
- GUI 层与 service 层解耦（按钮调用 `lib.*` 同一批方法）：将来如需升级界面
  （PySide6 / Web UI），内核零改动。
- 备选（记录在案，当前不采用）：PySide6（~150MB，界面最优）、Web UI
  （FastAPI + 浏览器，最灵活但需写前后端）。

### 10.4 三种元素的高亮方案（核心技术点）

| 元素类型 | 高亮实现 | 匹配个数 |
|------|------|------|
| 浏览器 | **Playwright 原生 `locator.highlight()`**（页面内绿色 outline），**2 秒后自动 `hide_highlight()` 清除** | `locator.count()` |
| 桌面（UIA） | UIA 取控件 `BoundingRectangle` → **Tk 叠层（4 条边框 + 半透明填充）画框**（同样 2 秒自动消失） | `count()` |
| 图片 | OpenCV 模板匹配 → 截图预览上标注匹配框（GUI 内展示）+ 同一 Win32 分层窗画屏幕框 | NMS 去重后的匹配点数 |

**高亮时长约定**：`HIGHLIGHT_MS = 2000`（`picker/app.py`）。验证连续触发时先取消上一个
定时器再用新句柄重新计时，避免"旧定时器把新高亮提前关掉"；`shutdown()` 会清理定时器并
主动熄灭残留高亮。之所以要主动清除：Playwright 的 highlight 走 CDP Overlay（不是 DOM
节点），不加 `hide_highlight()` 会一直停在页面上。

验证语义与 §6 对齐：匹配 1 个 = 绿色通过；**匹配 0 个 = LocateTimeout（红）；
匹配 >1 个：`expect: one` → 歧义警告（黄）；`expect: many` → 正常（绿，显示
「匹配 N 个 · 可循环操作」）**——strictness 原则在 GUI 的即时反馈，但集合型元素
（§5.1）不受 strict 限制。

#### 桌面高亮（DESK-04，2026-11-30 实现）

`ScreenHighlighter`（`picker/highlight.py`）给任意屏幕矩形画框，桌面验证用它：

- **预览用宽松定位**：`DesktopDriver.locate_first()` 返回策略链命中**第一个**控件，
  歧义不报错（动作仍要求唯一）。字体/列表类目标顺序稳定，预览够用。
- **DPI**：UIA 的 `rect` 是物理像素，Tk 的 `geometry` 是逻辑像素。`scale_factor()`
  用 `winfo_screenwidth()`（逻辑）与 `EnumDisplaySettings().PelsWidth`（物理）求比值，
  `to_logical_box()` 在画框前换算；125% → 1.25、150% → 1.5，读不到则退化为 1.0。
- **鼠标穿透**：每个叠层窗设 `WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`，
  并在**映射前**生效（先 `withdraw` 设样式，再用 `SetWindowPos(..., SWP_NOACTIVATE)`
  定位显示）。
- **不抢焦点**：Tk 映射新 Toplevel 时必然激活一次，无法从 Tcl 层阻止；因此画完框后
  用 `AttachThreadInput + SetForegroundWindow` 把前台还给原窗口
  （`_restore_foreground()`）。实测：影刀为前台时验证 1 次，焦点回到影刀。
- **定时器互斥**：`_job` 保存 `after` id，`clear()` 先 `after_cancel` 再销毁窗口，
  避免上一次的定时器把新框提前关掉。

**已知代价**：焦点"抢一次再还"，任务栏可能闪一下；彻底消除需要纯 Win32 分层窗
（`CreateWindowExW` + 自绘 WndProc），列为后续优化。

### 10.5 抓取流程（以浏览器为例）

1. 用户点「抓取:浏览器」→ 选择器连接 CDP（路径 A）挂到当前 tab
2. 注入 pick 脚本：鼠标 hover 即时描边候选元素；点击选中 → 回传该元素的
   **多引擎定位候选**（role / text / label / css / xpath）+ 元素截图
3. GUI 弹出候选策略表：每个候选**实时显示匹配数**（count()），按匹配数与引擎
   优先级排序，用户勾选要保存的策略 → 组成策略链
4. 命名 + 选分组 → 保存为 `tgt_*.yaml`（capture 环境自动补全）→ 树即时刷新
5. **元素截图落盘（v0.2.0 已实现）**：入库前按候选策略定位并 `locator.screenshot()`，
   写入 `<分组>/shots/<id>.png`，`capture.screenshot` 指向相对路径；截图失败不阻断入库，
   `audit()` 会把它列为待补项。

桌面抓取（DESK-03，已实现）：3 秒倒计时 → 捕获下一次左键坐标 → `WindowFromPoint`
（Win32，Z 序）定位窗口 → 在窗口 dump 里按「rect 包含该点且面积最小」取控件 →
生成 AutomationId / Name / 类型+类名 / 路径候选。**不使用裸 `ElementFromPoint`**，
原因见 §12.2。图片抓取：框选屏幕区域 → 存模板 + 记录 DPI。

### 10.6 架构关系

- 选择器**复用**库加载器（§9.3）与 driver 层（P2），不另起一套——GUI 只是
  ElementLibrary + drivers 的一个前端。
- CLI（§9.5 的 `elementrpa lib ...`）与 GUI 共用同一 service 层：GUI 按钮调用的
  就是 `lib.rename()` / `lib.export()` 等同一批方法。

### 10.7 检索、体检与状态记忆（ROADMAP UX-02~05）

**A. 搜索过滤（UX-04）**

- 匹配字段：引用路径、`name`、`id`、`tags`、`aliases`、每条策略的 `value`/`ref`，
  以及**所有祖先分组的中文 `title`**（所以搜「登录」能搜到归属「登录表单」的整组元素）。
- 大小写不敏感的子串匹配；结果计数显示为 `命中/总数 个元素`，空结果正常返回空树
  （不报错、不弹窗）。
- 过滤不重建详情：树刷新时用内部标志屏蔽 `<<TreeviewSelect>>`，避免把用户未保存的
  编辑稿覆盖掉。
- `↑`/`↓` 在当前可见元素间移动选中（跳过被过滤掉的分组）；`Esc` 或「清除」恢复全量。

**B. 库操作菜单与体检面板（UX-02）**

- 工具栏「库操作 ▾」= 导出所选分组 / 导出整库 / 导入 zip / 体检——全部调用
  §9.5 的同一批 `export()` / `import_()` / `audit()`，GUI 不复制业务逻辑。
- 导入固定走 `conflict="merge"`（安全重映射，不覆盖现有元素），结果在状态栏汇总
  `导入 N · 跳过 M · 重映射 K`。
- 体检结果落在「库体检」页签：`#` + 问题文本；问题行按首列 id 反查引用，
  **双击跳到对应元素**（该元素被搜索过滤隐藏时自动清空搜索再跳转）。

**C. 界面状态记忆（UX-05）**

- 位置：`<project>/.cache/picker-ui.json`（**不是** `library/`，这是可丢弃的 UI 状态；
  `.cache/` 已在 `.gitignore` 中）。测试用构造参数 `state_path=` 注入临时文件。
- 字段：`version` / `geometry` / `sash` / `columns{idx,engine,value}`。
- 容错：文件缺失、非 JSON、非对象、字段类型不符、数值越界（宽 20~4000，sash 60~8000）
  都只让**该字段**回退默认值，绝不阻止启动；`geometry` 必须匹配 `WxH[+X+Y]` 才会回填。
- 写入：临时文件 + `os.replace()` 原子替换；任何 `OSError` 只返回 `False`，不抛到 GUI。
- 生命周期：启动时读取 → `after_idle` 应用（此时窗口已 realized）→ 关闭时采集并写盘。

**D. 启动：先选项目，再决定建库还是加载**

选择器启动时**不猜**打开哪个库。顺序固定为：

| 步骤 | 规则 |
|---|---|
| 初始目录 | `--project` → 「上次的项目」（`app_dir()/picker-last.json`）→ `data_root()` |
| 目录框 | 无 `--project` 时弹出，`initialdir` 为初始目录；**取消 = 用初始目录照常打开**（不能"点了没反应"） |
| 库判定 | `<目录>/library` 不存在 → `create_skeleton()` 建四组空目录；存在 → 加载 |
| 失败 | 只有**项目目录本身不存在**才报错，且不建任何东西（路径打错的信号） |
| 记忆 | 每次成功打开写回 `picker-last.json`（失败静默，只读介质不能挡住启动） |

- `app_dir()` 与 `data_root()` **必须分开**：`data_root()` 跟着 exe 走（便携包可被复制/移动），
  而"上次的项目"是**这台机器**的偏好；折叠成一个根会让记忆随包复制而错位。
- 选到 `library` 自己也算（不再拼出 `library/library`）。

## 11. 桌面驱动实现（UIA，DESK-01）

**范围**：只读探索——窗口枚举、控件树 dump、句柄缓存。定位与动作（click / input /
read）属 DESK-02，本节不含。

### 11.1 模块与 API

`src/elementrpa/drivers/desktop.py`

| 对象 | 职责 |
|------|------|
| `DesktopDriver.windows(min_width, min_height)` | 枚举可见顶层窗口 → `WindowInfo[]` |
| `DesktopDriver.attach(title/pid/handle, exact=False)` | 绑定一个窗口；句柄命中则复用缓存 |
| `DesktopDriver.dump(max_depth, limit)` | 深度优先遍历 → `(ControlNode[], 耗时秒)` |
| `DesktopDriver.wrapper_of(path)` | 按 path 取回 pywinauto wrapper（DESK-02 用） |
| `Rect` / `WindowInfo` / `ControlNode` | 不可变数据类，`as_dict()` 供 JSON 输出 |
| `format_tree(nodes)` | CLI 缩进渲染 |

```bash
elementrpa desk windows [--json] [--min-size N]
elementrpa desk dump (-w TITLE | --pid N | --handle 0x...) \
    [--max-depth N] [--limit N] [--json]
```

`pywinauto` 惰性导入（`_require_backend()`），非 Windows 或依赖缺失时抛
`DesktopUnavailable` 并给出修复命令，保证 `import elementrpa` 在 Linux/macOS 始终可用。

### 11.2 path 格式与稳定性

`Type[index]` 逐层拼接（`Window[0]/Button[3]/Text[0]`）；`index` 是**同 control_type
兄弟中的序号**，不是全部兄弟序号。同一窗口、同一 UI 状态下重复 dump 得到相同 path，
由 `test_attach_dump_and_paths_are_stable` 固定该契约。

与 §3 的 `uia_path`（`pane>tab>button#3`）语义等价，仅分隔符不同；DESK-02 实现策略时
负责两种写法互转，不要求用户改写已有库。

### 11.3 句柄缓存

类级 `_handle_cache: dict[handle, wrapper]`。`attach()` 先探活（读一次 `process_id`），
存活则复用、失效则剔除重连；进程内反复 attach 同一窗口不重复建立 COM 连接。

### 11.4 性能实测（2026-11-30）

| 对象 | 控件数 | 深度 | 耗时 |
|------|--------|------|------|
| 影刀应用设计器（WPF，真实业务软件） | 200 | 5 | **1109ms** |
| 影刀首页（WPF） | 62 | 5 | 189ms |

门禁 < 2s 满足；`--max-depth` / `--limit` 可进一步压缩。

### 11.5 已知限制

- **`ElementFromPoint` 不可独信**：实测在按钮中心反查返回覆盖层（影刀 `TaskBarView`）。
  DESK-03 抓取必须二次判定——取「rect 包含该点且面积最小」者。
- **AutomationId 可能被复用**：影刀 `myAppsView` 同属 `MyApps2View` 与 `DevelopedAppView`，
  策略需支持 `automation_id + class_name` 组合（DESK-02 扩模型）。
- **窗口坐标会漂移**：`set_focus` 后位置可能变化，rect 不可跨会话缓存。
- **跨权限窗口**：UIPI 下读不到管理员进程的控件树（PROD-04 处理）。
- **非 Windows**：抛 `DesktopUnavailable`；CI 的 Linux 矩阵按 `desktop` marker 排除。

### 11.6 验收证据（DESK-01）

- 影刀应用设计器：`desk dump` 得 200 控件 / 1109ms，含 `automation_id`
  （`IconStudioButton` / `CenterScrollViewer` / `RightPanel_Show_Btn`）、
  `control_type`、`name`、`rect`。
- 测试 9 项全绿：单元 5 项（跨平台：Rect 几何、WindowInfo 序列化、label 优先级、
  树渲染、非 Windows 报错）+ 集成 4 项（Windows / `desktop` marker：窗口枚举、
  dump 与 path 稳定、limit 截断、未知窗口报错）。

### 11.7 定位与动作（DESK-02）

**API**

| 方法 | 返回 | 说明 |
|------|------|------|
| `DesktopDriver.for_target(target)` | `DesktopDriver` | 按 `target.app` 锁窗口：`window_title`（子串）→ `window_re`（正则） |
| `DesktopDriver.locate(target, timeout_ms=5000)` | `DesktopHandle` | 策略链逐条尝试，**只接受唯一命中** |
| `DesktopDriver.count(target)` | `int` | 首个有命中的策略的匹配数，不因歧义抛错 |
| `DesktopDriver.read(target)` | `str` | 取首个命中（只读无副作用），ValuePattern → Name 回退 |
| `DesktopDriver.click(target)` | `ActionResult` | 定位需唯一；InvokePattern → 坐标点击回退 |
| `DesktopDriver.input(target, text)` | `ActionResult` | 定位需唯一；`set_edit_text` → 聚焦 + 按键回退 |

`DesktopHandle` 暴露 `info: ControlNode`、`rect: Rect`、`path`、`strategy`、
`wrapper`（pywinauto 原对象）以及 `read()` / `click()` / `input()`。

**定位规则**

1. 策略按声明顺序尝试，每条策略都在**当前 dump 的控件集合**上过滤。
2. 引擎 → 过滤键：`uia_automation_id`→`automation_id`、`uia_name`→`name`、
   `uia_class_name`→`class_name`、`uia_control_type`→`control_type`；
   `uia_automation_id` 的 dict 形态逐键 AND；`uia_path` 直接查 path 索引。
3. 命中 1 个 → 成功；0 个 → 试下一条；**>1 个 → 视为歧义，不猜**，记录后试下一条。
4. 全部失败且到 deadline → `LocateTimeout`，消息逐条列出 `0 命中` / `歧义 N 个（不猜）`。
5. 重试期间清空缓存重新 dump（界面可能已变），间隔 200ms。

**为什么歧义不猜**：桌面控件常有多个同名/同 id 实例（实测影刀 `IconStudioButton`
一个 id 挂了 5 个控件），取第一个等于"点哪个看运气"。宁可报错让用户加条件。

**动作语义**

- `click`：先 `is_enabled()`，禁用直接 `ActionFailed`；`InvokePattern` 不可用
  （ListItem / Text）时回退 `click_input()` 坐标点击。
- `input`：`set_edit_text()` 优先（不激活窗口）；只读或无 ValuePattern 时
  `set_focus()` + `type_keys()`。
- `read`：`get_value()` 优先，空则 `window_text()`（UIA Name），都空返回 `""`。
- 全部返回 `ActionResult`（`action` / `target` / `engine` / `strategy_index` /
  `matched` / `elapsed_ms`），失败抛 `ActionFailed` 且消息含控件 label。

**窗口最小化**：`locate` / `count` / `read` 理论上可读后台窗口，但最小化窗口报的是
离屏矩形（`-32000`），坐标点击必然失效。因此**在 attach 阶段就判定**，而不是让错误
下沉到动作里：

- 默认 `DesktopDriver.attach(...)` 遇到最小化窗口抛 `WindowMinimized`（消息含窗口标题
  与修复方式）；
- `attach(..., restore=True)` 时由驱动 `restore()` 后再读取几何，返回在屏矩形。

**不默认恢复**——那会抢用户焦点、改动桌面状态。默认报错让调用方显式选择。

实测（2026-11-30，影刀最小化状态）：

```
attach(title="影刀")                -> WindowMinimized
attach(title="影刀", restore=True)  -> rect 52,52,1492,964；dump 65 控件 / 345ms
```

**门面路由（`actions/api.py`）**

`RPA` 按 `target.kind` 分派，脚本无需关心驱动：

| 方法 | `browser` | `desktop` | `image` |
|------|-----------|-----------|---------|
| `click` | CDP 驱动 | UIA 驱动 | `ImageDriver.click`（点 rect 中心，IMG-02） |
| `input` / `read` | CDP 驱动 | UIA 驱动 | 抛 `UnsupportedAction`（像素无读写语义） |
| `count` | locate 后回报匹配数 | `DesktopDriver.count` | `ImageDriver.count`（IMG-01） |
| `wait` / `assert_that` / `query` / `screenshot` / `scroll` | CDP 驱动 | 抛 `UnsupportedAction` | 抛 `UnsupportedAction` |

细节：

- **参数先渲染再传驱动**：`params` 在门面层用 `render_target` 展开，库记录不被改写。
- **驱动按窗口缓存**：同一 `app` 选择器复用同一个 `DesktopDriver`（因此复用同一棵
  控件树 dump）；换窗口时关闭旧驱动。
- **不静默忽略选项**：桌面 `click` 只支持单击，`button="right"` / `double=True`
  直接抛 `UnsupportedAction`，而不是悄悄按左键。
- `DesktopHandle` 可直接传给 `click` / `input` / `read`（已定位过就不必再定位）。

**验收证据（2026-11-30）**

- `tests/test_desktop_locate.py` 14 项（含 3 项最小化行为，纯 fake 跨平台可跑）
- `tests/test_facade_desktop.py` 14 项：路由 5 / 驱动缓存 2 / 护栏 4 /
  库路径串 `rpa.click("desktop/poc/main/提交按钮")` 1 / 真实窗口 1（`desktop` marker）
- （DESK-02 当时）全量 **99 passed / 43 skipped / 12 deselected**，`ruff` 0 告警



## 12. 桌面元素抓取（DESK-03）

目标：点「抓取: 桌面」→ 3 秒倒计时 → 在目标软件上点一下 → 生成候选策略（带匹配数）→ 入库，
`capture` 记录进程名与窗口标题。

### 12.1 流程

```
[抓取: 桌面]
   ├─ 选择器主窗口隐藏（避免自己遮住目标）
   ├─ 顶层小窗显示倒计时 3 → 2 → 1（置顶、无边框、鼠标穿透）
   ├─ 倒计时结束后开始监听左键（Esc 取消，60s 超时）
   ├─ 取得屏幕坐标 (x, y)
   ├─ window_at(x, y)      → 该点所属顶层窗口（Win32 → 句柄 → WindowInfo）
   ├─ attach(handle) + dump() → control_at(x, y) → ControlNode
   ├─ build_candidates(node) → 候选 + 匹配数（就地用当前 dump 计数）
   ├─ GrabDialog 确认（名称 / 分组 / 策略勾选 / 设为参数）
   └─ 写入 library/desktop/<group>/：kind=desktop, app={window_title, process_name}
```

### 12.2 为什么不用裸 `ElementFromPoint`

实测（影刀，2026-11-30）：在 `Application_Create_Btn` 中心调用坐标反查，返回的是覆盖层
`TaskBarView`（Custom），不是目标按钮——UIA 的 `ElementFromPoint` 会命中视觉覆盖层。

因此取控件分两步，各自用更可靠的来源：

1. **窗口**用 Win32：`WindowFromPoint` 按 Z 序返回**真正可见**的窗口，再 `GetAncestor(GA_ROOT)`
   归到顶层；UIA 只在这个窗口内部枚举。
2. **控件**用几何：在 dump 结果里筛「rect 包含该点」，**按面积升序取最小**；面积相同取
   树更深的那个（子控件更具体）。

这条规则被 `_nodes_at()` 固定下来并单测，避免以后又退回裸 `ElementFromPoint`。

### 12.3 候选策略

| 顺序 | 引擎 | 值 | 说明 |
|------|------|----|------|
| 1 | `uia_automation_id` | 字符串 | 开发者显式设置的 id，唯一性最好 |
| 2 | `uia_automation_id` | `{automation_id, control_type}` | 同 id 多实例时消歧（实测影刀 `IconStudioButton` 一个 id 挂 5 个） |
| 3 | `uia_name` | 字符串 | 无 id 时的次选；随语言/主题变化 |
| 4 | `uia_control_type` | `{control_type, class_name}` | 类型 + 类名组合 |
| 5 | `uia_path` | `Window[0]/Button[3]` | 兜底，结构与位置绑定 |

- 匹配数**就地计算**：复用当前 dump 的过滤结果，不再额外遍历 UIA 树。
- 排序：唯一命中优先 → 引擎顺序 → 匹配数升序。
- 自动勾选规则与浏览器一致：**恰好命中 1 个才勾**，其余留给人判断。

### 12.4 多条件值的通用化（§3 扩展）

原契约只允许 `uia_automation_id` 用 dict 做 AND 组合。DESK-03 需要
`{control_type, class_name}`，故**所有 `uia_*` 引擎的 value 都接受 dict**：dict 里出现的
每个键都作为 AND 条件（键限于 `automation_id` / `class_name` / `control_type` / `name`）；
字符串值等价于「该引擎对应的单键」。这是纯扩展，旧写法语义不变。

### 12.5 入库字段

```yaml
kind: desktop
app:
  window_title: 影刀应用设计器 (PC自动化)   # 子串匹配，抓取时的窗口标题
  process_name: ShadowBot.exe              # 诊断用；定位不依赖它
capture:
  app_version: ShadowBot.exe               # 抓取时的进程名
  captured_at: 2026-11-30T11:20:00
  note: GUI 抓取（桌面 pick）· 窗口「影刀应用设计器 (PC自动化)」pid 8124
```

- 桌面截图（`shots/<id>.png`）仍不在抓取范围内：截图能力已随 IMG-01 落地
  （`ImageDriver.save_png` + UIA `rect`），但目前只在图片库里用；桌面元素不写截图，
  `audit` 也不对桌面元素报「截图缺失」。
- `url_pattern` 不适用桌面，不写入。

### 12.6 已知限制

- **只能抓当前屏幕可见的控件**：被遮挡的控件按屏幕坐标抓不到（这本来就是"所见即所点"）。
- **不处理同进程多窗口**：`window_title` 是子串匹配，同名多窗口时后续定位可能选错窗口；
  需要时用 `window_re` 收紧。
- **不做 DPI 归一**：抓取记录的是当时分辨率下的屏幕坐标；`uia_path` 与 `automation_id`
  不受 DPI 影响，`rect` 会。
- **抓取的是"点"**：点在两个控件的间隙时会取到最近的祖先（面积最小的包含者），
  这通常就是用户想点的区域容器。



## 13. 图片驱动实现（IMG-01）

目标：给定一张或多张模板截图，在**当前屏幕**上找出它在哪、有多像，输出物理像素矩形。
图片驱动与浏览器/桌面驱动零耦合，可按 `scale` 变体适配 DPI。

### 13.1 依赖与分层

| 层 | 依赖 | 职责 |
|----|------|------|
| 抓屏 | `mss` | 全屏 BGRA（物理像素，自动覆盖多屏）；可只抓 region 子矩形 |
| 匹配 | `opencv-python-headless` | `matchTemplate` + `minMaxLoc`，灰度、阈值、多命中 |
| 纯逻辑 | 无（stdlib） | 变体选择、region 换算、阈值过滤、NMS 去重 |

`opencv` 只出现在 `ImageDriver._match()` 一个函数里；变体选择、region 换算、NMS 都是
纯函数，因此**没有 cv2 也能跑大部分单测**。选 headless 版本：只用 `matchTemplate`，
不需要 `imshow`/`waitKey` 那套 GUI 依赖，打包体积更小。

### 13.2 匹配管线

```
target.strategies（按序）
  └─ template 策略
       ├─ pick_variant(templates, scale=当前系统缩放)     # 精确 scale → |Δ| 升序 → 通用变体
       ├─ region_rect(region, screen_size)                # 相对比例 → 物理像素框
       ├─ capture(region) → gray                          # 只抓/只转需要的区域
       ├─ cv2.matchTemplate(TM_CCOEFF_NORMED)             # grayscale: true 时灰度
       ├─ candidates(scores ≥ threshold)                  # 阈值可配（变体 > 策略 > 0.85）
       ├─ nms(iou=0.3)                                    # multi 时去重
       └─ 首个命中 → ImageHandle(rect, score, template, strategy_index)
```

命中规则与其它驱动一致：**策略链按序尝试，首个命中生效**；`expect: one` 时多命中
只取最高分（并在 `ActionResult` 里回报匹配数），`expect: many` + `multi: true` 时返回集合。

### 13.3 关键取舍

- **优先选对变体，而不是缩放模板**：`cv2.resize` 会让模板模糊、分数普遍掉 0.1 以上，
  误判率高；宁可存 100% / 125% / 150% 三份，运行时按当前缩放挑。没有精确变体时
  按 |Δscale| 升序全试，**不因缩放不符直接失败**（多跑一次匹配的代价远小于误报失败）。
- **region 是提速与抗误匹配的主力**：全屏 1920×1080 模板匹配约 20~60ms；
  缩到 1/4 区域后降到 5~15ms。误匹配也显著减少（同图标在别的区域出现不会干扰）。
- **坐标一律物理像素**：`mss` 与 UIA `rect` 同一坐标系，避免"驱动间坐标不一致"
  这种最难查的 bug。屏幕高亮叠层再做逻辑像素换算（§10.4）。
- **不静默降级到 OCR**：模板不命中就是失败，抛 `LocateTimeout` 并带「最高分 + 阈值」，
  让调用方知道是"差一点"还是"完全没有"。

### 13.4 错误与提示

| 情况 | 异常 | 消息要点 |
|------|------|----------|
| 模板文件不存在 | `TemplateMissing` | 文件路径 + 「重新抓取或修正 templates[].file（相对 YAML 目录）」 |
| 平台无 `mss` / 导入失败 | `ImageUnavailable` | 安装命令 `uv add mss opencv-python-headless` |
| 屏幕未配置（远程会话断连） | `ActionFailed` | 「抓屏返回 0×0，检查远程桌面/会话状态」 |
| 全部变体都不达阈值 | `LocateTimeout` | 最高分、阈值、尝试过的变体数、搜索区域 |

### 13.5 已知限制

- **主题敏感**：深色/浅色主题下同一按钮的像素差异很大，需各存变体（`capture.theme` 记录）。
- **动画/闪烁目标**：抓屏瞬间若处于过渡帧会不命中；先 `wait(state="stable")`（IMAGES 后续）。
- **半透明覆盖层**：抓到的像素被叠加色，分数下降；属"照片式定位"的固有局限。
- **不做模板旋转/透视**：RPA 场景几乎不出现，投入产出比极低。
- **仅当前桌面**：锁屏、切换虚拟桌面、远程会话最小化时抓屏为空。

## 14. 图片动作与跨库兜底（IMG-02）

图片库有两种用途：**自己作为目标被点击**（`kind: image` 的元素直接 `click`），以及
**给浏览器 / 桌面元素当最后一道兜底**（策略链末尾 `engine: image, ref: tgt_xxx`）。
两者共用同一个点击原语，区别只在 rect 从哪来。

### 14.1 策略链末尾的 `image` 引擎

```yaml
# library/browser/.../tgt_000031.yaml —— 语义定位全失败时用截图兜底
kind: browser
strategies:
  - engine: css
    value: "#submit-btn"
  - engine: role
    value: button
  - engine: image          # 必须在最后
    ref: tgt_000042        # 指向图片库里的目标
    timeout: 2000          # 独立预算（毫秒），默认 2000
```

规则：

| 规则 | 原因 |
|------|------|
| `image` 策略**只能出现在链尾**（`Target` 加载时校验，`audit` 复查） | 图片兜底是"最后一道"；放中间会让语义定位失去意义，也让耗时不可预测 |
| 只在**前序引擎全部超时**后触发（捕获 `LocateTimeout`） | 语义定位先失败、兜底才补位；正常路径零额外开销 |
| **独立超时**（`Strategy.timeout`，默认 2000ms） | 共享预算会出现"一次失败等两轮超时"，流程体感极差 |
| 命中后 `ActionResult.engine = "image"`、`strategy_index` = 该策略在链中的下标 | 报告与日志要能看出"这次是靠像素兜住的" |
| 只对 `click` / `count` 生效 | `read` / `input` 需要语义，像素给不了 |

### 14.2 点击原语与 DPI 换算

```
image rect（物理像素，mss/UIA 坐标系）
  → 中心点 (cx, cy)
  → physical_to_input(cx, cy, scale=system_scale())   # 物理 → 逻辑
  → SendInput(MOVE_ABSOLUTE) + LEFTDOWN/LEFTUP
```

- **为什么换算**：本进程是 DPI-unaware，`SetCursorPos` / `SendInput` 的绝对坐标按
  **逻辑像素**解释；而 mss 与 UIA 给的是**物理像素**。125% 缩放下不换算会点偏 1/4。
- **为什么不改成 DPI-aware**：那会连带改变 Tk 的缩放语义与选择器里已实现的高亮换算
  （§10.4），属于全局改动；换算只在点击处做，影响面最小。
- **换算公式**：`input = round(physical / scale)`；`scale=1.0` 时是恒等映射
  （`test_physical_to_input_*` 锁定 1.0 / 1.25 / 1.5 三种情形）。
- **混合 DPI 多屏**：用系统缩放近似，跨屏拖动的极端场景可能偏；属已知限制。

### 14.3 错误与提示

| 情况 | 异常 | 消息要点 |
|------|------|----------|
| 链尾 `image` 策略的 `ref` 指向不存在的元素 | `TargetNotFound` | 引用 id + 「先抓图入库，或修正 ref」 |
| 兜底也超时 | `LocateTimeout` | 报主链失败原因 **+** 兜底最高分，「语义定位与像素定位都没找到」 |
| 非 Windows 上点图片元素 | `ImageUnavailable` | 图片定位本身跨平台，但**点击**只有 Win32 实现 |

### 14.4 已知限制

- **兜底只补"位置"，不补"语义"**：点到的是矩形中心，若控件被动画/遮挡改变形状，仍会点偏。
- **`expect: many` 的兜底**：只能拿第一个命中，集合语义无法从像素推断。
- **兜底失败不重试主链**：主链已经等过一整轮超时，再来一次只会让流程更慢。

## 15. 图片抓取（IMG-03）

浏览器抓取靠 DOM、桌面抓取靠 UIA，图片库没有可查询的"真相来源"——所以由**用户框选**。
这一节定的是：框选在什么坐标系里发生、模板文件叫什么、抓完要记哪些环境信息。

### 15.1 流程

```
点「抓取: 图片」
  → 选择器窗口隐藏
  → 全屏半透明叠层（Tk 逻辑坐标）拖拽出矩形
  → 叠加物理尺寸提示（125% / 150% 时同时显示物理像素）
  → 截图（mss，物理像素）→ 预览对话框（名称 / 分组 / 阈值 / 是否追加变体）
  → 写 tpl/<名称>_<缩放>.png
  → 写元素 YAML（kind: image + capture 环境 + template 策略）
```

### 15.2 两套坐标，别混

| 环节 | 坐标系 | 来源 |
|------|--------|------|
| 叠层拖拽 | **逻辑像素** | Tk（DPI-unaware 进程看到的是虚拟化尺寸） |
| 抓屏 / 模板 | **物理像素** | `mss` |
| 定位结果 / 点击 | **物理像素** | mss / UIA 一致（§13.2、§14.2） |

转换点只有两处：`to_physical_box()`（框选结束，逻辑→物理）与 `to_logical_box()`
（高亮叠层，物理→逻辑）。两者都是纯函数，1.0 / 1.25 / 1.5 有测试锁定。

**为什么不让进程变 DPI-aware**：那会改掉 Tk 的缩放语义，连带影响选择器里已有的
高亮换算与布局（§10.4）；换算只发生在边界两处，代价更低。

### 15.3 模板文件命名

`tpl/<元素名>_<缩放百分比>.png`，例如 `tpl/指令搜索框_125.png`：

- **元素名在分组内唯一**（库层 `DuplicateName` 保证），因此不需要先分配 target id 就能定名；
- **缩放后缀**让"同一 UI 在 100% / 150% 各抓一份"天然是两个文件，`pick_variants` 按当前
  缩放挑（§4）；
- **中文保留**：`cv2.imread` 读不了非 ASCII 路径，模板读取走 `np.fromfile + cv2.imdecode`
  （§13.3），所以中文文件名是支持的，不需要 slug 成拼音；
- 路径非法字符（`\ / : * ? " < > |`）与空白替换成 `_`，长度截到 40 字符，
  全空时退回 `template`。

### 15.4 追加变体而不是新建元素

同一分组已有同名 image 元素时，对话框默认勾选「追加为第 N 个变体」：
新 PNG 落到 `tpl/`，`templates` 列表追加一项（`append_variant`，纯函数），不再造一个同名元素
——变体本来就是"同一目标的不同外观/缩放"，分开放会让 `expect: one` 的语义变得含糊。

### 15.5 已知限制

- **只框主屏**：叠层覆盖 `winfo_screenwidth/height`（主显示器），多屏用户需先把目标拖到主屏。
- **框选是手动的**：没有"自动贴合控件边界"（那需要 UIA 或边缘检测，属后续增强）。
- **抓的是像素不是语义**：UI 改版即失效，`capture` 里的缩放/主题/分辨率只是缩小排查范围。
- **不能跨缩放自动生成**：150% 变体必须在 150% 环境下再框一次（本机 100%，未真机验证）。
- **框选期间会抢焦点**：叠层需要接收拖拽事件，`grab_set()` 是必需的；与高亮叠层的
  "不抢焦点"（§10.4）目标不同——高亮是只读展示，框选是交互。



### 13.6 抓取位置是搜索先验（hint）

模板匹配有一个不出现在测试里、只在真机上暴露的失效模式：**弱模板在别处拿高分**。
实测：一张 195×34、横跨「深色列表项 + 浅色空白」两个平面的模板，在完全无关的窗口边缘
拿到 `0.978`；而它真正被抓取的位置只有 `0.42`。于是「验证」把红框画在了假命中上——
用户看到的就是「没圈住我截取的区域」。

因此图片库记两个东西：

| 字段 | 含义 |
|------|------|
| `capture.rect` | 抓取时的矩形（`[left, top, right, bottom]`，物理像素） |
| `strategies[].value.hint` | 是否把搜索限制在抓取矩形附近，默认 `true` |

规则：

```
hint_rect = capture.rect 外扩 max(64px, 0.5 × 长边)，裁剪到屏幕
hint: true  → 只搜 hint_rect；那里不中就是"没找到"，别处的命中一律丢弃
hint: false → 全屏搜索（元素确实会移动时显式打开）
multi: true → 永远全屏（计数语义不能只看家门口）
```

**为什么拒绝而不是"取最高分"**：`click` 是破坏性动作。一次 0.9 的假命中点在别的按钮上，
比"没找到"严重得多。丢掉假命中、把它的分数与坐标写进错误信息，既安全又可诊断：

```
# 别处有达标的同款 → 明确说"已忽略"
未命中：屏幕上没有达到阈值的匹配
  抓取位置附近最高分 0.422（阈值 0.85）；全屏最高分 0.978 @ (917, 340, 1112, 374) 已忽略
  —— 疑似同款外观，已拒绝以免点错控件（hint: false 可全屏匹配）

# 全屏都不达标 → 说"元素不在了"，不要误报成"同款被拒"
未命中：屏幕上没有达到阈值的匹配
  抓取位置附近最高分 0.103（阈值 0.85）；全屏最高分 0.503 @ (1828, 769, 1900, 824) 也未达阈值
  —— 屏幕上看不到该元素：界面已变 / 被遮挡 / 换了机器（重新框选，或核对 theme 与 dpi_scale）
```

代价：窗口被拖动或界面改版后，元素会因为"不在老地方"而判失败。这是有意的取舍——
报错并给出原因是可修复的，点错控件不是。重新框选一次即可，`capture.rect` 随之更新。


### 15.6 抓取即先验：未命中也要有锚点

框选结果不只产出一张 PNG，还产出**位置**。这条位置信息有三处用途：

| 用途 | 实现 |
|------|------|
| 搜索先验 | `capture.rect` → §13.6 的 hint 窗口 |
| 未命中锚点 | 验证失败时用**橙色边框**（无填充）画在 `capture.rect` 上，状态栏同时报「抓取位置附近最高分 / 全屏最高分 @ 位置 已忽略」 |
| 复查依据 | 用户重新框选时能一眼看出"上次框的是哪里" |

**截图时机**：选择器销毁后、主窗口重新显示**之前**截图（`pick_rect(snapshot=...)`），
并等 80ms 让桌面重绘。否则可能出现两种脏数据：截到尚未消失的半透明叠层（整图偏暗），
或截到刚被 `deiconify()` 的选择器自己。两者都会让模板"天生不匹配"。

**对比度守门**：截图后算灰度标准差，低于 8 时在确认对话框里红字提示「近乎纯色，容易误匹配」。
不阻断入库（用户可能真想抓纯色区域），但把"抓了个没信号的模板"这件事说在入库之前。

**编辑稿必须保真**：验证跑的是 `_draft_target()`。它过去只用控件里的字段重建 Target，
把 `capture` / `app` / `context` 全丢了——后果是桌面元素验证找不到窗口（`app` 没了）、
图片元素验证失去搜索先验（`capture.rect` 没了）。现在以存盘目标为底、只覆盖可编辑字段。


## 16. 流程与执行器（RUN-01 / RUN-05）

元素是"能点什么"，流程是"按什么顺序点、失败了怎么办、结果怎么留证"。这一节定流程文件
放哪、长什么样、执行语义、以及报告里必须有什么。

### 16.1 存放：`library/flows/`

一个流程一个 YAML：`library/flows/<流程名>.yaml`（文件名即流程名，CLI 直接用）。

- **为什么放在库里**：流程引用的全是库内元素引用（`browser/poc/login/登录按钮`），
  库整体导出/导入时流程跟着走，"一套方案"才是自洽的；
- **不会污染元素索引**：元素库只扫描三个 kind 根下的 `tgt_*.yaml`（§9.2），
  `flows/` 既不在 kind 根下也不匹配该 glob，`audit` / `list` / 分组树都不受影响；
- **按分组导出不含流程**：分组导出是"元素子集"，流程可能跨分组，混在一起会导出半份流程。

导出/导入的两点注意：

- **整库导出会带上流程**（`rglob` 自然覆盖 `flows/`），`manifest.yaml` 也逐文件记 SHA256；
- **导入的元素 id 会重映射**（LIB-03），而流程里的 `target` 是**路径引用**——路径包含元素名，
  重映射不影响；但如果手写成了 `tgt_000012` 这种 **id 引用**，导入后需要手工改回名字。
  流程校验会在加载时报"引用了不存在的元素"，不会静默跑错。

### 16.2 schema

```yaml
name: 登录并下单
description: 演示三库混用 + 步骤产出引用
vars:
  user: demo
  order_prefix: "SO-"
defaults:
  timeout_ms: 10000
  retry: { times: 1, interval_ms: 500 }
steps:
  - id: open
    action: goto
    url: https://example.com/login
  - id: user
    action: input
    target: browser/poc/login/用户名
    text: "{{vars.user}}"
  - id: submit
    action: click
    target: browser/poc/login/登录按钮
    save_as: login
  - id: order
    action: read
    target: browser/poc/list/订单号
    save_as: order_no
  - id: find
    action: input
    target: desktop/shadowbot/指令搜索框
    text: "{{vars.order_prefix}}{{steps.order.text}}"
  - id: verify
    action: assert_that
    target: browser/poc/list/结果行
    condition: count
    value: "1"
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `step.id` | | 步骤标识，缺省 `step_<n>`；流程内唯一（重复在加载期报错） |
| `action` | ✅ | `click` / `input` / `read` / `count` / `wait` / `assert_that` / `screenshot` / `scroll` / `goto` / `sleep` |
| `target` | 视动作 | 引用写法与 CLI 一致（路径 / id / 别名）；`goto` / `sleep` 不需要 |
| `text` | `input` 必填 | 输入内容（渲染后） |
| `url` | `goto` 必填 | 导航地址（渲染后） |
| `condition` / `value` | `assert_that` 必填 | 见 §5.1 的条件表 |
| `state` | | `wait` 状态，默认 `appear` |
| `amount` / `ms` | | `scroll` 像素 / `sleep` 毫秒 |
| `params` | | 元素参数（`{{...}}`），与 `vars` 合并后渲染 |
| `save_as` | | 把结果写进上下文：`read`→`text`、`count`→`count`、其余→`ActionResult` 摘要 |
| `retry` / `timeout_ms` | | 步骤级覆盖流程 `defaults` |

### 16.3 引用与渲染（两层）

```
步骤字段（text / url / value / params）  ←  {{vars.x}} · {{steps.<id>.text|count|engine|matched}}
       ↓ 渲染结果
元素参数                                  ←  {{name}}（vars + step.params 合并）
```

- **静态检查前移**：加载流程时就校验 `target` 能解析、`steps.<id>` 指向已出现的步骤
  （不允许前向引用），`save_as` 不重名；错误指向"第几个步骤、哪个字段"。
- **占位符必须全部解析**：渲染后仍剩 `{{...}}` 一律抛 `MissingParam`，
  绝不把字面量当值传下去（会把 `{{user}}` 打进输入框）。

### 16.4 执行语义

- **顺序执行**，每步最多 `1 + retry.times` 次，间隔 `interval_ms`；
- **默认 abort**：任一步最终失败即停止，后续步骤标 `skipped`。
  本版不提供 `continue`——没有汇总报告时"继续跑"只会把错误状态叠成一片假象，
  等 RUN-03 的报告能说清"哪些步是踩在错误状态上跑的"再放开；
- **失败截图**：优先截**该步骤的目标元素**（三库都支持 `screenshot`，见 §5），
  目标不可截（无 reference / 未命中）则截全屏；存 `reports/<run-id>/step-<n>_<id>.png`；
- **步骤产出可引用**：`save_as` 写入上下文，后续步骤用 `{{steps.<id>.text}}` 取；
- **退出码**：`0` 全通过 / `1` 有步骤失败 / `2` 流程文件或引用无效。

### 16.5 报告（JSON，RUN-05 的交付面）

`reports/run-<YYYYmmdd-HHMMSS>.json`：

```json
{
  "flow": "登录并下单",
  "started_at": "2026-11-30T14:40:00",
  "elapsed_ms": 4210,
  "status": "failed",
  "steps": [
    {"index": 1, "id": "open", "action": "goto", "status": "ok", "attempts": 1,
     "elapsed_ms": 820, "engine": null, "strategy_index": null, "matched": null},
    {"index": 2, "id": "user", "action": "input", "target": "browser/poc/login/用户名",
     "status": "failed", "attempts": 2, "elapsed_ms": 2100,
     "error": "LocateTimeout: 未找到 …", "screenshot": "reports/…/step-2_user.png"},
    {"index": 3, "id": "submit", "action": "click", "status": "skipped"}
  ]
}
```

HTML 报告属 RUN-03，JSON 字段先按上面定死，避免二次改格式。

### 16.6 新增错误类型

| 错误 | 何时 |
|------|------|
| `FlowInvalid` | 流程 YAML 解析失败 / `steps.<id>` 前向引用 / `save_as` 重名 / `target` 解析不到 |
| `StepFailed` | 步骤在重试耗尽后仍失败；`__cause__` 保留原始异常 |

### 16.7 已知限制

- **无分支与循环**：只有顺序步骤。逐行处理走 RUN-02 的数据驱动（同一个流程喂多行参数）；
- **没有"启动应用"原语**：桌面步骤要求目标窗口已打开（DESK 线只做 attach，不做 launch）；
- **`wait` 的 state 按 kind 收窄**：浏览器支持 `appear/disappear/enabled/disabled/stable`，
  桌面与图片只支持 `appear` / `disappear`（像素与 UIA 都读不到 enabled 语义）；
- **截图是证据不是断言**：不比对前后差异，只回答"当时长什么样"。


### 16.8 数据驱动（RUN-02）

```
elementrpa run 登录并下单 --data orders.xlsx --sheet Sheet1 [--limit 20]
```

- **表头即变量名**：首行是列名，每行 → 一份 `vars`（与流程 `vars` 合并，**行值优先**）；
- **CSV 用 `utf-8-sig`**：Excel 导出的 BOM 不该变成第一列的 `\ufeff`；所有值按文本读，
  订单号 `0012` 不能变成 `12`；
- **xlsx 用 `openpyxl(read_only=True, data_only=True)`**：只读不写；公式取缓存值；
  空单元格按空串处理；
- **缺列在跑之前就报**：流程里用到的 `{{vars.x}}` 不在表头 → `FlowInvalid`，
  消息给出**列名、行号、表头清单**。跑完 20 行才发现少一列，等于白跑；
- **行内失败默认中止整批**（与 §16.4 同一条策略）；报告保留已完成的行，
  `--limit N` 给调试用（只跑前 N 行）；
- **报告用 `rows[]`**：每行一份 `steps[]`；不带 `--data` 时仍是顶层 `steps`（旧格式不变）。

### 16.9 报告（RUN-03）

一次运行产出两件东西：`reports/<run-id>.json` 与 `reports/<run-id>.html`，
失败截图在同名目录 `reports/<run-id>/step-<n>_<id>.png`。

HTML 是**自包含**的：内联 CSS、无 JS、无 CDN、无外链字体，双击就能离线看。包含：

| 区块 | 内容 |
|------|------|
| 概要 | 流程名、状态、开始时间、总耗时 |
| 统计 | 步数 / 失败数 / 重试总次数 / **命中策略分布**（`engine` 计数） |
| 明细 | 每步：状态徽章、action、target、attempts、elapsed、engine、matched、error、截图缩略 |
| 数据驱动 | 按行分组的 `<details>` 折叠块，每行自己的状态与耗时 |

**降级命中**（§16.10 的重采样）在明细里用橙色徽章标出来——报告的第一读者是排障的人，
"这次是靠降级才点中的"必须一眼能看到。

### 16.10 错误策略（RUN-04）

**重试曲线**：

```yaml
defaults:
  retry:
    times: 3
    interval_ms: 500
    backoff: exponential     # none | linear | exponential
    max_interval_ms: 8000
```

第 n 次重试（n 从 1 开始）等待：`none` → `interval_ms`；`linear` → `interval_ms × n`；
`exponential` → `interval_ms × 2^(n-1)`；三者都被 `max_interval_ms` 截断。
指数退避是为了"等界面自己缓过来"（弹窗动画、列表加载），而不是把失败堆在同一秒里。

**环境漂移与图片降级**：

- `ImageDriver` 把 `capture.dpi_scale` / `theme` 当作环境指纹；当前 `system_scale()` 与之
  相差 **> 5%** 即视为**环境漂移**；
- 全部变体按 §4 的顺序失败后，若存在环境漂移且 `template.value.rescale`（默认 `true`），
  取**最接近**的变体按 `current / captured` 重采样，再匹配一次：
  命中 → `ImageHandle(degraded=True)` + 警告「缩放 100%→125% 重采样命中，分数 0.83」；
- 重采样仍不中 → `EnvironmentMismatch`：给出抓取时/当前缩放、主题，
  以及"重新抓一份 125% 的变体"的具体建议；
- **这与 §13.3「不缩放模板」不冲突**：那条说的是"挑变体时别拿缩放糊弄"，
  这里是"没有对应变体时的最后手段"，且必须标注降级（分数通常低 0.05~0.15）。


## 17. 凭据与权限（PROD-04）

流程里最容易被随手写死的是密码：`text: "P@ssw0rd"` 进了 YAML，就等于进了 git、进了导出包、
进了别人屏幕上的报告。这一节定三件事：密码存在哪、怎么引用、碰到管理员窗口怎么办。

### 17.1 存储：DPAPI 加密文件

```
%LOCALAPPDATA%\elementRPA\credentials.dat     # 默认位置
$ELEMENTRPA_CRED_FILE                         # 覆盖位置（便携/测试用）
```

- **整文件加密**：先用 `win32crypt.CryptProtectData`（DPAPI，当前用户作用域 + 固定 entropy）
  加密一个 JSON 字典，再落盘。**文件名、用户名、密码一律不以明文形式出现在磁盘上**——
  只加密 value 会让"这个机器上跑什么系统"泄漏一半。
- **绑定 Windows 用户 + 机器**：DPAPI 密文换用户/换机器解不开。这是刻意的：
  库可以拷贝、交付、进 git，**凭据不跟着走**。代价是换机器要重录一次密码。
- **不做多用户共享**：RPA 是"我的机器跑我的活"，共享凭据只会带来"谁都能解"的假安全感。
- **文件不存在即空库**：`get` 报"没有这条凭据"，`list` 返回空表，不自动创建空文件。

### 17.2 引用：`{{creds.<name>}}`

| 场景 | 写法 |
|------|------|
| 流程步骤 | `text: "{{creds.erp_pwd}}"`（与 `{{vars.x}}` / `{{steps.y}}` 同一套渲染） |
| 元素参数 | `params: {pwd: "{{creds.erp_pwd}}"}` |
| Python 脚本 | `rpa.cred("erp_pwd")` / `rpa.input(el, rpa.cred("erp_pwd"))` |

- **只认 `creds.` 前缀**：不做 `{{env.X}}`。环境变量会进进程列表、子进程、也常被日志采集，
  用起来太容易泄漏；需要时让调用方自己 `os.environ` 取值再当 `vars` 传进来。
- **缺凭据要报清楚**：抛 `CredentialMissing`，消息里给出**可用凭据名列表**（不含值），
  以及 `elementrpa cred set <name>` 的修复命令。
- **渲染后不留明文**：进入 `ActionResult` / 报告 / 日志的只有 `text` 的最终值，
  所以 `input` 步骤如果用了凭据，**报告里该步的 `text` 记为 `<cred:name>`**，不回显真实密码。

### 17.3 录入：`elementrpa cred set`

```
elementrpa cred set erp_pwd      # 交互输入两次，不回显
elementrpa cred list             # 只列名字
elementrpa cred rm erp_pwd
```

- **不接受命令行明文参数**（`--value "xxx"`）：会进 shell history、会进进程参数列表。
  只做交互输入（`hide_input=True`），两次不一致直接拒收。
- `set` 覆盖同名条目时给一行提示（不打印旧值）。

### 17.4 权限：UIPI 边界

Windows 的 UIPI 会让中等完整性进程**无法向管理员窗口发送输入**，表现为"点了没反应"——
最难排查的一类失败。处理原则是**先检测、再明确报错**：

- 桌面驱动 attach 到窗口时读取目标进程完整性级别（`TokenIntegrityLevel` RID：
  低 4096 / 中 8192 / 高 12288 / 系统 16384）；
- 目标级别 **高于** 当前进程 → 抛 `PrivilegeRequired`，消息写明"目标窗口以管理员运行，
  请用同等权限启动 elementRPA"，并且**不做任何绕过**（不注入、不提权、不重试）；
- 目标级别相同或更低 → 正常放行；检测本身失败（老系统/权限不足读 token）→ 放行并记 warning，
  不能因为"读不到级别"就把正常窗口挡在门外。

### 17.5 已知限制

- **凭据不随库迁移**：拷到别的机器/账号，密文解不开，需要重录（见 §17.1）；
- **不做轮换与过期提醒**：密码过期由目标系统拒绝，流程失败信息里能看到，但这里不预测；
- **`eval` 类步骤能看到明文**：流程里若用 `{{creds.x}}` 拼进日志/备注字段，明文会写进报告——
  这是使用者主动选择，文档里写明风险（报告默认只回显 `<cred:name>`）。


## 18. 浏览器扩展桥（PROD-01 / PROD-02）

路径 A（CDP）要求 Chrome 用调试端口启动——对最终用户是"要改启动方式"，不可接受。
路径 B 用一个 MV3 扩展接管：扩展能读 DOM、能点、能输入，不需要调试端口。

### 18.1 分三层，PoC 只证中间那层

```
Python 驱动  ──指令协议──>  扩展（service worker）  ──DOM 操作──>  页面
             ↑
        传输层（PoC：本地 HTTP 轮询；产品：Native Messaging）
```

- **传输层是可替换的**：PoC 用 `127.0.0.1:PORT` 的 HTTP 轮询（零依赖、无需注册表），
  产品化换 Native Messaging 时**指令协议与 content script 不动**——这正是先做 PoC 的意义；
- **要证的只有一件事**：库里现有的策略链（role / text / css / xpath / label / placeholder /
  test_id）能不能准确翻成 DOM 查询。翻不准，后面做什么都是白干。

### 18.2 指令协议（8 原语）

```json
{"id": "c1", "cmd": "find",      "args": {"strategy": {"engine": "css", "value": "#login-btn"}}}
{"id": "c2", "cmd": "click",     "args": {"strategy": {...}, "button": "left", "double": false}}
{"id": "c3", "cmd": "read_text", "args": {"strategy": {...}}}
{"id": "c4", "cmd": "input",     "args": {"strategy": {...}, "text": "admin", "clear": true}}
{"id": "c5", "cmd": "list_tabs", "args": {}}
{"id": "c6", "cmd": "scroll",    "args": {"amount": 500}}
{"id": "c7", "cmd": "wait_for",  "args": {"strategy": {...}, "state": "appear", "timeout_ms": 5000}}
{"id": "c8", "cmd": "eval",      "args": {"script": "document.title"}}
```

响应统一：`{"id": "c1", "ok": true, "rect": {...}, "count": 1, "text": "...", "error": null}`。
**只返回矩形、文本、计数**——坐标由 Python 侧决定怎么用（点击走 DOM `element.click()`，
不做坐标点击，避免 DPI 与遮挡问题）。

### 18.3 策略翻译表（PoC 的核心）

| 库引擎 | DOM 查询 | 备注 |
|--------|----------|------|
| `css` | `querySelectorAll` | 原样 |
| `xpath` | `document.evaluate` | 需要 `ORDERED_NODE_SNAPSHOT_TYPE` |
| `role` | `[role=…]` + 隐式 role（`button`/`a`/`input` 等）用 jsdom 风格启发式 | `name` 走可及名称：`aria-label` → 文本 → `title` |
| `label` | `label` 的 `for` → `#id`，或包裹式 `label input` | 表单专用 |
| `placeholder` | `[placeholder=…]`（exact）/ `*=`（contains） | |
| `test_id` | `[data-testid=…]` | |
| `text` | 遍历元素取 `innerText.trim()` 比较 | `exact` / `contains` / `regex` / `glob` 四种匹配沿用库语义 |

**匹配数语义与路径 A 对齐**：`expect: one` 时 >1 个命中是歧义（不猜），
`find` 的响应同时带 `count`，让上层决定"歧义"还是"集合"。

### 18.5 PoC 结论（2026-11-30，13/13 通过）

代码在 `poc/browser_ext/`（2026-12-01 起扩展本体已迁到 `extension/`，`poc/browser_ext/`
只剩 PoC 工具与 `RESULT.md`），结果见 `poc/browser_ext/RESULT.md`。三条结论会改变后续实现方式：

1. **品牌版 Chrome 屏蔽 `--load-extension`**（`extension_service.cc:423`：
   `--load-extension is not allowed in Google Chrome, ignoring`，`--disable-extensions-except`
   同样被拒）。命令行装载扩展这条路对**最终用户的 Chrome 是堵死的**，
   PROD-01/03 只能走「手动在 chrome://extensions 加载」或「商店上架 / 企业策略」。
   PoC 因此改用 Playwright 自带的 **Chromium**（非品牌版）验证。
2. **headless 下命令行 URL 不可靠**：带扩展启动并传 URL 时，`chrome.tabs.query` 只看到一个
   `url=""` 的标签页。→ 由扩展自己 `chrome.tabs.create({url})`，顺手成为协议里的
   `open_tab`（`list_tabs` / `open_tab` 都由 service worker 直接回答，不经过 content script）。
3. **`match` 挂在 `Strategy` 上，不在 `value` 里**（§5.2）。第一版把 `match: contains`
   写在 `value` 旁边，扩展读不到 → 退化成 `exact` → `text=点击次数:` 静默 0 命中。
   这是"语义位置错一格、行为就是 0 命中"的典型，已对齐为 `strategy.match` 优先、
   `value.match` 可覆盖。

**语义对齐要点**：`text` 引擎必须取**最深命中**（先匹配再剔除包含其它命中的祖先），
否则 `<body>` 也会命中，与 Playwright `text=` 不一致；`role` 的 `name` 取可及名称
（`aria-label` → `aria-labelledby` → `label[for]` → 包裹 label → 自身文本/value/title/alt）。

### 18.4 PoC 的边界（写清楚，免得高估）

- **不做**：Native Messaging 注册、双通道探测（PROD-02）、iframe 穿透、虚拟滚动收集、
  `switch_tab`、剪贴板输入；
- **只验证**：三个原语（find / click / read_text）在 `localhost` 页面上，
  用库里已有的 `role` / `text` / `css` 策略命中同一个元素，且点击真的改变了页面状态；
- **不做坐标点击**：扩展里 `element.click()`，不模拟鼠标事件——这也顺带绕开了 DPI 问题。

### 18.6 分发方式：手动加载（2026-11-30 决定）

品牌版 Chrome 已禁止 `--load-extension`（§18.5），三选一里选了维护成本最低的一条：

| 方案 | 结论 |
|------|------|
| **手动加载（采用）** | 用户在 `chrome://extensions` 开「开发者模式」→「加载已解压的扩展程序」→ 选包内 `extension/` |
| Chrome 商店 | 要开发者账号 + 审核 + 每次发版重审，RPA 工具改动频繁，不合适 |
| 企业策略 | 只有域控环境可用，个人用户装不上 |

影响：

- **PROD-03 打包**只需带 `extension/` 目录 + 一页安装引导（配截图），不写注册表、不做商店流程；
- **升级要重新点一次「重新加载」**：版本号变化时提示用户（`chrome://extensions` 刷新即可）；
- **对用户是"一次性手工步骤"**：安装引导必须写清楚，否则用户会以为装完了其实没启用；
- 双通道探测（PROD-02）要能识别"扩展没装/被禁用"，并降级到 CDP 或给出明确提示。

**可加载性**：仓库里带 `config.js`（默认 `127.0.0.1:8765` + 固定 token），
所以 `extension/` 本身就是可加载目录（2026-12-01 起；此前是 `poc/browser_ext/`）；
`serve.py` 起桥、`--selftest` 自动验证
（用仓库里的扩展副本拉一个 Chromium，`SELFTEST PASS` 才算通）。安装引导见
`docs/EXTENSION_INSTALL.md`。

### 18.7 端口归属与"只有一份桥"（2026-12-01 修）

**背景（两个实测出来的坑）**：

1. PoC 的 `poc/browser_ext/bridge.py` 与生产桥默认同为 `127.0.0.1:8765` / `dev-poc`，
   但 PoC 桥只有 `/poll` `/result` `/page/*`。先起 `serve.py` 再跑 `elementrpa bridge info`，
   实际输出是 `扩展桥 /info 返回 404：not found` + 「启动桥」——**桥明明在跑**，却让人去起桥；
2. 更隐蔽：Windows 上 `HTTPServer.allow_reuse_address = True` 映射为 `SO_REUSEADDR`，
   **第二个桥能绑同一端口**（实测第二个 `ThreadingHTTPServer` 绑定成功，改为 `False` 才报
   WinError 10048）。两个桥静默共存，请求随机落到其中一个，现象是"时好时坏"。

**契约**：

1. **8765 唯一归属生产桥**（`elementrpa.extension.bridge`）。三个入口跑同一份实现：
   `elementrpa bridge serve`、驱动 `browser="extension"` 自启、`poc/browser_ext/serve.py`；
2. **PoC 桥只服务 `run_poc.py`**（协议演练），端口取 `0`（随机），**不得绑定 8765**；
   它的定位是协议回归 + 历史证据，不是可用入口；
3. **严格绑定**：`_BridgeServer.allow_reuse_address = False`，端口被占直接 `OSError`，
   由 CLI / 驱动提示"已有桥在跑，直接复用"；
4. **诊断分层**——同一句"连不上"背后是四件事，必须分开说：

| 现象 | 含义 | 处置 |
|------|------|------|
| `URLError 10061` | 端口没人监听 | 起桥（`bridge serve` 或驱动自启） |
| `HTTP 404` on `/info` | 端口有服务**但不是**扩展桥 | 停掉它（旧 PoC 桥 / 别的程序），或换端口并同步 `config.js` |
| `HTTP 403` | 桥在跑、令牌不符 | 对齐 `config.js` 与桥的 token |
| `HTTP 503` | 桥在跑、扩展没轮询 | 装/启用扩展，或点「重新加载」 |

5. **目录名只有一处真值**：扩展本体在仓库根的 `extension/`
   （2026-12-01 从 `poc/browser_ext` 迁出，后者只剩 PoC 工具）。所有面向用户的提示必须写
   **现在存在的那个**；Chrome 实际加载的是 `native install` 部署出的
   `%LOCALAPPDATA%\elementRPA\extension`。
   （"文案指向不存在的路径"已在 `client.py`、`cli.py`、`drivers/extension.py` 各出现一次，
   静态守卫见 `tests/test_ext_assets.py`。）



## 19. 浏览器双通道驱动契约（PROD-01 / PROD-02）

§18 证明了扩展能翻策略、能点能读；这一节定"怎么把它接进 `RPA`"，以及**两条通道的差异必须写在哪**。

### 19.1 为什么是"并列驱动"，不是"抽传输层"

把 Playwright 抽成一层 `Transport` 再让扩展实现同一套接口，等于重写 Playwright——
CDP 路径用到了 `Locator.count/nth`、`expect`、`texts(scroll_collect)`、iframe 切换、`stable` 检测，
扩展协议没有对等能力。**做法：并列两个驱动，由门面按探测结果路由**。

```
RPA
 ├── BrowserDriver          （CDP，Playwright）  ← 现状不动
 └── ExtensionBrowserDriver （扩展桥，PoC 协议）  ← 新增
```

代价是**两套实现要保持行为一致**，所以 §19.6 要求同一套 integration 用例在两个通道各跑一遍。

### 19.2 公共面（两个驱动都必须实现）

| 方法 | 语义 | 扩展通道怎么实现 |
|------|------|------------------|
| `connect()` / `close()` | 连上 / 释放 | `/info` 探活；close 不发命令 |
| `check_url(target)` | `context.url_pattern` 守卫 | 取 `list_tabs` 里当前 tab 的 url 比对 |
| `locate(target, timeout_ms, params) -> Handle` | 策略链逐条试，轮询至超时 | 每条策略发 `find`，`count>0` 即命中 |
| `count(target)` | 当前匹配数 | `find` 的 `count` |
| `click(target \| handle, ...)` | 点击 | `click`（DOM `element.click()`） |
| `input(target \| handle, text, clear)` | 输入 | `input`（原型 setter + input/change） |
| `read(target \| handle)` | 读文本 | `read_text`（`innerText` / `value`） |
| `wait(target, state, timeout_ms)` | 等状态 | `wait_for` |
| `assert_that(target, condition, value)` | 断言 | `find`/`wait_for` 组合 |
| `goto(url)` | 导航 | `open_tab` + `use_tab`（复用当前 tab 时用 `navigate`，见 §19.9） |
| `tabs()` / `use_tab(...)` | 多标签页 | `list_tabs` + SW 侧记录"当前 tab id" |
| `scroll(target_or_direction, amount)` | 滚动 | `scroll` |
| `screenshot(target)` | 元素截图 | **v1 不支持**（见 §19.3） |

### 19.3 能力差异矩阵（必须在代码里显式拒收，不许静默降级）

| 能力 | CDP | 扩展 | 处理 |
|------|-----|------|------|
| 左键单击 | ✅ | ✅ | — |
| 右键 / 双击 / 坐标点击 | ✅ | ❌ | `UnsupportedAction`（DOM click 没有按键与坐标语义） |
| `input` 的 `clear=False` 追加 | ✅ | ✅ | 拼接后整段设值 |
| `wait` 的 `appear` / `disappear` | ✅ | ✅ | — |
| `wait` 的 `enabled` / `disabled` / `stable` | ✅ | ❌ | `UnsupportedAction`（DOM 层判不到稳定帧） |
| `assert_that` 的 `exists` / `not_exists` / `count` / `count_at_least` | ✅ | ✅ | — |
| `assert_that` 的 `visible` / `hidden` | ✅ | ✅ | 用 `getClientRects().length > 0` 近似（与 CDP `is_visible` 语义有细微差异，报告里标注） |
| `assert_that` 的 `text_*` / `value_equals` | ✅ | ❌ v1 | 先拒收：半成品文本比对比不支持更危险 |
| `query()` / `BrowserCollection` | ✅ | ❌ v1 | `UnsupportedAction`，提示"用 `count` + 逐次 `find`" |
| `texts(scroll_collect=True)` | ✅ | ❌ v1 | 同上 |
| iframe 内元素 | ✅ | ❌ v1 | content script 只注顶层帧；后续加 `all_frames` + frame 路由 |
| `screenshot(target)` | ✅ | ❌ v1 | 需 `captureVisibleTab` 与额外权限；失败截图在扩展通道下退化为"无截图" |
| 抓取 `pick_element` | ✅ | ✅（PROD-06） | 页内 overlay + 捕获阶段点击；返回与 CDP 完全相同的 info 形状 |
| 候选 `build_candidates` | ✅ | ✅（PROD-06） | 推导共用 `core/candidates.py`，**只有"数匹配"由各通道自己算** |
| 元素高亮 `highlight` | ✅ `locator.highlight()` | ✅（PROD-06） | 页内 div 描边，2 秒自消失；坐标是视口坐标 |

### 19.4 Handle 与坐标语义

```
ExtensionHandle(target, engine, strategy_index, matched, rect)
```

- `rect` 是 **`getBoundingClientRect()` 视口坐标**，不是屏幕坐标 → **不能**直接用于真实鼠标移动或屏幕截图；
- 点击/输入都不走坐标（DOM 调用），所以 `rect` 只用于**报告与调试**，不进动作路径；
- 抓取器、验证高亮依赖屏幕坐标 → 扩展通道 v1 不支持（§19.3 最后两行）。

### 19.5 选择与探测

```python
RPA(project, browser="auto" | "cdp" | "extension")
```

| 值 | 行为 |
|----|------|
| `auto`（默认） | 先试 CDP（连接预算 300ms）→ 不通则试扩展（`/info`，预算 1000ms）→ 都不通：抛 `ContextGone`，消息里列两条修复路径（开调试端口 / 起桥并装扩展） |
| `cdp` | 只走 Playwright；连不上直接报错，不偷偷降级 |
| `extension` | 只走扩展；桥不在或扩展没装直接报错 |

探测结果缓存在 session 上，暴露 `rpa.transport`（`"cdp"` / `"extension"`），并写进报告（§19.10）。

### 19.6 一致性怎么保证（PROD-02 的验收原文）

- 同一批 integration 用例（`test_page` 上那套：定位 / 点击 / 读 / 等 / 断言 / 参数化）**在两个通道各跑一遍**，
  用 fixture 参数化：`browser=cdp` 与 `browser=extension`；
- 判据：同一 target 的 `engine` / `strategy_index` / `matched` 一致；`read` 值一致；
  `click` 后页面状态一致；**不支持的能力必须抛 `UnsupportedAction`，且消息里说明替代做法**；
- 只跑一遍就宣布"两通道等价"= 造假。

### 19.7 错误映射（扩展返回 → 领域错误）

| 扩展返回 | 抛出的错误 | 备注 |
|----------|------------|------|
| 一直 `count=0` 到超时 | `LocateTimeout` | `attempts` 里逐条记 `#i engine: 0 匹配` |
| `count>1` 且 `expect: one` | 与 CDP 同一种歧义错误 | 消息里带命中数，不猜 |
| `ok:false` + 自定义 error | `ActionFailed` | 例如"元素不可输入" |
| 桥没起 / 无 poll | `ContextGone` | 消息含"起桥 + 装扩展"两步 |
| token 403 | `ContextGone` | 令牌不一致（`config.js` 与 `serve.py`） |
| `/info` 返回 404 | `ContextGone` | 端口上有服务但不是扩展桥（旧 PoC 桥 / 别的程序），见 §18.7；**不许**说成"桥没起" |
| tab 被关 / 页面跳走 | `ContextGone`，重试一次 | 对齐 CDP 的 BR-02 断线自愈 |

### 19.8 超时与重试

- 定位轮询沿用 `POLL_INTERVAL_S`（当前 250ms）；每次 poll 发一条 `find`，
  单条命令超时 = `max(剩余预算, 2s)`，避免一条卡死把整轮预算耗光；
- 轮询期间不做"每条策略各轮一遍"以外的优化——先与 CDP 行为一致，再谈性能。

### 19.9 v1 明确不做

- **Native Messaging**（PROD-02 才换传输层，协议与 content script 不动）；
- **`navigate`（复用当前 tab）**：v1 `goto` 用 `open_tab`，会新开标签页；"同 tab 跳转"留给 PROD-02；
- **iframe**、**坐标点击**、**`query` 集合**、**元素截图**；~~元素高亮 / 抓取器~~ 已于 PROD-06 实现（页内 overlay，见 §19.12）；
- **`button`/`double`/`modifiers`** 等点击修饰键。

### 19.10 可观测：报告里要能看出走的哪条通道

`ActionResult` 增加可选字段 `transport: "cdp" | "extension"`（默认 `"cdp"`，向后兼容），
`StepResult` / 报告 JSON / HTML 同步显示。理由：同一份流程在两条通道上跑出的失败原因不同，
排障时第一句要问的就是"这次走的哪条通道"。

### 19.11 实现落点（PROD-01，2026-11-30）

| 部件 | 位置 | 说明 |
|------|------|------|
| 生产桥 | `src/elementrpa/extension/bridge.py` | 协议超集：`/poll` `/result` `/page/*` + **`/info`** + **`/command`**；`/command` 是驱动与扩展之间的唯一入口（PoC 是同进程 `enqueue()`，进程外必须走 HTTP） |
| HTTP 客户端 | `src/elementrpa/extension/client.py` | 只管传输：URL/token/超时/错误映射；PROD-02 换成 Native Messaging 客户端时只替换这一个类 |
| 驱动 | `src/elementrpa/drivers/extension.py` | `ExtensionBrowserDriver` + `ExtensionHandle`；12 个公共方法、能力拒收表、`transport="extension"` |
| 门面 | `actions/api.py` | `RPA(browser="auto"\|"cdp"\|"extension")` + `rpa.transport` |
| CLI | `elementrpa bridge serve / bridge info` | 起桥（多脚本共用）与探活；驱动自启时不需手动起 |
| 扩展 | `extension/`（2026-12-01 从 `poc/browser_ext/` 迁出） | 见下 |

**桥的归属**：`browser="extension"` 会在端口空闲时**自启**一个进程内桥并把端口绑定到自己（多一个进程都不需要）；
端口已被占用则报错提示先停掉旧桥。`auto` 只做只读探测（`/info`），不产生副作用。

**扩展侧为接入驱动做的三处改动**（§19.2 的实现前提）：

1. `use_tab` 命令 + SW 侧 `pinnedTabId`：驱动固定目标标签页，`list_tabs` 增加 `active` 字段；
2. `targetTab()` 不再只认 `http://127.0.0.1/*`，改成任意 `http/https/file` 页面（原来只服务 PoC 测试页）；
3. 内容脚本的选取改成"驱动给 index"，歧义判定上移到驱动——DOM 层不知道 `expect: one/many`，
   否则同一份库在两条通道上对"多命中"的处理会不一致。不传 `index` 时保留 PoC 旧行为（多命中报歧义）。

**实现期确认的两个取舍**（原 §19.3/§19.9 已定，此处记录理由）：

- `goto` 不加 `navigate`：`open_tab` + 固定新 tab 已能覆盖"打开页面再操作"，
  同 tab 跳转等 PROD-02 换传输层时一起做，避免 v1 引入第二个未验证路径；
- `assert_that(visible)` 用 `find` 的 `getClientRects().length > 0` 近似：与 CDP `is_visible`
  的差异只出现在"有盒子但被遮挡/透明"的极端情况，报告里按通道区分，可接受。

**已知边界**：`file://` 页面需要用户在 `chrome://extensions` 打开"允许访问文件网址"；
iframe、集合、文本断言、元素截图、抓取器一律 `UnsupportedAction` 并附替代做法（§19.3）。


## 20. 传输层：Native Messaging（PROD-02 契约草案，2026-12-01）

§19 把驱动定成"并列两个"，PROD-01 交的是**扩展 + HTTP 轮询桥**。这一节定"把传输层换成
Chrome 原生消息"要做到什么程度、从哪一步开始、以及哪些东西**不许变**。

### 20.1 目标与非目标

**目标**：让扩展与 Python 之间不再依赖一个"你得先起个本地 HTTP 服务"的进程。

| 现状（PROD-01） | PROD-02 之后 |
|---|---|
| Python 起 HTTP 桥占 8765，扩展轮询 | Chrome 按需拉起 native host，stdin/stdout 传消息 |
| 需要 8765 空闲、token 对齐 | 不需要端口；同机同用户由 OS 保证 |
| 桥进程与驱动同生共死 | host 生命周期由 Chrome 管，驱动连不上时 Chrome 负责重启 |

**非目标**（写清楚，免得顺手做半成品）：

- **不改指令协议**：`find / click / read_text / input / scroll / wait_for / list_tabs / eval` 与
  content script 一行不动——这正是 §18.1 把传输层单独拎出来的意义；
- **不改驱动**：`ExtensionBrowserDriver` 只依赖 `info / send / is_alive` 三个方法；
- **不删 HTTP 桥**：它继续作为 fallback（无扩展安装权限、或用 PoC 页面调试时）。
  三通道共存：`cdp` / `native` / `http`。

### 20.2 替换点（只有一个）

```
drivers/extension.py
        ↓ 只认这三个方法
   client.py::ExtensionBridgeClient  ← 现在（HTTP）
   client.py::NativeMessagingClient  ← 新增（stdio + 长度前缀帧）
```

`NativeMessagingClient` 实现同一组方法：

| 方法 | native 实现 |
|------|-------------|
| `info()` | 发 `{"cmd": "info"}` |
| `is_alive()` | 同上，超时 1s（`probe_timeout_s`） |
| `send(cmd, args, timeout_ms)` | 写一帧、读一帧，`id` 由 host 透传给扩展 |

> **实现修正（2026-12-01 S2）**：早先这里写 `info()` 由 **host 自己答**。S1 的 host 实际是
> **纯透传**（不认识任何命令名，见 §20.4.1），`info` 由扩展的 `background.js` 回答
> （`case "info"` → manifest 版本 + `native_connected`）。保持透传更好：host 一旦开始
> "理解"命令，就得跟着协议演进，两条路径的语义会分叉。

### 20.3 host 注册与扩展 ID（**2026-12-01 定案：固定 `key`**）

```
HKCU\Software\Google\Chrome\NativeMessagingHosts\com.elementrpa.bridge
  → 指向 native-host 的 manifest.json
manifest: {"name": "com.elementrpa.bridge",
           "type": "stdio",
           "path": "<安装目录>\\elementrpa-native-host.exe",
           "allowed_origins": ["chrome-extension://<扩展ID>/"]}
```

**问题**：手动加载（解压）的扩展，ID 由**目录路径**决定——换机器/换安装目录 ID 就变，
`allowed_origins` 立刻失配（Chrome 报 `Access to the specified native messaging host is forbidden`）。

| 方案 | 做法 | 代价 |
|------|------|------|
| **A. 固定 `key`**（推荐） | 扩展 manifest 写死 `"key": "<公钥>"` → 任何机器上 ID 都固定，`allowed_origins` 一次写死 | manifest 多一段 base64 公钥；**改 key 等于换扩展身份**，已授权的用户要重装 |
| B. 安装时写实际 ID | 首次运行扫描 `chrome://extensions`（拿不到）或让用户粘贴 ID，写进 host manifest | 多一步手工，用户粘错就"连不上"，排障成本回到 PROD-01 水平 |
| C. 企业策略 | 域控下发 | 个人用户不可用（同 §18.6） |

**建议 A**：一次固定，之后所有安装包/机器一致；`key` 与签名无关（只是身份），
不涉及证书采购。

**定案（2026-12-01）**：用 **A·固定 `key`**。扩展 manifest 写死
`"key": "<SubjectPublicKeyInfo, base64>"`，ID 因此稳定为
**`mbccbedmfmfagdkjkchgndkokmkdcfdf`**（= SHA256(公钥 DER) 前 16 字节，0-9a-f 映射到 a-p）。
`allowed_origins` 就写这一条。代价与操作：

- **已装的用户要"移除 + 重新加载"一次**（ID 从路径派生改为 key 派生，Chrome 会当成另一个扩展）；
- 私钥不进仓库（`key` 只需要公钥）；本机留在 `.cache/extkey/extension.pem`（gitignore），
  将来要打 `.crx` 才会用到，丢了也不影响 ID；
- 静态守卫：`tests/test_ext_assets.py` 校验 manifest 的 `key` 能推出预期 ID，
  且 `allowed_origins` 与它一致（两边对不上正是 `forbidden` 的成因）。

### 20.4 帧格式与限制

- **4 字节小端长度 + UTF-8 JSON**（Chrome 规定），单帧上限 **1 MiB**；
- **一请求一响应**：驱动 `send()` 阻塞读一帧；host 内部仍用现有队列把命令转给扩展，
  超时语义与 HTTP 版一致（`504` → `BridgeTimeout`）；
- **超限即拒**：`read_text` 取回超过 1 MiB 的文本时截断并标 `truncated: true`（报告里能看到），
  不静默丢；
- **不落盘、不打日志正文**：host 只记 `cmd` 名与耗时；`text` 内容（可能含密码）不写日志。

### 20.4.1 驱动 ↔ host：命名管道（S1 补的契约缺口）

原草案只说"host 替换桥"，漏了一件事：**host 由 Chrome 拉起，驱动是另一个进程**，
两者之间仍然需要一条通道。S1 定：用 **Windows 命名管道**，不用 TCP。

```
驱动（pipe server，\\.\pipe\elementrpa-bridge）
   ↑↓ 帧（4 字节长度 + JSON，与 stdio 同一套 codec）
native host（pipe client，由 Chrome 拉起）
   ↑↓ Chrome native messaging（stdin/stdout，同样是长度前缀帧）
扩展 service worker → content script → 页面
```

- **为什么不用 TCP**：PROD-02 的目的就是摆脱"端口 + token 对齐"；管道按用户命名、
  ACL 由 OS 管（同用户才能连），不占端口、无 token 泄漏面、也不受防火墙影响；
- **为什么不用 stdin/stdout 直连驱动**：Chrome 只把 stdin/stdout 给它拉起的那个进程，
  驱动的 stdout 是用户的终端；
- **管道名固定**：`\\.\pipe\elementrpa-bridge`（每用户一个）。第二个驱动会拿不到管道 →
  明确报"已有驱动占用管道"（不静默共用，理由同 §18.7 的 10048）；
- **id 由驱动分配**（与 HTTP 桥一致），host 只做**双向透传**：不认识 `cmd`，
  也不缓存结果——转发逻辑越薄，两条通道的行为差异越小；
- **连接语义**：host 连不上管道时每 500ms 重试（最长 120s），Chrome 侧表现为"扩展在等"；
  驱动首次调用前启动 server 并等 host attach（≤3s），超时报
  「host 没连上：扩展未装 / ID 与 `allowed_origins` 不符 / 未执行 `elementrpa native install`」；
- **一请求一响应**，与 HTTP 通道共用 `BridgeTimeout` 语义（超时 504 ↔ `BridgeTimeout`）。

### 20.5 探测与 `transport` 取值（**2026-12-01 定案：native 优先、失败回落 http**）

```python
RPA(project, browser="auto" | "cdp" | "native" | "extension")
```

| 值 | 行为 |
|----|------|
| `auto`（默认） | CDP（300ms）→ native（1000ms）→ http 桥（1000ms）；全不通抛 `ContextGone`，消息按序列出三条修复路径 |
| `cdp` | 只走 Playwright |
| `native` | 只走 native host；未注册直接报错 |
| `extension` | 只走 HTTP 桥（现状语义不变，向后兼容） |

`ActionResult.transport` 取值扩为 `"cdp" | "native" | "extension"`（报告「通道」列同步）。

**待你定**：`auto` 的第二顺位是 **native 优先** 还是 **http 优先**？
- native 优先：少一个进程、没有端口冲突；代价是它依赖扩展 ID 与注册表，坏起来更难查；
- http 优先：与当前已验证路径完全一致（PROD-01 的真机证据都在它上面），native 只作为"不想起桥"的选项。
- 我的建议：**native 优先，但 `auto` 探测失败要回落到 http**（两条都试，代价 1s 探测）。

**定案（2026-12-01）**：按建议执行——

- `auto` = CDP（300ms）→ **native（1000ms）** → http（1000ms），全不通才抛 `ContextGone`，
  消息里按序列出三条修复路径；
- 回落是**显式的**：探测失败要记一条 note（`native 未注册，回落到 http 桥`），
  并进入报告，避免"为什么这次慢 1s"没人知道；
- `browser="native"` 是强制值：未注册直接报错，不偷偷降级（与 `cdp` / `extension` 同规矩）。

### 20.6 一致性验收（不过不算完成）

沿用 §19.6 的判据，**三通道各跑一遍**：`cdp` / `native` / `extension`。

- 同一 target 的 `engine` / `strategy_index` / `matched` 一致；`read` 值一致；`click` 后页面状态一致；
- 不支持的能力在三通道都抛 `UnsupportedAction`（native 与 http 共用驱动，天然一致，
  但**用例必须真的跑**，不能靠"代码一样"推断）；
- 缺扩展 / 缺 host / host 崩溃 三种故障各有一条用例，断言错误类型与修复提示。

**落地方式（2026-12-01 S3）—— 拆成两层，因为它们的"变量"不同**：

| 层 | 比什么 | 怎么跑 |
|----|--------|--------|
| `tests/test_transport_consistency.py` | **传输层**：native vs extension，同一个驱动 + 同一份 content script，唯一变量是通道 | 默认跑（无浏览器）：一个脚本化 DOM，前面挂真 HTTP 桥 + 真命名管道 |
| `scripts/parity_3way.py` | **定位实现层**：cdp / native / extension 对同一页面同一元素 | 真机手动跑：起一个 Chromium 同时开调试端口与扩展，三条通道访问同一个 URL |

第一层能进 CI，因为它是确定性的、7 秒跑完；第二层需要真浏览器，放进脚本而不是 pytest
（三条通道串行，`extension` 与 `native` 共用同一个 SW，`pinnedTabId` 会互相踩）。

**真机结果（2026-12-01 10:40，Chromium + 扩展 0.4.0 + 已注册 host）**：

| 通道 | engine | idx | matched | 点击前 | 点击后 | locate 耗时 |
|------|--------|-----|---------|--------|--------|-------------|
| cdp | css | 0 | 1 | 0 | 1 | 0.12s |
| extension | css | 0 | 1 | 0 | 1 | 0.65s |
| native | css | 0 | 1 | 0 | 1 | **0.02s** |

三者逐字段相同；`native` 比 `extension` 快约 30 倍，因为它没有"桥 + 120ms 轮询"这一层——
这也顺带证明了 §20.1 的动机（去掉端口与轮询延迟）成立。

### 20.7 错误映射（native 专属）

| 现象 | 抛出 | 消息要点 |
|------|------|----------|
| `Specified native messaging host not found` | `ContextGone` | 未注册：给出 `elementrpa native install` 命令与注册表路径 |
| `Access to the specified native messaging host is forbidden` | `ContextGone` | 扩展 ID 与 `allowed_origins` 不符（多半换了目录 / 没用固定 `key`） |
| host 进程 EOF（崩溃） | `ContextGone` | 自动重启一次；仍失败则报崩溃退出码 |
| 30s 内无响应 | `BridgeTimeout` | 与 http 版同一异常类型，报告里按通道区分 |

### 20.8 分步（每步可独立验收）

| 步 | 内容 | 验收 |
|----|------|------|
| S1 | **host 骨架**：stdio 帧 codec + 命名管道透传 + `elementrpa native install / info / uninstall`；扩展加固定 `key`、`nativeMessaging` 权限与 native 通道（可与 HTTP 轮询并存） | `elementrpa native info` 报出 host 注册状态与扩展版本；用假扩展（直接写帧）验证 host 透传；真机：扩展连上 host 后 `find` 能回矩形 |
| S2 | `NativeMessagingClient` + `browser="native"` + `transport="native"` | 库里的元素在无 HTTP 桥时可用；`ActionResult.transport == "native"` |
| S3 | 三通道一致性用例 + 故障用例（未注册 / ID 不符 / host 崩溃） | §20.6 全绿；报告三条通道都能跑同一份流程 |

### 20.9 明确不做

- **`navigate` 原语**（§19.9 已推迟到此，但仍不做：S1~S3 不引入新原语，避免两件事耦合验收）；
- iframe / 集合 / 元素截图 / 抓取器（同 §19.3，不受传输层影响）；
- 多浏览器实例同时接管（一个 host 一个连接；要并行就起多个 host 进程，另开任务）；
- 自动安装扩展本身（仍是 §18.6 的手动加载，PROD-03 出安装引导）。

### 20.10 S1 实现落点（2026-12-01）

| 部件 | 位置 | 说明 |
|------|------|------|
| 帧 codec | `src/elementrpa/native/frames.py` | 4 字节长度 + JSON；1 MiB 上限；截断/空帧/非对象一律 `FrameError`（不静默清零） |
| 管道 | `src/elementrpa/native/pipe.py` | 两条半双工管道 `\\.\pipe\elementrpa-bridge-to-host` / `-to-driver`；`FILE_FLAG_FIRST_PIPE_INSTANCE` 拒绝第二个驱动 |
| host | `src/elementrpa/native/host.py` | Chrome 拉起；stdout 只写帧，日志进 `%LOCALAPPDATA%\elementRPA\native\host.log`；驱动不在时按超时退出 |
| 注册 | `src/elementrpa/native/install.py` | manifest + `HKCU\...\NativeMessagingHosts`；`extension_id_from_key` 从 `key` 推 ID |
| CLI | `elementrpa native install / uninstall / info` | `info` 会真起一次管道等 host（退出码 1 = 不通） |
| 入口 | `elementrpa-native-host`（pyproject scripts） | 用 setuptools 生成的 `.exe` 包装器，`path` 指向它；PROD-03 换成打包后的 exe |
| 扩展 | `extension/` **0.4.0** | `key` 固定 ID `mbccbedm…`、`nativeMessaging` 权限、`background.js` 挂 native 通道（与 HTTP 轮询并存） |

**两个实测出来的坑（写进代码注释，别再踩）**：

1. **pywin32 的阻塞 `ConnectNamedPipe` 不释放 GIL** —— 一个空闲 accept 线程会把整个进程冻住
   （4 行探针也确实被外部判死）。改为 `PIPE_NOWAIT` + 50ms 轮询连接，连上后切回 `PIPE_WAIT`；
2. **同步管道句柄的读和写会互相串行** —— 一个线程阻塞在 `ReadFile` 时，同句柄的 `WriteFile`
   要等它。单管道双向必挂，所以拆成两条单向管道（每句柄只有一个用途），比手写 overlapped 简单。

**S1 验收状态**：

| 判据 | 结果 |
|------|------|
| 帧 codec | `test_native_frames.py` 10 项（往返 / 截断 / 空帧 / 超大 / 非对象） |
| 管道 | `test_native_pipe.py` 3 项（双向往返 / 第二个 server 被拒 / 无 host 时超时） |
| host 透传 | `test_native_host.py` 2 项（**真进程**：驱动帧 → host stdout → 回帧 → 驱动；驱动不在时退出码 1） |
| 注册 | `test_native_install.py` 6 + `test_cli_native.py` 2（manifest 形状 / allowed_origins / 假注册表读写 / 未知浏览器） |
| 扩展静态守卫 | `test_ext_assets.py` 9 项（`key` → 固定 ID、`nativeMessaging` 权限、`config.js` 的 `native_host` 与 `HOST_NAME` 一致） |
| 真机（真 Chrome + 真扩展） | **2026-12-01 09:45 通过**：`native install` → 从 `%LOCALAPPDATA%\elementRPA\extension` 加载 → 重启 Chrome → `native info` 打印「扩展：在线，版本 0.4.0」 |

### 20.11 扩展部署位置（2026-12-01 真机故障后补的契约）

**故障**：手动把 `poc/browser_ext` 装进 Chrome，重启后扩展"消失"。查 `Secure Preferences`
发现同一 `path` 上挂着**两条** `location=4`(UNPACKED) 记录：

| id | 派生方式 | 对应版本 |
|---|---|---|
| `bcmilmfl…` | **路径派生**（manifest 还没有 `key` 时） | `0.3.0` |
| `mbccbed…` | **`key` 派生** | `0.4.0` |

Chrome 启动时按 id 顺序加载：读 `bcmilmfl` 的 manifest → 里面有 `key`、算出 id 是 `mbccbed`
→ **登记 id 与 manifest id 不符 → 丢弃**；轮到 `mbccbed` 时该路径已被占用 → 也丢弃。
两条 `has_started_service_worker` 都是 `true`（都真跑过），所以「manifest 快照为空」
**不是**加载失败——unpacked 记录的 manifest 字段本来就不缓存，Chrome 每次从磁盘读。

**契约**：

1. **Chrome 加载的目录不得位于版本库内**。已解压扩展每次启动都会被重新校验，而
   `git checkout` / 切分支会改写 manifest → 登记失效 → 静默丢弃。部署目录固定为
   `%LOCALAPPDATA%\elementRPA\extension`（`extension_install_dir()`），源目录仍留在仓库
   （`extension/` 优先，其次 `poc/browser_ext`，`ELEMENTRPA_EXTENSION_SRC` 可覆盖）。
2. **部署是 `native install` 的职责**，不是文档里让人手工 `cp`：否则源与安装目录必然漂移，
   用户测的是旧副本。`deploy_extension()` 复制时跳过 `*.py` / `*.md` / `__pycache__` /
   `_metadata`，并**重新校验部署副本的 `key` 派生 ID == `EXTENSION_ID`**——`key` 一改就报错，
   而不是留一条连不上的通道让人排查。
3. **`native info` 必须报告漂移**：打印安装目录与版本，与源不一致时给出「重新跑 native install」，
   让「你加载的是哪一版」可自证。
4. **`key` 一旦发布就不许改**（改了 ID 就变，`allowed_origins` 失效，且旧记录会变成幽灵条目）。
5. **幽灵条目只能靠"路径消失"清理**：`chrome://extensions` 里看不见的条目点不到「移除」。
   处置：把该目录临时改名/删除 → 启动 Chrome（Chrome 发现 path 不存在 → 删除记录）→ 改回 →
   从安装目录重新加载。实测 7 条 → 6 条，`bcmilmfl` 被清掉。
6. **`native install` 后必须重启一次 Chrome**；`native info` 的等待窗口（默认 3s / 10s）
   小于扩展的退避重连上限（30s），超时**不能**当作"通道坏了"的判据——先确认 Chrome 在运行
   （Chrome 不在时 SW 不启动，没人 `connectNative`，必然超时）。

### 20.12 S2 实现落点（2026-12-01）

| 部件 | 位置 | 说明 |
|------|------|------|
| 客户端 | `src/elementrpa/native/client.py` | `NativeMessagingClient`：懒起 `PipeServer`，`info/is_alive/send` 与 HTTP 版同签名 |
| 驱动接入 | `drivers/extension.py` | 新增 `BridgeClient` Protocol（三方法）+ `transport` 构造参数；`ActionResult.transport` 改为读 `self.transport` |
| 门面路由 | `actions/api.py` | `BROWSER_MODES` 加 `native`；`_native_driver(probe=)`；`auto` = CDP(0.3s) → native(1s) → HTTP(1s)；回落写 `RPA.notes` |
| 报告 | `core/runner.py` | `transport` 白名单加 `native`（`goto` / `wait` 这类无 `ActionResult` 的步骤也要能标通道） |

**三种失败必须分清**（`_map_timeout`），这是 native 排障的全部难度所在：

| 现象 | 抛出 | 判据 |
|------|------|------|
| host 一直没连上 | `ContextGone` | `wait_for_client` 超时；消息给 `native install` + `chrome://extensions` + `native info` 三步 |
| host 在、扩展沉默 | `BridgeTimeout` | `PipeTimeout` 且 `server.connected` 仍为真 |
| 命令中途 host 死了 | `ContextGone` | `PipeTimeout` 且 `connected` 已变假——修法完全不同（重开 Chrome 而非重注册） |

**探测的副作用**（对 §19.5「探测不产生副作用」的必要偏离）：native 探测必须真的起一次
`PipeServer` 才能知道 host 在不在。它不改环境（不绑端口、不写注册表），失败立即 `close()`，
所以 `auto` 回落 HTTP 后残留状态为零；代价是 `auto` 在最坏情况下多花 1s。

**实测（2026-12-01 09:58，真 Chrome 158 + 真扩展 0.4.0，未起任何 HTTP 桥）**：

```
transport=native version=0.4.0
attached in 0.24s                      # 探测 1s 预算绰绰有余
goto -> {'url': 'https://example.com', 'id': '717682459', 'active': True}
locate -> engine=css idx=0 matched=6
read -> '该域名仅用于文档示例，无需获得许可…'
click -> action=click matched=1 transport=native
```

`attached in 0.24s` 说明 **host 是常驻的**：`goto`/`find` 期间它不重连，探测不需要等扩展退避。
（这也意味着一次 `native info` 之后立刻跑脚本能复用同一个 host 进程。）

## 21. 打包与路径（PROD-03，2026-12-01）

便携包用 PyInstaller **onedir**。**不打包浏览器、也不打包 Chromium** —— 用户机器上
已有的 Chrome 就是目标，`elementrpa chrome` 负责把它以可调试的方式启动。

### 21.1 两个根（`paths.py`）

冻结后"当前目录"不再有意义：双击快捷方式时 cwd 可能是 `C:\Windows\System32`。
所以路径分成两个根：

| 根 | 冻结时 | 源码时 | 放什么 |
|----|--------|--------|--------|
| `bundle_root()` | `sys._MEIPASS`（即 `_internal/`） | 仓库根 | 只读资源：`extension/` |
| `data_root()` | **exe 所在目录** | `cwd` | 用户数据：`library/` `reports/` `.cache/` |

**两者必须分开。** 资源跟着程序走，用户数据跟着 exe 走 —— 这样"升级只替换
`elementrpa.exe` + `_internal/`"天然满足 PROD-03 的"不丢 `library/`"，不需要任何
迁移逻辑。`ELEMENTRPA_HOME` 覆盖数据根（测试用它隔离）。

任何"库在哪"的逻辑都必须走 `resolve_library_root(None)`；显式传 `Path.cwd()` 会
把打包版的库定位到用户碰巧所在的目录（`RPA.__init__`、`run`、picker 三处都已改）。

### 21.2 产物结构

```
elementrpa.exe               CLI（console）
elementrpa-picker.exe        元素选择器（windowed，无控制台）
elementrpa-native-host.exe   Chrome 的 native host（console + hide_console）
使用说明.txt                  build.py 生成，内容是"三步开始用"
_internal/                   依赖
_internal/extension/         扩展源，native install / setup 从这里部署
library/                     首次 setup 创建，用户数据
```

### 21.3 三个踩过的坑（改 spec 前先读）

**① 入口脚本名 = EXE 名，且不能与包同名。**
PyInstaller 把入口脚本按**文件名**登记为模块，再按 EXE 名挑入口。所以
`elementrpa.py` 会遮蔽 `elementrpa` 包，`from elementrpa.cli import app` 变成
"从自己导入子模块"，启动即 `ModuleNotFoundError: No module named 'elementrpa'`。
CLI 的 EXE 必须叫 `elementrpa`，冲突无法回避 → 构建时叫 `elementrpa-cli.exe`，
由 `packaging/build.py` 打包后重命名。bootloader 按**内置的名字**找脚本，与
exe 文件名无关，所以重命名是安全的。

**② `EXE(pyz, a.scripts, ...)` 会让三个 EXE 跑同一个入口。**
`a.scripts` 含全部三个入口脚本，每个 PKG 都装进去了，bootloader 只跑第一个 ——
表现为 `elementrpa-picker.exe` 打印 Typer 的 "Missing command" 而不是开窗口。
必须按名字筛出各自的脚本。

**③ 筛脚本时不能把 runtime hooks 一起丢掉。**
`pyi_rth_*` 也躺在 `a.scripts` 里（typecode 同样是 `PYSOURCE`）。只按入口名筛，
hook 全没了 —— GUI 因此拿不到 `TCL_LIBRARY`，报
`Can't find a usable init.tcl`（Tcl 数据明明已在 `_internal/_tcl_data`）。
正确做法：保留所有 `pyi_rth_` 前缀条目，再追加恰好一个入口脚本。

### 21.4 其它必须做对的地方

- **`collect_all("playwright")`**：driver 是 `node.exe` + JS 包，不是可导入模块，
  hook 找不到；漏了就会在首次连浏览器时报 `Executable doesn't exist`。它占产物
  **112 MB / 336 MB**，是最大单项。
- **`copy_metadata("element-select-rpa")`**：`__version__` 走 `importlib.metadata`，
  没有 dist-info 时 `--version` 报 `0.0.0+unknown`。
- **native host 必须 `console=True`**：stdin/stdout 就是帧通道，windowed 构建里
  `sys.stdout` 是 `None`，写第一帧就崩。控制台窗口用 `hide_console="hide-early"`
  隐藏，否则扩展每次重连都会闪一个黑窗。
- **`host_executable()` 取 `sys.executable` 的同级目录**：源码指向
  `.venv/Scripts`，冻结指向 exe 目录。同一规则覆盖两种形态，所以冻结不需要特判。
- **版本号靠定名文件，不能只靠 dist-info**：`importlib.metadata` 按 dist-info
  **目录名**定位，而覆盖式升级不删旧文件 —— 0.7.0 叠在 0.6.0 上会同时存在
  `element_select_rpa-0.6.0.dist-info` 与 `-0.7.0.dist-info`，`version()` 可能仍
  返回 0.6.0。打包时额外写一个**定名**文件 `_internal/elementrpa/_version.txt`
  （就地覆盖，永远是最新的），`_resolve_version()` 优先读它、回退 metadata。
  这个缺陷只有**升级演练**能发现，单元测试和全新安装都不会暴露。

### 21.5 升级约定

覆盖 `elementrpa.exe` 与 `_internal/`，**保留** `library/` `reports/`。
覆盖前必须关掉 Chrome：native host 由 Chrome 拉起并长期占用
`_internal/elementrpa-native-host.exe`，Windows 不允许覆盖运行中的文件（症状是
`os error 32`）。开发机上 `uv sync` 撞的是同一个问题，处理办法见 §20.11。

### 21.6 浏览器侧的两个硬限制（2026-12 实测）

| 限制 | 对本项目的影响 |
|------|----------------|
| Chrome 136+ 不在**默认 profile** 上开 `--remote-debugging-port`（日志：`DevTools remote debugging requires a non-default data directory`） | CDP 通道必须用独立 profile；`elementrpa chrome` 强制这么做，`start_chrome_debug.bat` 同理 |
| Chrome 137+ 从**品牌版**删除 `--load-extension`（`--disable-features=DisableLoadExtensionCommandLineSwitch` 变通也在 142 起失效） | 不能用命令行注入扩展；扩展只能由用户在 `chrome://extensions` 手动加载一次。Chrome for Testing / Chromium 仍支持，但本方案不带浏览器 |

`chrome://extensions` 是特权 WebUI，任何工具都无法操作它；「加载已解压」还会弹
原生文件对话框，也不在浏览器进程里。所以"一键装扩展"的天花板是**引导**：程序
能打开该页面、把目录路径放进剪贴板、轮询到通道连通后自动收尾，中间两次点击
必须由人完成。

### 19.12 扩展抓取与页内高亮（PROD-06，2026-12-01）

**为什么现在做**：Chrome 136+ 禁止默认 profile 开调试端口，而 picker 的抓取/高亮原本硬编码
`BrowserDriver`（`picker/app.py` 的 `locator.highlight()` / `page.evaluate(PICK_SCRIPT)`），
导致"日常窗口只能执行、不能拾取"。补齐后同一窗口既能日常用，也能现场教机器人。

**实现要点**

| 部件 | 位置 | 关键决策 |
|------|------|----------|
| 拾取会话 | `extension/content.js` `startPick()` | 页内 `position:fixed` overlay + `mousemove` 描边 + `click` **捕获阶段**拦截（`stopImmediatePropagation`，避免页面自己的点击生效）+ `Esc` / 超时取消；同一时刻只允许一个会话 |
| 高亮 | `extension/content.js` `highlight()` | 视口坐标画 2 秒绿框后自删；接受 `{x,y}` 或 `{left,top}` 两种矩形形状 |
| 路由 | `extension/background.js` | **无需改动**：未知命令本来就透传给 content script；`pick_element` / `highlight` 走同一条路 |
| 驱动 | `drivers/extension.py` | `pick_element()`（超时 = 会话预算 + 5s slack，避免页面计时器还没到就先超时）、`highlight(rect, duration_ms)`、`current_url` |
| 候选推导 | `core/candidates.py` | **抽成两通道共用**：`propose_candidates(info)` 只产出 `{engine,value,note}`，`rank_candidates()` 统一排序；CDP 用 locator、扩展用 `find` 各自补 `matched` |
| picker | `picker/app.py` | `_open_browser_driver()`：先试 CDP，失败落扩展（与 `RPA(auto)` 同序）；`_validate` 按句柄类型分支；抓取在工作线程**另建同通道驱动**（Playwright 对象绑线程） |

**为什么候选推导不放 JS（与原计划的差异）**：原计划把 `byEngine` 反向推导搬到 JS。实现时发现
两条通道都会产出**同一个 info 字典**，把推导抽成 Python 模块后两条通道天然一致、只测一遍；
JS 版反而会有"两份推导逻辑"的漂移风险。代价是候选计数要过一次桥（每条候选一次 `find`，
典型 5~8 条，实测 < 100ms）。若以后候选数量涨到几十条，再考虑合并成一次批量命令。

**边界**：iframe（只注顶层帧）、元素截图（`captureVisibleTab` 仅可见区）、集合一律不做；
抓取时若元素在 iframe 内，`find` 返回 0 匹配 → 候选为空，pick 会提示"未生成可用候选"。

**标签页归属（2026-12-02 修）**

`open_tab` / `goto` 会在 service worker 里**钉住**目标标签页（`pinnedTabId`），这对脚本是对的——
脚本里有多个 tab 时不能靠"活动页"猜。但交互动作（拾取、验证）必须反过来：**跟着人正在看的那一页**。

实测踩过：验证时开了 8 个测试页，钉子在其中一个上，于是用户在自己业务页面点「抓取」，
红框却画在测试页上——表现为"抓不了我打开的页面"。

规则：

| 场景 | 目标标签页 |
|------|-----------|
| `goto` / `open_tab` 之后的脚本动作 | 钉住的那个（行为不变） |
| `pick_element`（抓取） | **先 `follow_active_tab()`**，跟随当前活动页 |
| picker 的「验证（编辑稿）」 | 同上 |

`follow_active_tab()` 用 `list_tabs` 找 `active` 且 scheme 属于 http(s)/file 的标签页，
再用已有的 `use_tab` 重新钉住——**不需要扩展侧改动**，所以修复不需要重载扩展。
多窗口时取列表里第一个"active 且可用"的标签页；要更精确可后续加 `lastFocusedWindow` 查询（需 SW 改动）。

**标签页归属（2026-12-02 修）**

`open_tab` / `goto` 会在 service worker 里**钉住**目标标签页（`pinnedTabId`），这对脚本是对的——
脚本里有多个 tab 时不能靠"活动页"猜。但交互动作（拾取、验证）必须反过来：**跟着人正在看的那一页**。

实测踩过：验证时开了 8 个测试页，钉子在其中一个上，于是用户在自己业务页面点「抓取」，
红框却画在测试页上——表现为"抓不了我打开的页面"。

规则：

| 场景 | 目标标签页 |
|------|-----------|
| `goto` / `open_tab` 之后的脚本动作 | 钉住的那个（行为不变） |
| `pick_element`（抓取） | **先 `follow_active_tab()`**，跟随当前活动页 |
| picker 的「验证（编辑稿）」 | 同上 |

`follow_active_tab()` 用 `list_tabs` 找 `active` 且 scheme 属于 http(s)/file 的标签页，
再用已有的 `use_tab` 重新钉住——**不需要扩展侧改动**，所以修复不需要重载扩展。
多窗口时取列表里第一个"active 且可用"的标签页；要更精确可后续加 `lastFocusedWindow` 查询（需 SW 改动）。
