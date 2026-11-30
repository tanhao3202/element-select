# 浏览器扩展桥 PoC 结果（PROD-01 前置验证）

> 目标不是"做出扩展"，而是回答一个问题：**库里现有的策略链能不能翻成 DOM 查询**。
> 结论：能。三条策略（role / text / css）在同一个元素上得到完全相同的矩形。

- 时间：2026-11-30
- 运行方式：`python poc/browser_ext/run_poc.py`（不需要调试端口，不需要装扩展）
- 浏览器：Playwright 自带 Chromium（`%LOCALAPPDATA%\ms-playwright\chromium-1255`），headless
- 页面：`poc/browser_poc/test_page.html`（由桥用 HTTP 在 `127.0.0.1:随机端口` 提供）

## 1. 结果（13/13 PASS）

| 检查 | 结果 | 说明 |
|------|------|------|
| 扩展打开测试页 | PASS | `http://127.0.0.1:5xxxx/page/test_page.html` |
| content script 就绪 | PASS | `ping` 返回页面标题 |
| `find` · role | PASS | `count=1 id=login-btn rect=(344,217,68,36)` |
| `find` · text | PASS | 同上（同一矩形） |
| `find` · css | PASS | 同上（同一矩形） |
| 三条策略指向同一矩形 | PASS | `{"left":344,"top":217,"width":68,"height":36}` |
| `click` 改变页面状态 | PASS | 计数 `0 → 1` |
| 连续点击累计 | PASS | `1 → 2` |
| `read_text`（text 引擎，最深命中） | PASS | 读回 `"点击次数: 2"` |
| 未命中报 `count=0` | PASS | 不抛异常、不猜 |
| 歧义不猜 | PASS | `css=button` 命中 6 个 → `click` 返回 `歧义 6 个（不猜）` |
| `find` · xpath | PASS | `//button[@id='login-btn']` → `login-btn` |
| `find` · label | PASS | `label=用户名` → `input#username` |

## 2. 三个必须写下来的坑

1. **品牌版 Chrome 屏蔽 `--load-extension`**
   `chrome.exe` 直接报 `--load-extension is not allowed in Google Chrome, ignoring.`，
   `--disable-extensions-except` 同样被拒（`extension_service.cc:423/445`）。
   → PoC 改用 **Playwright 自带的 Chromium**（非品牌版）加载扩展。
   **这条直接影响 PROD-03 的交付形态**：最终用户的 Chrome 只能手动装扩展（或用企业策略 /
   商店上架），命令行加载这条路堵了。

2. **headless 下命令行 URL 不可靠**
   带 `--load-extension` 启动并传 URL 时，`chrome.tabs.query` 只看到一个 `url=""` 的标签页。
   → 改成由扩展自己 `chrome.tabs.create({url})`（顺手变成协议里的 `open_tab`）。

3. **`match` 挂在 `Strategy` 上，不在 `value` 里**
   第一版把 `match: contains` 写在 `value` 旁边，扩展按 `value.match` 读，于是退化成 `exact`，
   `text=点击次数:` 命中 0 个。这正好证明 PoC 的价值：**语义位置错一格，行为就是静默的 0 命中**。
   现已对齐：`strategy.match` 优先，`value.match` 可覆盖。

## 3. 语义对齐记录（写给 PROD-01 实现者）

| 库语义 | 扩展实现 | 备注 |
|--------|----------|------|
| `role: {role, name}` | 显式 `[role]` + 隐式 role 启发式（button/a/input/textarea/select/li/h1-6/img/table/tr/td） | `name` 取可及名称：`aria-label` → `aria-labelledby` → `label[for]` → 包裹 label → 自身文本/value/title/alt |
| `text` | **最深命中**（先按文本匹配所有元素，再剔除"包含其它命中"的祖先） | 否则 `<body>` 也会命中，和 Playwright `text=` 不一致 |
| `css` / `xpath` | `querySelectorAll` / `document.evaluate(ORDERED_NODE_SNAPSHOT_TYPE)` | xpath 需过滤 `nodeType===1` |
| `label` / `placeholder` / `test_id` | `label[for]`/包裹 label、`[placeholder]`、`[data-testid]` | 表单类原语 |
| `exact/contains/regex/glob` | 与 Python 侧同一套规则（`glob` 用 `*`→`.*`、`?`→`.`） | 匹配数 >1 时如实回报，由上层判歧义 |

## 4. 边界（没做，别当成已完成）

- 没做 Native Messaging / 注册表 / 双通道探测（PROD-02）；
- 没做 `input` / `scroll` / `wait_for` / iframe / 虚拟滚动；
- 传输层是本地 HTTP 轮询（120ms），产品化要换 Native Messaging——**指令协议与 content script 不用改**；
- 点击走 `element.click()`，不是坐标点击（顺带绕开 DPI 与遮挡问题）。
