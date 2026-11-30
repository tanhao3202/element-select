# 浏览器扩展桥 PoC 结果（PROD-01 前置验证）

> 目标不是"做出扩展"，而是回答两个问题：**库里现有的策略链能不能翻成 DOM 查询**、
> **8 个原语够不够用**。结论：都够。

- 时间：2026-11-30（初版 13 项；补 input/scroll/wait_for 后 17 项）
- 运行方式：`python poc/browser_ext/run_poc.py`（不需要调试端口，不需要手动装扩展）
- 浏览器：Playwright 自带 Chromium（`%LOCALAPPDATA%\ms-playwright\chromium-1255`），headless
- 页面：`poc/browser_poc/test_page.html`（桥用 HTTP 在 `127.0.0.1:随机端口` 提供）
- 窗口：480×420（故意开小，页面才会纵向溢出，`scroll` 才测得出效果）

## 1. 结果（17/17 PASS）

| 检查 | 结果 | 说明 |
|------|------|------|
| 扩展打开测试页 | PASS | 由扩展 `chrome.tabs.create` 打开（见坑 2） |
| content script 就绪 | PASS | `ping` 返回页面标题 |
| `find` · role | PASS | `count=1 id=login-btn rect=(344,217,68,36)` |
| `find` · text | PASS | 同一矩形 |
| `find` · css | PASS | 同一矩形 |
| 三条策略指向同一矩形 | PASS | 完全一致 |
| `click` 改变页面状态 | PASS | 计数 `0 → 1` |
| 连续点击累计 | PASS | `1 → 2` |
| `read_text`（text 引擎，最深命中） | PASS | 读回 `"点击次数: 2"` |
| `input` 中文整段写入 | PASS | 值 `中文用户-42`，读回一致 |
| `scroll` 改变 scrollY | PASS | `scrollY=359` |
| `wait_for` · appear | PASS | 元素在 → 立即返回 |
| `wait_for` · 超时 | PASS | 400ms 后报「等待 appear 超时（400ms，当前 0 个）」 |
| 未命中 | PASS | `count=0`，不抛异常 |
| 歧义不猜 | PASS | `css=button` 命中 6 个 → `click` 报「歧义 6 个（不猜）」 |
| `find` · xpath | PASS | `//button[@id='login-btn']` |
| `find` · label | PASS | `label=用户名` → `input#username` |

## 2. 三个必须写下来的坑

1. **品牌版 Chrome 屏蔽 `--load-extension`**
   `chrome.exe` 报 `--load-extension is not allowed in Google Chrome, ignoring.`，
   `--disable-extensions-except` 同样被拒（`extension_service.cc:423/445`）。
   → PoC 改用 **Playwright 自带的 Chromium**（非品牌版）。
   **这条直接决定交付形态**：最终用户的 Chrome 只能**手动在 `chrome://extensions` 加载**
   （见 §5），命令行这条路堵了。

2. **headless 下命令行 URL 不可靠**
   带 `--load-extension` 启动并传 URL 时，`chrome.tabs.query` 只看到一个 `url=""` 的标签页。
   → 改由扩展自己 `chrome.tabs.create({url})`，顺手变成协议里的 `open_tab`。

3. **`match` 挂在 `Strategy` 上，不在 `value` 里**
   第一版把 `match: contains` 写在 `value` 旁边，扩展读不到 → 退化成 `exact`，
   `text=点击次数:` 命中 0 个。**语义位置错一格，行为就是静默的 0 命中**。
   现已对齐：`strategy.match` 优先，`value.match` 可覆盖。

4. **MV3 的 service worker 空闲 30s 会被回收，回收后就再也不轮询**
   实测现场：用户装好扩展、桥起了 20s 收不到一个 poll；但把桥重开、用户点了一下
   `chrome://extensions` 页面后立刻收到 poll，`list_tabs` / `open_tab` / `find` 全部正常。
   原因不是"没装上"，而是**旧版 background.js 只在 SW 启动时调一次 `loop()`**，
   SW 被回收后没有任何事件再来叫它。
   → v0.2.0 加 `chrome.alarms.create("keepalive", {periodInMinutes: 0.5})` +
   `tabs.onUpdated` 唤醒；**升级后需在 `chrome://extensions` 点一次「重新加载」**。

4. **MV3 的 service worker 空闲 30s 会被回收，回收后就再也不轮询**
   实测现场：用户装好扩展、桥起了 20s 收不到一个 poll；但把桥重开、用户点了一下
   `chrome://extensions` 页面后立刻收到 poll，`list_tabs` / `open_tab` / `find` 全部正常。
   原因不是"没装上"，而是**旧版 background.js 只在 SW 启动时调一次 `loop()`**，
   SW 被回收后没有任何事件再来叫它。
   → v0.2.0 加 `chrome.alarms.create("keepalive", {periodInMinutes: 0.5})` +
   `tabs.onUpdated` 唤醒；**升级后需在 `chrome://extensions` 点一次「重新加载」**。

