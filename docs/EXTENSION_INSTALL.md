# 安装浏览器扩展（路径 B）

> 扩展源在仓库根的 `extension/`（2026-12-01 从 `poc/browser_ext/` 迁出；那个目录只剩 PoC 工具），
> 但**不要在 Chrome 里加载它**：先跑 `elementrpa native install`，它会把扩展部署到
> `%LOCALAPPDATA%\elementRPA\extension`，加载**那一份**。原因见 §4 的「为什么不能直接加载项目目录」。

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

1. 先部署：`elementrpa native install`（会打印扩展目录，通常是
   `C:\Users\<你>\AppData\Local\elementRPA\extension`）
2. 地址栏输入 `chrome://extensions`
3. 右上角打开 **开发者模式**
4. 点 **加载已解压的扩展程序**
5. 选**上一步打印的安装目录**（选到含 `manifest.json` 的这一层），
   **不要选** `<项目根>\poc\browser_ext`
6. 列表里出现 **elementRPA bridge**（**0.4.0**）即成功；旧版显示 `(PoC)` 或版本更低，需移除后重装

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
| 扩展卡片「Service worker」红字 | `config.js` 缺失或被改坏 | 确认 `extension/config.js` 存在，`base` 指向 `http://127.0.0.1:8765` |
| 命令报 `0 命中` | 页面还没加载完 / 目标不在该页 | 等页面 ready；`find` 返回 `count` 可先看命中数 |
| `SELFTEST FAIL: 25s 无 /poll` | 用的是品牌版 Chrome（禁止命令行装扩展） | 自动验证的限制，不影响手动加载；按 §2 手验 |

## 4. 升级扩展

```bash
elementrpa native install     # 重新部署到安装目录，打印版本与文件数
elementrpa native info        # 应显示「扩展目录：…（v0.4.0，与源一致）」
```

然后去 `chrome://extensions` 点卡片上的**重新加载**。

**为什么不能直接加载仓库里的 `extension/`**：Chrome 每次启动都会拿磁盘上的 manifest
重新校验已解压扩展的登记。项目目录会被 `git checkout` / 切分支重写，manifest 一旦变化，
登记就对不上 → 启动时条目被**静默丢弃**，表现为「重启后扩展就没了」。

更隐蔽的是 manifest 从**无 `key`** 改成**有 `key`** 的那一次：旧 id（按路径派生）与新 id
（按 `key` 派生）会同时指向同一目录。Chrome 加载第一个时发现登记 id 与 manifest 的 id 不符
→ 丢弃；轮到第二个时该路径已被占用 → 也丢弃，**两个都没了**。这种幽灵条目在
`chrome://extensions` 里看不见、也点不到「移除」，只能让那个路径消失（改名或删除），
让 Chrome 在下次启动时自行清理。

> 例外：**0.3.0 → 0.4.0 必须移除后重新加载**（`key` 让 ID 从路径派生变成固定值）。
> 之后只要 `key` 不变，点「重新加载」就够；改了 `host_permissions` 会被要求重新授权。

## 5. 原生消息通道（PROD-02，可选）

装了它就不需要 8765 端口：Chrome 自己拉起 host 进程，host 连驱动的命名管道（DESIGN §20）。

```bash
elementrpa native install          # 部署扩展 + 写 manifest + HKCU 注册表，不需要管理员
elementrpa native info             # 注册状态 + 扩展目录/版本一致性 + 与扩展握手（退出码 1 = 不通）
elementrpa native uninstall        # 只删注册，不动扩展目录
```

`install` 会先复制扩展本体（`manifest.json` / `background.js` / `content.js` / `config.js`，
跳过 `*.py` `*.md`）到安装目录，再校验部署副本的 `key` 派生出的 ID 是否仍等于
`allowed_origins` 里那个——`key` 一改就会直接报错，而不是让你对着一条连不上的通道排查。
`info` 会多打一行「扩展目录：…（vX，与源一致 / 源已到 vY → 重新 install）」，用来防止
「你加载的是旧副本，测试结果不可信」。

**扩展必须是 0.4.0，而且要「移除后重新加载」**：0.4.0 加了固定 `key`，
ID 从"按目录路径生成"改成"按 key 生成"（`mbccbedm…`）——只点「重新加载」ID 不会变，
host 的 `allowed_origins` 就对不上。装完最好重启一次 Chrome（它缓存 host 清单）。

判定成功：`elementrpa native info` 打印「扩展：在线，版本 0.4.0」。

| 现象 | 原因 | 处理 |
|------|------|------|
| `Specified native messaging host not found` | 没注册 / 注册后没重启 Chrome | `elementrpa native install`，重启浏览器 |
| `Access to the specified native messaging host is forbidden` | 扩展 ID 与 `allowed_origins` 不符 | 确认扩展是 0.4.0 且已**移除重装**；`elementrpa native info` 会打印当前 ID |
| `host 未连接`（info 超时） | 扩展没加载 / 没启用 / 一直在退避重连 | 看 `chrome://extensions` 卡片状态；host 日志见下 |
| host 反复退出 | 驱动没起（host 连不上管道就退出，属预期） | 先 `elementrpa native info`（它会建管道）或跑一个 `browser="native"` 的脚本 |
| **重启 Chrome 后扩展消失** | 加载的是项目目录（`extension/`），manifest 被 git 改过导致登记失效；或存在同路径的两个 id | 改从 `%LOCALAPPDATA%\elementRPA\extension` 加载（§4 有完整成因） |

host 日志：`%LOCALAPPDATA%\elementRPA\native\host.log`（**stdout 只写帧**，所以日志只能放文件）。

## 6. 卸载

`chrome://extensions` → 卡片右下 **移除**；如需清净，再删 `.cache\profiles\ext-*`。
注册过原生消息的话，再跑一次 `elementrpa native uninstall`（它只删注册，**不删**
`%LOCALAPPDATA%\elementRPA\extension`——那个目录是 Chrome 正在加载的，删了会让卡片报错；
确要清干净就移除扩展后再手工删目录）。
