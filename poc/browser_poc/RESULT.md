# PoC-A（浏览器路径 A）验证结果

- 日期：2026-11-29 06:14 (+08:00)
- 环境：Windows / **Chrome 158.0.8127.37** / CPython 3.13.14 / playwright 1.65.2
- 启动方式：`start_chrome_debug.bat`（`--remote-debugging-port=9222` + 独立
  `--user-data-dir`）
- 执行：`uv run python poc/browser_poc/verify_attach.py`

## 验收结果（6/6 通过）

| # | 检查项 | 结果 | 证据 |
|---|--------|------|------|
| 1 | CDP endpoint 可达 | PASS | `Chrome/158.0.8127.37` |
| 2 | `connect_over_cdp` attach + 枚举 tab | PASS | 1 existing tab |
| 3 | role 定位 + 点击生效 | PASS | 点击计数 0 → 2（两次点击） |
| 4 | label 定位 + 录入生效 | PASS | `#username = 'rpa-admin'` |
| 5 | 集合 count（expect: many） | PASS | 匹配 5 个「处理」按钮 |
| 6 | 集合 nth() 单项操作 | PASS | 第 1 行 → 已处理（禁用） |

截图证据：`shots/poc_browser.png`

## 观察与结论

1. **Chrome 158 的独立 profile 要求符合预期**：默认 profile 下
   `--remote-debugging-port` 被忽略（CVE-2025-5419 修复），使用独立
   `user-data-dir` 后一次通过——DESIGN §4 的风险项已实测确认。
2. **attach 模式下语义定位完全可用**：`get_by_role` / `get_by_label` /
   `count()` 全部正常，可访问树无需额外处理（此前作为待验证项）。
3. `connect_over_cdp()` 返回的 `browser.close()` **仅断开连接，不会关闭用户的
   Chrome**——验证结束后浏览器仍在运行，行为符合设计预期（不干扰用户现场）。
4. 集合语义（§5.1）的 `count()` / `nth()` 在真实页面验证通过，为 driver 实现
   提供了基准行为。

**结论：路径 A（CDP 调试端口）可行，作为 PoC 与开发期通道正式确立。**