## 3. 语义对齐记录（写给 PROD-01 实现者）

| 库语义 | 扩展实现 | 备注 |
|--------|----------|------|
| `role: {role, name}` | 显式 `[role]` + 隐式 role 启发式（button/a/input/textarea/select/li/h1-6/img/table/tr/td） | `name` 取可及名称：`aria-label` → `aria-labelledby` → `label[for]` → 包裹 label → 自身文本/value/title/alt |
| `text` | **最深命中**（先按文本匹配，再剔除"包含其它命中"的祖先） | 否则 `<body>` 也命中，与 Playwright `text=` 不一致 |
| `css` / `xpath` | `querySelectorAll` / `document.evaluate(ORDERED_NODE_SNAPSHOT_TYPE)` | xpath 需过滤 `nodeType===1` |
| `label` / `placeholder` / `test_id` | `label[for]`/包裹 label、`[placeholder]`、`[data-testid]` | 表单类原语 |
| `exact/contains/regex/glob` | 与 Python 侧同一套规则（`glob`：`*`→`.*`、`?`→`.`） | 命中 >1 如实回报，由上层判歧义 |
| `input` | 原型 `value` setter + `input`/`change` 事件 | 整段设值，**不逐键**（中文/输入法安全，React 受控组件也能感知）；`contenteditable` 走 `textContent` |
| `wait_for` | 50ms 轮询 + `appear`/`disappear` | 超时返回 `ok:false` 与已观察到的命中数 |

## 4. 原语覆盖情况

| 原语 | 状态 |
|------|------|
| `list_tabs` / `open_tab` | ✅ service worker 直接回答 |
| `find` / `click` / `read_text` | ✅ |
| `input` / `scroll` / `wait_for` | ✅ |
| `eval` | ✅（`window.eval`） |

## 5. 交付方式决定（2026-11-30）：手动加载

用户在 `chrome://extensions` 打开「开发者模式」→「加载已解压的扩展程序」→ 选包内 `extension/` 目录。

- 不需要 Chrome 开发者账号、不需要域控、不需要上架审核；
- 代价：安装是**一次性手工步骤**（写进安装引导，配截图），升级时需点一次「重新加载」；
- Chrome 重启后扩展仍在（已解压扩展会被记住），只有删目录/换机器才需要重装；
- PROD-03 打包只需带 `extension/` 目录 + 一页引导，**不需要注册表或商店发布流程**。

## 6. 现在就能手动装（2026-11-30 补）

仓库里补了 `config.js`（默认 `http://127.0.0.1:8765` / `token=dev-poc`），
所以 `poc/browser_ext/` **直接就是可加载的扩展目录**，不再需要先跑脚本生成配置。

```bash
python poc/browser_ext/serve.py                  # 起桥（保持窗口开着）
# chrome://extensions → 开发者模式 → 加载已解压的扩展程序 → 选 poc/browser_ext
python poc/browser_ext/serve.py --selftest --interactive   # 命令行里 poke 扩展
```

`--selftest` 实测：`SELFTEST PASS`，`find css #login-btn` → `count=1 rect=(344,217,68,36)`。
安装与排障步骤见 `docs/EXTENSION_INSTALL.md`。

### 真机验收（2026-11-30，用户自己的 Chrome）

用户手动加载 `poc/browser_ext`（扩展 v0.2.0，ID `bcmilmflgnkdikleiomemcdgogfinlp`），
桥在 8765 上跑一遍协议，**10/10 PASS**：

```
poll: YES（扩展在轮询）
info 版本              0.2.0
list_tabs            1 个标签页
open_tab 测试页        在用户浏览器里打开 test_page.html
ping                 elementSelect PoC test page
find · css / text / role   count=1，三条矩形完全一致 (344,217,68,36)
click 生效            0 → 1
input 中文            value=验过了-2026
```

> 首次失败的原因不是安装，而是 SW 休眠（坑 4）；补 alarms 后重开浏览器即连上。

## 7. 边界（没做，别当成已完成）

- 没做 Native Messaging / 注册表 / 双通道探测（PROD-02）——**传输层是唯一还没产品化的部分**；
- 没做 iframe 穿透与虚拟滚动收集（`texts(scroll_collect)`）；
- 传输层是本地 HTTP 轮询（120ms），换成 Native Messaging 时**指令协议与 content script 不用改**；
- 点击走 `element.click()`，不是坐标点击（顺带绕开 DPI 与遮挡问题）。
