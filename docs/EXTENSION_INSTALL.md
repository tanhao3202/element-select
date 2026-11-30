# 安装浏览器扩展（路径 B）

> 扩展目录：`poc/browser_ext/`（PROD-03 会迁移到 `extension/`）。装一次即可，Chrome 重启后仍在。

## 0. 两条起桥方式（二选一）

```bash
# A. 让驱动自启（推荐）：browser="extension" 时驱动自己绑 8765 端口并等扩展轮询
python -c "from elementrpa import RPA; RPA(browser='extension')"

# B. 手动起桥（多脚本共用，或要反复排查"连不上"）
elementrpa bridge serve          # 默认 8765 / dev-poc
elementrpa bridge info           # 退出码 0 = 桥 + 扩展都在线
```

驱动不再需要 `poc/browser_ext/serve.py`；那份脚本是 PoC 时代的参考实现，两者端口/令牌一致，
但**不要同时起**（端口会冲突，驱动会报"端口被占用"）。

> 升级到扩展 0.3.0 后权限从 `127.0.0.1` 扩到 `http(s)://*/*`，Chrome 会要求重新授权：
> `chrome://extensions` → 找到 elementRPA bridge → 点「重新启用」并确认。

## 1. 原 PoC 流程（仍然可用，用于对照）


> 适用：`poc/browser_ext/`。装一次即可，Chrome 重启后仍在（已解压扩展会被记住）。

## 1. 先起桥（Python 侧）

```bash
python poc/browser_ext/serve.py
```

看到 `桥已在 http://127.0.0.1:8765（token=dev-poc）` 就对了。**这个窗口要一直开着**——
扩展的 service worker 会持续轮询它；关掉桥，扩展就只是空转（不会报错，但也不会干活）。

## 2. 在 Chrome 里加载扩展

1. 地址栏输入 `chrome://extensions`
2. 右上角打开 **开发者模式**
3. 点 **加载已解压的扩展程序**
4. 选目录：`<项目根>\poc\browser_ext`（选到含 `manifest.json` 的这一层）
5. 列表里出现 **elementRPA bridge**（0.3.0）即成功；旧版显示 `(PoC)`，需删掉重装

> 品牌版 Chrome 允许**手动**加载；它禁止的只是命令行 `--load-extension`（DESIGN §18.5）。

## 3. 验证能用

在 Chrome 打开桥打印的测试页地址：
`http://127.0.0.1:8765/page/test_page.html`

然后另开一个终端，让 Chrome 自己开页并进入命令行：

```bash
python poc/browser_ext/serve.py --selftest --interactive
```

它会拉起一个独立的 Chromium 实例（不影响你已装的 Chrome），看到 `SELFTEST PASS` 后可以敲：

```
find css #login-btn
find role name=登录
click text 登录
read css #click-count
input css #username 中文也行
quit
```

> `--selftest` 用的是 `.cache` 里的副本；**手动加载的那份**只需在
> `chrome://extensions` 里点扩展卡片上的「Service worker」看是否报错、
> 以及桥窗口是否持续有请求即可。

## 4. 排障

| 现象 | 原因 | 处理 |
|------|------|------|
| 扩展卡片上「Service worker」红字 | `config.js` 缺失或被改坏 | 确认 `poc/browser_ext/config.js` 存在，内容里 `base` 指向 `http://127.0.0.1:8765` |
| 桥窗口没有任何请求 | 扩展没启用 / 端口不一致 / **SW 睡着了** | 看卡片是否「已启用」；`serve.py --port` 与 `config.js` 的 `base` 必须一致；点一次卡片上的「重新加载」（v0.2.0 起有 alarms 每 30s 自我唤醒） |
| 命令报 `0 命中` | 目标页不是 `http://127.0.0.1:8765/page/...` | content script 只注入 localhost 页面（PoC 的 `matches` 是 `<all_urls>`，但仍需页面已加载完） |
| `SELFTEST FAIL: 25s 无 /poll` | 用的是品牌版 Chrome（禁止命令行装扩展） | 这是自动验证的限制，不影响手动加载；手动验证见 §3 |

## 5. 升级扩展

本目录内容变了（例如版本 0.1.0 → 0.2.0）后，在 `chrome://extensions` 点该卡片的
**重新加载** 按钮即可；不用删了重装。判断版本看卡片上的版本号。

> 如果卡片显示的还是 0.1.0，说明 Chrome 读的是旧代码——点「重新加载」。

## 6. 卸载

`chrome://extensions` → 卡片右下 **移除**；如需清净，再删 `.cache\profiles\ext-*`。
