# 安装浏览器扩展（路径 B）

> 扩展目录：`poc/browser_ext/`（PROD-03 会迁移到 `extension/`）。装一次即可，Chrome 重启后仍在。

## 0. 起桥（三选一，都是同一份实现）

桥是本地 HTTP 服务（`127.0.0.1:8765` / token `dev-poc`），扩展的 service worker 轮询它。
三个入口跑的都是 `elementrpa.extension.bridge`，**不要同时起两个**（端口严格绑定，
第二个会报 WinError 10048）。

```bash
# A. 让驱动自启（推荐）：browser="extension" 时驱动自己绑 8765，等扩展轮询
python -c "from elementrpa import RPA; RPA(browser='extension')"

# B. 手动起桥（多脚本共用，或要反复排查"连不上"）
elementrpa bridge serve          # 默认 8765 / dev-poc
elementrpa bridge info           # 退出码 0 = 桥 + 扩展都在线

# C. PoC 时代的脚本，现在也指向生产桥（想用 REPL poke 时方便）
python poc/browser_ext/serve.py
```

> 升级到扩展 0.3.0 后权限从 `127.0.0.1` 扩到 `http(s)://*/*`，Chrome 会要求重新授权：
> `chrome://extensions` → 找到 elementRPA bridge → 点「重新启用」并确认。

## 1. 在 Chrome 里加载扩展

1. 地址栏输入 `chrome://extensions`
2. 右上角打开 **开发者模式**
3. 点 **加载已解压的扩展程序**
4. 选目录：`<项目根>\poc\browser_ext`（选到含 `manifest.json` 的这一层）
5. 列表里出现 **elementRPA bridge**（0.3.0）即成功；旧版显示 `(PoC)`，需移除后重装

> 品牌版 Chrome 允许**手动**加载；它禁止的只是命令行 `--load-extension`（DESIGN §18.5）。

## 2. 验证能用

先确认桥和扩展都在线：

```bash
elementrpa bridge info     # {"ok": true, "extension_connected": true, ...}
```

要交互式试原语，`serve.py --selftest --interactive` 会拉起一个独立 Chromium
（不影响你已装的 Chrome），看到 `SELFTEST PASS` 后可以敲：

```
find css #login-btn
find role name=登录
click text 登录
read css #click-count
input css #username 中文也行
quit
```

> `--selftest` 用的是 `.cache` 里的副本；**手动加载的那份**只需在
> `chrome://extensions` 里点扩展卡片的「Service worker」看是否报错，
> 以及桥是否持续收到 `/poll`。

## 3. 排障

先问一句「是哪一种连不上」——四种原因处置完全不同（DESIGN §18.7）：

| 现象 | 原因 | 处理 |
|------|------|------|
| `扩展桥连不上 … 10061` | 端口没人监听 | 起桥（上面 A/B/C 任一） |
| `有服务，但它不是扩展桥（/info 404）` | 8765 被别的程序/旧 PoC 桥占着 | 停掉它，再 `elementrpa bridge serve`；或换端口并同步 `config.js` 的 `base` |
| `端口 8765 起不来 … 10048` | 已有桥在跑 | 直接复用（`bridge info` 能通就不用再起）；要另起就 `--port 8766` 并改 `config.js` |
| `扩展没有在轮询桥`（503） | 扩展没装 / 没启用 / **SW 睡着了** | 看卡片是否「已启用」；点一次「重新加载」（有 alarms 每 30s 自我唤醒） |
| `桥拒绝了令牌`（403） | `config.js` 的 token 与桥不一致 | 改成同一个 token（默认 `dev-poc`） |
| 扩展卡片「Service worker」红字 | `config.js` 缺失或被改坏 | 确认 `poc/browser_ext/config.js` 存在，`base` 指向 `http://127.0.0.1:8765` |
| 命令报 `0 命中` | 页面还没加载完 / 目标不在该页 | 等页面 ready；`find` 返回 `count` 可先看命中数 |
| `SELFTEST FAIL: 25s 无 /poll` | 用的是品牌版 Chrome（禁止命令行装扩展） | 自动验证的限制，不影响手动加载；按 §2 手验 |

## 4. 升级扩展

本目录内容变了（例如 0.2.0 → 0.3.0）后，在 `chrome://extensions` 点该卡片的
**重新加载** 按钮即可；不用删了重装。判断版本看卡片上的版本号，或让桥问一次：

```bash
elementrpa bridge info      # 扩展侧版本见 /command 的 info 响应
```

> 卡片显示的还是旧版本号，说明 Chrome 读的是旧代码——点「重新加载」。
> 0.3.0 因为改了 `host_permissions`，重载后 Chrome 会要求**重新授权**。

## 5. 卸载

`chrome://extensions` → 卡片右下 **移除**；如需清净，再删 `.cache\profiles\ext-*`。
