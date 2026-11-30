/*
 * config.js — 默认桥地址（手动加载用）。
 *
 * `run_poc.py` / `serve.py --selftest` 会在 .cache 的副本里覆盖这个文件；
 * 仓库里这份是给「手动加载」场景用的默认值，必须和 serve.py 的默认端口/令牌一致。
 */
self.ELEMENTRPA_BRIDGE = {
  base: "http://127.0.0.1:8765",
  token: "dev-poc",
  poll_ms: 120,
};
