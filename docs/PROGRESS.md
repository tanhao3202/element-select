# elementSelect RPA — 进度与决策记录

## 决策记录

| 日期 | 决策 | 理由 |
|------|------|------|
| 2026-11-29 | 整体架构定为「三库 + 双轨定位」：浏览器元素库 / 桌面元素库 / 图片库，操作层统一 | 业界成熟 RPA 通用模式（UiPath / 影刀同构），Python 生态可完整支撑 |
| 2026-11-29 | 三库底层：Playwright / pywinauto(UIA)+pywin32(SAP) / OpenCV+mss | 见 ARCHITECTURE.md §2 |
| 2026-11-29 | SAP 桌面客户端走 SAP GUI Scripting（COM），不走 UIA | UIA 对 SAP 自绘控件无效；前提是服务器开 `sapgui/user_scripting`（待确认） |
| 2026-11-29 | 浏览器接管：**先路径 A（CDP 调试端口）验证，产品化改路径 B（扩展桥），终态混合双通道** | A 可复用 Playwright 全能力、10 分钟出 PoC；B 解决免重启 / 免独立 profile / 商店分发 |
| 2026-11-29 | 所有项目文件存放于 `D:\Project\elementSelect` | 用户约定 |
| 2026-11-29 | **方案未确认前不写代码，先完善规划** | 用户指令（流程红线） |
| 2026-11-29 | 元素库：分组完全自定义（kind 之外层级自由嵌套）、元素可重命名并按新名调用、库可导出导入跨项目复用（zip + id 重映射） | 用户需求；「组织与定位解耦」——定位信息在记录内部字段，不依赖目录名 |
| 2026-11-29 | 元素记录格式定为 **YAML**（注释即维护笔记）；库固定存于**项目根 `library/`** 文件夹；导入导出走**标准化 CLI/API 唯一通道**，禁止手工拷贝目录（audit 检出结构漂移） | 用户需求；ruamel.yaml round-trip 保注释；pydantic 加载期校验兜底缩进 / 布尔陷阱 |
| 2026-11-29 | 新增 **GUI 元素选择器（ElementPicker）**：库树浏览 + 元素 CRUD + 三种抓取 + 验证高亮（匹配数提示） | 用户需求；M5 里程碑具体化（DESIGN.md §10） |
| 2026-11-29 | 高亮实现定为 **ctypes + Win32 分层透明窗**（零依赖，~60 行）；GUI 框架定为 **Tkinter**（标准库，零依赖）；PySide6 不再引入 | 用户确认：高亮与 GUI 框架是两个独立问题；选择器是开发期工具，界面朴素可接受 |
| 2026-11-29 | 浏览器验证高亮改为 **2 秒后自动消失**（`HIGHLIGHT_MS=2000` + `hide_highlight()`；连续验证取消旧定时器） | 用户要求：不要一直高亮 |
| 2026-11-29 | **存储路径强制 ASCII**（分组目录 `[A-Za-z0-9][A-Za-z0-9._-]*`，中文留在元素 `name` / `_group.yaml` `title`）；**新增对象式访问** `lib.browser.purchase.login.用户名输入框` 与 `rpa.elements.<...>.click()`（GroupView + ElementProxy） | 用户要求：路径不用中文 + 用 `元素库.分组名.元素名` 调用 |
| 2026-11-29 | 新增**集合型元素**支持：信封 `expect: one\|many`；`query()` 惰性集合 API（nth 重解析防 stale、mutation_safe 循环、scroll_collect 虚拟滚动）；验证语义按 expect 区分歧义 | 用户需求：多相似元素先取列表再循环操作（DESIGN.md §5.1） |
| 2026-11-29 | 新增**参数化元素**：`params` 声明 + 策略值 `{{name}}` 占位符，resolve 前渲染；`MissingParam` 错误；`match: exact/contains/regex/glob` 匹配模式；GUI 参数试值区 | 用户需求：属性值按规律变化时如何传值再识别（DESIGN.md §5.2） |
| 2026-11-29 | 参数化补充：**多参数**同时传入（缺失一次报全）；**XPath 引号安全**（占位符连同引号整体替换，含引号值走 `concat()`）；通配符适用矩阵（css/xpath 不支持 `match`，浏览器仅 XPath 1.0 无 `matches()`） | 用户追问：多参数怎么办 / 是否支持通配符查找 |
| 2026-11-30 | **建立 git 仓库并完成首次提交**（基线 v0.1.0）；`.gitignore` 排除 `.venv/`、`__pycache__`、`.cache/`、`.ruff_cache/`、Chrome 调试 profile、临时截图（`poc/*.png|*.bmp`） | 用户要求保存进度 |
| 2026-11-30 | 推送 Gitee 并**以合并方式**接入远端初始 README（未 force push）；本地分支改名 `master` 对齐远端默认分支 | 用户指定远端地址；远端已有 Initial commit，避免覆盖 |
| 2026-11-30 | **README 替换为项目说明**（中英双版）：特性、快速开始、最小示例、目录结构、文档索引、路线图、已知限制 | Gitee 模板文案无实际信息 |
| 2026-11-30 | **待办清单固化为 `docs/ROADMAP.md`**：任务 ID + 勾选框 + 依赖图 + 验收标准 + 版本门禁；待办以 ROADMAP 为准，PROGRESS 只记已完成与决策 | 口头清单无法追踪依赖，也无法判断"做完" |
| 2026-11-30 | **v0.2.0 完成 P0 全部 11 项**：CLI（6 命令）· 导入导出（manifest+SHA256+id 重映射）· 抓取截图 · URL 守卫 · 断线自愈 · wait/assert/scroll · 集合增强 · 多标签/iframe · 分组标题 | 按 ROADMAP 顺序自主开发；98 项测试全绿 |
| 2026-11-30 | 导入冲突语义定为 **merge=安全重映射**（不覆盖，冲突 id 全部改新 id + 引用/截图同步改名，同名加 ` (2)`）；`overwrite` 仅同分组同 id | 早期设计稿写"merge 按 id 覆盖"，实现时判断"不丢用户数据"优先；已回写 DESIGN §9.5 |
| 2026-11-30 | `url_pattern` 守卫**默认开启**（`strict_url: true`），错页抛 `ContextMismatch`；有意跨页可关 | 防止同选择器在错页误点，是安全项而非便利项 |
| 2026-11-30 | 断线自愈**只重试一次**，失败信息保留 CDP 地址与启动脚本 | 无限重连会掩盖真实故障 |
| 2026-11-30 | `texts(scroll_collect=True)` 采用**按文本去重**收集 | 虚拟列表无法可靠区分同文本行；逐项操作仍走 `nth(i)`，限制已写入 DESIGN §5.1 |
| 2026-11-30 | **P4 体验项落地 UX-02~05**：搜索过滤（含祖先分组中文标题）· 库操作菜单 + 体检页签 · 库树显示分组标题 · 窗口/列宽记忆 | 这四项是"能不能顺手用"的门槛，且不依赖外部环境（桌面/SAP 都卡在真机验证） |
| 2026-11-30 | 界面状态存 `<project>/.cache/picker-ui.json`（**不进 `library/`**），字段级容错 + 原子写盘 | UI 状态是可丢弃数据，不该进库、进导出包、进 git；坏文件不能让选择器起不来 |
| 2026-11-30 | 搜索过滤刷新时用内部标志屏蔽 `<<TreeviewSelect>>` | 否则每次改搜索词都会重新加载详情，把用户未保存的编辑稿冲掉 |
| 2026-11-30 | GUI 导入固定 `conflict="merge"`，不在弹窗里做三选一 | merge 是唯一不丢数据的选项；skip/overwrite 属高级用法，留在 CLI |
| 2026-11-30 | 工具栏由一行改三行（项目 / 库操作 / 搜索），库操作收进 `Menubutton` | 125%/150% 缩放下单行按钮被挤出窗口（实测溢出约 100px），换菜单比缩小控件更稳 |
| 2026-11-30 | `texts(scroll_collect)` 收尾改为**两轮静止且无新增才停** | 全量跑测时偶发漏行：最后一批行渲染慢于 120ms 就被判定"到底了"。已在设计上把"到底"与"渲染完"分开 |
| 2026-11-30 | **发布 v0.2.1**（UX-02~05 + 版本号/CI 收尾），不再把未发布增量攒到 v0.3.0 | master 已含 4 项新功能，继续挂 0.2.0 会让同一版本号对应两种代码状态，CHANGELOG 与 tag 的边界无法界定 |
| 2026-11-30 | `__version__` 改为 `importlib.metadata.version("element-select-rpa")`，未安装时兜底 `0.0.0+unknown` | 硬编码 `0.1.0` 与 `pyproject` 的 0.2.0 早已脱节；靠人工同步版本号必然漏改，不是偶然 |
| 2026-11-30 | CI 采用**标准 GitHub Actions 配置 + 本地闸门脚本**双轨，暂不接 Gitee Go | Gitee 个人仓库不提供托管 CI（Gitee Go 属企业版）；workflow 可移植，`scripts/ci.sh` 与 CI 共用同一套命令，杜绝"本地绿、CI 红" |
| 2026-11-30 | **DESK-01 按「只读先行」落地**：先做窗口枚举 + 控件树 dump，不做点击/输入 | 先用真实业务软件验证 UIA 可行性（影刀 WPF：200 控件 / 1109ms 通过），再定定位模型，避免返工 |
| 2026-11-30 | 桌面 dump 的 path 用 `Type[index]`（同 control_type 兄弟内计数），不复用 §3 的 `pane>button#3` 写法 | 实现简单、稳定可复现；DESK-02 做策略时在两种写法间映射，不强迫用户改写已有库 |
| 2026-11-30 | `pywinauto` 用 `sys_platform == 'win32'` 环境标记并惰性导入 | Linux CI 与 macOS 开发者可正常 `import elementrpa`；缺依赖时错误信息自带修复命令 |
| 2026-11-30 | 抓取（DESK-03）不用裸 `ElementFromPoint`，改为「rect 包含该点 + 面积最小」二次判定 | 实测影刀按钮中心反查返回覆盖层 `TaskBarView`，直接采信会抓到透明层而非目标按钮 |
| 2026-11-30 | 抓取参数化（UX-01）的替换逻辑放 `core/render.py` 的 `slice_to_placeholder()`，不埋在 GUI | 纯字符串操作、无 UI 依赖，可直接单测；将来 CLI / API 抓取可复用同一实现 |
| 2026-11-30 | 桌面引擎命名沿用 DESIGN §3 的 `uia_*` 前缀，共 5 个（补 `class_name` / `control_type`） | `text` 在桌面语境下歧义（UIA Name vs 文本内容）；实测同一 `automation_id` 挂了 5 个控件，靠 class / type 消歧是必需的 |
| 2026-11-30 | `locate` 遇到歧义**不猜**（跳过并报「歧义 N 个」），`read` 作为只读例外取第一个 | 桌面同名控件远多于网页，取第一个等于"点哪个看运气"；读取无副作用，放宽可接受 |
| 2026-11-30 | 门面按 `target.kind` 路由，脚本不感知驱动；桌面侧只开 `click/input/read/count` | 一个 `RPA` 会话同时管浏览器与桌面，脚本写法不变；没实现的动作显式抛 `UnsupportedAction` 而非静默降级 |
| 2026-11-30 | 桌面驱动按 `app` 选择器缓存（同窗口复用、换窗口先 `close`） | 每次动作重新 attach 会重建 COM 连接与控件树 dump；实测全量 dump 200 控件需 1109ms，复用能省掉这笔开销 |
| 2026-11-30 | 最小化窗口**默认报错**（`WindowMinimized`），不自动还原；`attach(..., restore=True)` 才还原 | 自动还原会抢焦点、改变用户桌面状态；RPA 里"窗口没在前台"应是显式决策而不是隐式副作用 |
| 2026-11-30 | 桌面 `click` 拒绝 `button="right"` / `double=True`，抛 `UnsupportedAction` | 静默按左键会让人以为点了右键；宁可报错让人知道 UIA 侧只实现了单击 |
| 2026-11-30 | 桌面抓取的**窗口**用 Win32 `WindowFromPoint`，**控件**用「rect 包含点、面积最小、更深优先」，两者都不用 `ElementFromPoint` | 实测反查返回覆盖层 `TaskBarView`；几何与 Z 序不会骗人。抽成 `_nodes_at()` 纯函数并单测，防止以后退回旧写法 |
| 2026-11-30 | 抓取产物的 YAML 组装放 `picker/grab.py`（纯函数），GUI 只负责交互 | 14 项形状/几何测试可在无桌面、无 Tk 的 CI 里跑；也避免 app.py 继续膨胀 |
| 2026-11-30 | `GrabDialog` 改收 `summary` / `source` 两个字符串，不再收 `info` + `page_url` + `browser_version` | 浏览器与桌面共用同一个确认对话框；格式化职责回到调用方，对话框只管展示与勾选 |
| 2026-11-30 | 桌面元素**不入库截图** | 截屏裁剪需要 mss（IMG-01 的依赖）；先用 `capture.note` 记录窗口/进程/矩形，`audit` 不对桌面报缺失 |
| 2026-11-30 | 桌面验证用 `locate_first`（歧义容忍）而不是 `locate` | 高亮是预览、无副作用；`locate` 的唯一性要求是给"点哪个"兜底的，用在预览上会让常见目标直接报错 |
| 2026-11-30 | 高亮叠层靠"抢一次焦点再归还"实现不打扰 | Tk 映射新 Toplevel 必然激活，Tcl 层无法阻止；纯 Win32 分层窗可彻底解决，但代码量翻倍，先记入已知代价 |
| 2026-11-30 | 图片库**拆成两个引擎**：`template`（库内匹配，带 `templates`）+ `image`（跨库引用，带 `ref`） | 早期草案两者同名，`Strategy` 校验会自相矛盾（同一引擎既要 `ref` 又要 `templates`）。拆开后每种语义只有一种形态，YAML 读起来也不歧义 |
| 2026-11-30 | 图片变体**按缩放挑模板，不缩放模板** | `cv2.resize` 让模板变糊，分数普遍掉 0.1 以上；宁可存 100/125/150 三份，运行时挑最接近的，且挑不到时全部依次尝试而不是直接失败 |
| 2026-11-30 | `templates[].file` **相对元素 YAML 所在目录**；门面按分组目录缓存驱动 | 与 `shots/`、`tpl/`「二进制独立子目录」的库约定一致；跨分组共用驱动会让模板路径解析串台 |
| 2026-11-30 | 图片抓屏前**先判桌面是否可交互**（`GetForegroundWindow()==0` 即拒绝） | 实测锁屏时 GDI 返回全黑帧，而黑模板与黑屏是"满分匹配"——静默产出 score 1.0 的假命中比报错危险得多 |
| 2026-11-30 | 模板读取用 `np.fromfile + cv2.imdecode`，不用 `cv2.imread` | `cv2.imread` 在 Windows 上读不了非 ASCII 路径；`tpl/搜索指令_100.png` 这类中文名是常态，不是边缘情况 |
| 2026-11-30 | 图片元素只支持 `count` / `click`（IMG-02 补齐点击），`input` / `read` 永远报错 | 像素没有读写语义；点击先只做左键单击，双击让用户在库里拆成两次 click，避免"半套动作"看起来像全支持 |
| 2026-11-30 | 图片兜底**只认链尾**，并在 `Target` 校验阶段就拒收越位的 `image` 策略 | 兜底放在中间会让它后面的引擎永远赢不了，而超时预算看起来还"正常"，属于最难查的静默错误 |
| 2026-11-30 | 兜底有**独立超时**（`Strategy.timeout`，默认 2000ms），不共享主链预算 | 共享会让一次失败等两轮完整超时，流程体感极差（ROADMAP 早已写明，这次落地） |
| 2026-11-30 | 点击坐标做**物理→逻辑换算**，不把进程改成 DPI-aware | 改成 DPI-aware 会连带改变 Tk 缩放语义与选择器已实现的高亮换算；换算只发生在点击一处，影响面最小 |
| 2026-11-30 | 桌面 `count` 返回 0 时也补一次图片兜底 | UIA 的 `count` 按约定不抛异常，只报 0；不补位就会出现"click 能兜、count 不能"的不一致 |
| 2026-11-30 | 图片目标只支持 `count` / `click`，`read` / `input` 一律报错 | 像素没有读写语义；伪造"读到了"比报错更糟 |
| 2026-11-30 | 抓屏"桌面不可用"判定加 3 次短重试 | 窗口切换瞬间 `GetForegroundWindow()` 会短暂为 0，一次判定就把正常桌面误报成锁屏 |
| 2026-11-30 | 图片抓取用**框选**（不是点选），叠层在逻辑像素、落盘在物理像素，转换只放在两处边界 | 图片库没有 DOM/UIA 那种可查询的"真相来源"，用户画出来的矩形就是唯一依据；把换算收敛到 `to_physical_box` / `to_logical_box` 两个纯函数，125%/150% 才能测 |
| 2026-11-30 | 模板命名 `tpl/<元素名>_<缩放>.png`，中文保留 | 分组内元素名唯一（`DuplicateName` 保证），所以不需要先分配 id 就能定名；缩放后缀天然区分 100%/150% 两份变体；中文名能读（IMG-01 的 `np.fromfile + cv2.imdecode`） |
| 2026-11-30 | 同名再抓**默认追加变体**，不新建同名元素 | 变体本来就是同一目标的不同外观/缩放；拆成两个同名元素会让 `expect: one` 的语义变含糊，也让"找不到时该试哪个"失去依据 |
| 2026-11-30 | 框选小于 4×4 视为误点、不关闭叠层 | 鼠标手抖不该生成垃圾模板，也不该逼用户重开一次抓取 |
| 2026-11-30 | 图片元素的「验证（编辑稿）」直接做真实匹配 + 高亮，不再提示"未实现" | 库里有元素就必须能验证，否则抓完还是黑盒；复用 `locate_first` + 2 秒红框，与桌面验证一致 |
| 2026-11-30 | 图片匹配以 `capture.rect` 为**先验**：只搜抓取矩形附近，别处命中一律丢弃（`hint`，默认开） | 弱模板在别处拿 0.9+ 是常态（实测 0.978），而 `click` 是破坏性动作；"没找到 + 说清原因"比"点在别的按钮上"安全 |
| 2026-11-30 | 未命中时在 `capture.rect` 上画**橙色**边框（无填充） | "验证失败"如果屏幕上什么都不画，用户无法判断是"界面变了"还是"抓错了"；橙色与命中的红框区分开 |
| 2026-11-30 | `multi: true` 不受 hint 限制 | 计数语义是"屏幕上有几个"，只看家门口会给出错误答案 |
| 2026-11-30 | 截图改到**主窗口仍隐藏**时执行（+80ms 重绘等待） | 否则可能截到半透明叠层（整图偏暗）或刚 `deiconify` 的选择器自己，模板"天生不匹配" |
| 2026-11-30 | `_draft_target()` 以存盘目标为底，只覆盖可编辑字段 | 只按控件重建会丢掉 `capture` / `app` / `context`：图片验证失去搜索先验，桌面验证直接报缺 `window_title` |
| 2026-11-30 | 流程文件放 `library/flows/`（跟库一起导出），但**不进元素索引** | 流程引用全是库内元素，整库导出才是一套可交付方案；元素库只扫 `tgt_*.yaml`，所以 `list`/`audit`/分组树零影响 |
| 2026-11-30 | 步骤引用**只能向后看**（`{{steps.x}}` 必须已执行），加载期就报错 | 前向引用不会立刻炸：它会在第 5 步才失败，而此时前 4 步已经点过按钮 |
| 2026-11-30 | 渲染在**重试之外**做一次；变量缺失抛 `FlowInvalid` 而不是当步骤失败 | 变量缺失是配置错误，重试没有意义；把它当步骤失败会写出"试了 3 次仍失败"的误导性报告 |
| 2026-11-30 | 失败默认 **abort**，本版不提供 `continue` | 用户决策：没有汇总报告时"继续跑"只会把错误状态叠成假象，等 RUN-03 能标注"踩在错误状态上"再放开 |
| 2026-11-30 | 失败截图**先元素后全屏**，截图本身失败不影响失败结论 | 证据取不到只该丢证据，不能掩盖原始异常（否则排查会被"截图失败"带偏） |
| 2026-11-30 | 桌面/图片的 `wait` 只收 `appear`/`disappear`，`assert_that` 不收文本类条件 | 像素与 UIA 没有可信的 enabled/文本语义；拒收并列出支持项，好过做一次假的比对 |
| 2026-11-30 | 整串只有一个占位符时**保留类型**（`{{steps.rows.matched}}` → int） | 否则 `count` 比较要依赖字符串强转，`"3" == 3` 这种坑迟早踩到 |
| 2026-11-30 | 数据列一律按**文本**读，CSV 用 `utf-8-sig` | `0012` 变成 `12`、BOM 变成列名里的 `\ufeff`，都是跑通之后才发现的静默错值；文本化能一次挡掉 |
| 2026-11-30 | 缺列在**跑第一行之前**校验，退出码 2 | 跑完 20 行才发现少一列，等于白跑；错误里带列名、行号、表头清单 |
| 2026-11-30 | HTML 报告**自包含**（内联 CSS、无 JS/CDN、截图相对路径） | 排障现场常常没网；整个 `reports/run-*` 目录能直接打包发给别人 |
| 2026-11-30 | 重试曲线三档 `none/linear/exponential` + `max_interval_ms` | 三次重试挤在一秒里没有意义；指数退避是给"界面自己缓过来"留时间，同时避免无限拉长 |
| 2026-11-30 | DPI 漂移时允许**重采样兜底**，但必须标 `degraded` | 与 §13.3「挑变体不缩放」不冲突：没有对应 DPI 的变体时重采样是唯一能命中的办法；冒充干净命中会让后续排障误判 |
| 2026-11-30 | 重采样仍不中 → `EnvironmentMismatch`（而非普通超时） | "界面变了"和"换机器/换缩放"是两类问题，给的修复动作完全不同（重新框选 vs 改回缩放） |
| 2026-11-30 | 凭据**整文件**加密（名字 + 值一起进 DPAPI blob） | 只加密 value 会泄漏"这台机器连哪些系统"；文件名同样是敏感信息 |
| 2026-11-30 | 凭据**绑定 Windows 用户 + 机器**，不随库迁移 | 库要能随便拷给别人、进 git；凭据跟着走等于把密码一起交付。代价是换机器重录，写在文档里 |
| 2026-11-30 | `cred set` **不接受命令行明文** | `--value xxx` 会进 shell history、进程参数列表，还能被任务管理器看到 |
| 2026-11-30 | 报告里凭据步骤记 `<cred:name>`（不是 `<cred>`） | 排障时要知道"用的是哪条凭据"，但不能看到值；名字本身不敏感 |
| 2026-11-30 | UIPI **先检测再报错**，读不到级别时放行 | 读 token 失败（老系统/权限不足）不能变成"所有窗口都打不开"；反过来静默点不动是最难查的失败 |
| 2026-11-30 | 不做 `{{env.X}}` 环境变量引用 | 环境变量会进子进程、进程列表、常被日志采集；需要时由调用方自己读 `os.environ` 传 vars |
| 2026-11-30 | 扩展桥 PoC 先只做 3 原语，**先证策略翻译**再谈产品化 | 策略翻译不过，后面全是白干；13/13 通过后才知道 role/text/css 能落到同一节点 |
| 2026-11-30 | PoC 传输层用**本地 HTTP 轮询**（零依赖），不用 Native Messaging | 传输层是 PROD-02 才换的东西；先证 DOM 语义，别把两件事绑在一起 |
| 2026-11-30 | 点击走 `element.click()`，不做坐标点击 | 绕开 DPI 与遮挡问题；坐标点击是图片库的活 |
| 2026-11-30 | `text` 引擎取**最深命中** | 否则 `<body>` 也命中，和 Playwright `text=` 不一致；先在 PoC 里对齐，省得 PROD-01 返工 |
| 2026-11-30 | **品牌版 Chrome 已禁止 `--load-extension`**，PoC 改用 Playwright Chromium | 这条直接决定 PROD-03 交付形态：只能手动加载/商店/企业策略，不能再假设命令行装扩展 |
| 2026-11-30 | 扩展**手动加载**交付，不上商店、不写企业策略 | 商店要账号+审核+每次发版重审，RPA 工具改动频繁；企业策略个人用户装不上。代价是一次性手工步骤，写进安装引导即可 |
| 2026-11-30 | `input` 用**原型 value setter + input/change 事件**，不逐键 | 逐键会被输入法吞字（中文必翻车）；受控组件（React/Vue）只认原生 setter 触发的变化 |
| 2026-11-30 | `wait_for` 用 50ms 轮询而非 MutationObserver | PoC 阶段先保证"语义与库一致"（appear/disappear + 超时如实报错），性能优化等 PROD-02 再谈 |
| 2026-11-30 | 扩展通道做**并列驱动**，不给 Playwright 抽传输层 | CDP 路径依赖 Locator/nth/texts/iframe/stable，扩展没有对等能力；抽层等于重写 Playwright。代价是两套实现要同用例跑两遍（§19.6） |
| 2026-11-30 | v1 明确**拒收** `query` / 坐标点击 / iframe / 元素截图 / 文本类断言 | 半成品语义比"不支持"更危险：静默降级会让人以为跑通了。全部 `UnsupportedAction` + 给替代做法 |
| 2026-11-30 | 探测顺序 `auto` = **CDP 优先，再扩展** | CDP 能力全（抓取、iframe、截图都在），能用就不该退到扩展；扩展是"不想改启动方式"时的降级通道 |
| 2026-11-30 | `ActionResult` 加可选 `transport` 字段（报告显示通道） | 同一流程两条通道失败原因不同，排障第一句要问"这次走的哪条" |
| 2026-11-30 | 扩展通道的 `rect` 只用于报告，不进动作路径 | `getBoundingClientRect()` 是视口坐标，不是屏幕坐标；按坐标点的做法在扩展通道下会点错 |
| 2026-11-30 | **PROD-01 落地**：桥提升为 `elementrpa/extension/bridge.py`（新增 `/info` + `/command`），驱动 `drivers/extension.py`，门面 `browser=` 路由 | PoC 的 `enqueue()` 是同进程调用，进程外必须有 HTTP 入口；`/info` 同时充当存活探针与 `auto` 的判据 |
| 2026-11-30 | `auto` 探测**不产生副作用**（只读 `/info`）；`extension` 模式才自启桥并等首个 poll（8s） | 探测里起进程/绑端口会让"试一下"变成"改了环境"；显式选了模式才该动手 |
| 2026-11-30 | 歧义判定从 content script **上移到驱动**（`click/read/input` 支持 `index`，不传时保留旧行为） | DOM 层不知道 `expect: one/many`；不上移就会出现"同一份库 CDP 点第一个、扩展报歧义" |
| 2026-11-30 | 扩展的 `targetTab()` 从"只认 127.0.0.1"放开到任意 http(s) 页，并加 `use_tab` 固定目标 | 原实现只服务 PoC 测试页，接真实业务页必须放开；固定 tab 是驱动与 SW 一致的前提 |
| 2026-12-01 | **已解压扩展的加载目录必须与版本库解耦**：Chrome 加载 `%LOCALAPPDATA%\elementRPA\extension`，`native install` 负责部署（跳过 `*.py`/`*.md`，校验 `key`→ID），不再加载 `poc/browser_ext`；`native info` 报告版本漂移 | 真机实测「重启后扩展消失」：同一 path 上并存路径派生 id（`bcmilmfl…`，0.3.0 无 `key`）与 key 派生 id（`mbccbed…`，0.4.0），Chrome 启动时前者 id 不符、后者路径被占，**两个都丢**；幽灵条目在 UI 里点不到「移除」。项目目录还会被 git 改写，manifest 一变登记就失效（DESIGN §20.11） |
| 2026-12-01 | **host 保持纯透传，`info` 由扩展回答**（修正 §20.2 原草案"host 自己答"） | S1 的 host 实现就是透传，且实测 `info` 由 `background.js` 返回版本；让 host "理解"命令意味着协议要维护两份语义，三通道一致性反而更难保证 |
| 2026-12-01 | native 探测**允许起一次管道**（对 §19.5「探测不产生副作用」的必要偏离） | 不真的起 `PipeServer` 就无法知道 host 在不在；它不绑端口、不写注册表，探测失败立即 `close()`，最坏代价是 `auto` 多花 1s |
| 2026-12-01 | `browser="native"` 用 `transport` 构造参数而非新建驱动类 | 驱动逻辑（12 方法 + 能力拒收）与传输无关，复制一份必然分叉；`BridgeClient` Protocol 把差异压到三方法 |
| 2026-12-01 | 一致性验收**拆两层**：传输层（native vs extension，进 CI）与定位实现层（cdp/extension/native，真机脚本） | 两层变量不同：前者只换通道、共用同一份 content script，可确定性断言；后者是 Playwright 与 content script 两种定位实现的比较，必须真浏览器。硬塞进一个用例会让 CI 依赖真机，双双变脆 |
| 2026-12-01 | "host 崩溃"用例**必须配一条"host 活着但沉默"的对照** | 两者在传输层是同一个 `PipeTimeout`，只靠 `server.connected` 区分；没有对照，崩溃那条可能只是因为超时预算不够而"通过" |
| 2026-12-01 | **扩展本体迁到仓库根 `extension/`**，`poc/browser_ext/` 只留 PoC 工具（bridge/serve/run_poc/RESULT） | DESIGN 自 §19 起就写"最终是 `extension/`"，但代码一直读 `poc/browser_ext`，导致提示文案里"打包后为 extension/"的括号越攒越多。PROD-03 要打包，再迁就得同时改打包脚本和代码；先定死目录，打包只需"把 `extension/` 塞进产物" |
| 2026-12-01 | 打包**不带浏览器**（不打包 Chromium/Chrome for Testing） | 最终用户机器上已有 Chrome；带一份 Chromium 会让产物再涨 150 MB，且用户还得在新浏览器里重新登录。代价是扩展只能手动加载一次（见下一条） |
| 2026-12-01 | 冻结后**两个根分开**：`bundle_root()` = `_internal/`（只读资源），`data_root()` = exe 所在目录（`library/` 等用户数据） | 合成一个根会二选一地犯错：全放 `_internal/` 则升级替换程序目录时连带删库；全放 exe 目录则 PyInstaller 的 `--add-data` 目标对不上。分开之后"升级只覆盖程序文件"天然满足"不丢 library"，不需要迁移逻辑 |
| 2026-12-01 | 选择器在库不存在时**主动询问建库**，而不是只弹错误框；项目目录本身不存在时只报错不建 | 真机反馈：便携包解压后双击 picker 直接看到 `library root does not exist`，而随包 `使用说明.txt` 恰好把「双击 picker」写成第 1 步 —— 照着说明做必然撞墙。建库本就是 `setup` 的一部分，四个目录、无参数、无副作用，GUI 自己做掉比让用户去命令行更合理；但父目录不存在说明路径打错了，此时静默建目录会把错误固化下来 |
| 2026-12-01 | 启动改为**先选项目目录**（默认上次），缺库直接建、不再多问一次；"上次的项目"存 `app_dir()` 而非项目内 | 上一条的"询问"是补丁：真正的缺口是**打开哪个库**从来没被显式问过（靠 `--project` 或 exe 所在目录猜），所以先撞墙再补救。改成先问再定，"没有库"就自然等价于"新项目"，建库也无需再确认。记忆文件必须放在用户级目录：要知道"上次是哪个项目"，恰恰是在知道项目之前 |
| 2026-12-01 | `app_dir()` **不跟随** `data_root()` | 便携包会被复制/移动到别的机器，`data_root()` 跟着 exe 走，把它当用户状态目录会让"上次的项目"随包复制而丢失；用户级目录才符合"这台机器上我上次用的是哪个库"的语义 |
| 2026-12-01 | PROD-03 原验收项「改写桌面快捷方式指向调试 profile」**判定不可行**，改为 `elementrpa chrome` 一键起独立 profile | Chrome 136+ 拒绝在默认 profile 上开 `--remote-debugging-port`（`DevTools remote debugging requires a non-default data directory`），所以"用户日常 Chrome 静默带调试端口"这条路已经不存在；能做的只有独立 profile 的显式启动。junction 骗过路径检查的方案**不采用**——有实测报告称会触发 App-Bound Encryption 销毁逻辑导致 Cookie 清零，风险不对称 |
| 2026-12-01 | **立项 PROD-06：扩展抓取 + 页内高亮**（含任务拆解，见 `ROADMAP.md §7.1`） | Chrome 136+ 禁止默认 profile 开调试端口，日常浏览器只能走扩展；而 picker 的抓取/高亮硬编码 CDP，导致"能执行不能拾取"。影刀/实在同为 native host + crx，路线已验证 |
| 2026-12-01 | PROD-06 **边界写死**：iframe / 元素截图 / 集合 / closed shadow DOM 本次不做 | 不写死会验收扯皮；iframe 内元素必须明确报"用 CDP 通道"，不能静默 0 匹配 |
| 2026-12-01 | PROD-06 **T5 改道**：候选推导抽成 `core/candidates.py`，两条通道共用；取消 JS 版 | 两条通道产出同一个 info 字典，Python 一份实现天然一致、只测一遍；JS 版会产生两份推导逻辑漂移。代价是候选计数过一次桥（5~8 条，实测 <100ms） |
| 2026-12-01 | 拾取超时预算 = 页面计时器 + 5s slack | 两边同时到点会先报"桥超时"，误导排障；让页面先决定 cancelled |
| 2026-12-01 | 扩展高亮用**页内绿框**，不复刻 Playwright outline | 视觉等价（2 秒自消失），且不依赖 CDP API |
| 2026-12-01 | picker 抓取在**工作线程另建同通道驱动** | Playwright 同步对象绑定创建线程，不能跨线程复用；两条通道保持同一形态最简单 |
| 2026-12-01 | `/page/*` 响应加 `Cache-Control: no-store` | 实测踩坑：给测试页加了自动化钩子，Chrome 仍返回缓存旧版，导致「钩子没触发」被误判成钩子坏了，白查半小时 |
| 2026-12-01 | 真机验证用测试页的 `?autoclick=` 钩子，而不是 `eval` 合成点击 | 测试页 CSP 禁 `unsafe-eval`；且 `el.click()` 的 clientX/Y 为 0，pick 的 `elementFromPoint` 取不到元素，必须派发带坐标的 `MouseEvent` |
| 2026-12-01 | 扩展版本号必须随 `content.js` 改动同步升（0.4.0→0.5.0） | `extension_status.in_sync` 只比 `version`；这次改了脚本没升版本，部署目录与源"看起来一致"，验证跑到一半才发现浏览器里还是旧原语。已登记为技术债（加文件指纹） |
| 2026-12-02 | 交互动作（拾取/验证）**跟随活动标签页**，脚本动作保持钉住标签页 | `open_tab` 的钉子是给脚本用的；实测用户在自己页面点抓取，红框画在我开的测试页上（"抓不了我打开的页面"）。`follow_active_tab()` 复用已有 `use_tab`，不需扩展改动、不需重载 |
| 2026-12-02 | 交互动作（拾取/验证）**跟随活动标签页**，脚本动作保持钉住标签页 | `open_tab` 的钉子是给脚本用的；实测用户在自己页面点抓取，红框画在我开的测试页上（"抓不了我打开的页面"）。`follow_active_tab()` 复用已有 `use_tab`，不需扩展改动、不需重载 |
| 2026-12-14 | 仓库镜像到 GitHub（`github` 远端），CI 托管定案在 GitHub Actions；junit 失败摘要用 `scripts/ci_annotate.py` 转 check-run 注解 | 公开仓库日志下载需认证，注解匿名可读，排障不依赖登录 |
| 2026-12-14 | 技术债清理：native 管道超时踢客户端 + 非阻塞 Peek 读；扩展 `in_sync` 增加内容指纹；策略链重写按 engine 复用节点保注释 | 三项都有明确修法且影响日常使用；同步读 + Disconnect 会卡死（实测），`CancelIoEx` pywin32 不可用，故改为轮询读 |
| 2026-12-14 | **v0.9.0 发布**：PROD-06 扩展抓取 + PROD-05 CI 托管 + 三项技术债清理合并为一个 minor 版本 | PROD-06 是用户可感知的新能力，PROD-05/技术债是稳定性与质量项；版本号按语义化取 0.9.0，v1.0.0 留给「干净机器解压即用」终验 |
| 2026-12-14 | 桌面 `match` 从「静默忽略」改为「显式拒收」，`locate_first`/`read` 的逐策略容忍不再吞 `ElementRPAError` | 通配只实现了浏览器通道；桌面写 match 被静默当精确匹配执行，与 css/xpath 的拒收风格不一致；补全桌面模糊匹配留待后续（`_matches` 加 pattern 即可） |
| 2026-12-14 | 桌面文本引擎（uia_name / automation_id / class_name / control_type）补齐 `match`（contains/regex/glob，语义与浏览器一致）；`uia_path` 保持拒收 | 通配矩阵至此全通道对齐：浏览器四个文本引擎、桌面四个文本引擎都支持，css/xpath/uia_path（结构定位）显式拒收；glob 复用 `glob_to_regex` 与浏览器同源 |


## 里程碑

- [x] **M0 方案设计**：三库架构 + 底层选型 + A/B 路径分析（2026-11-29）
- [x] **M1 浏览器路径 A PoC**：Playwright attach 已开 Chrome → 点击 / 录入验证
  （**2026-11-29 通过，6/6 checks**，Chrome 158.0.8127.37）
  - [x] PoC 代码：`poc/browser_poc/`（start_chrome_debug.bat / verify_attach.py / test_page.html）
  - [x] 运行验证通过，验收记录见 `poc/browser_poc/RESULT.md`
- [x] **M2 桌面元素库 PoC**：pywinauto 读真实业务软件（WPF/Win32）控件并操作
  （**2026-11-30 完成，DESK-01~04**）
  - [x] **UIA 读取（2026-11-30，DESK-01）**：窗口枚举 + 控件树 dump + 句柄缓存；
        影刀设计器 200 控件 / 1109ms；`tests/test_desktop.py` 9 项；
        副产物：确认影刀为 WPF（无 WebView），`ElementFromPoint` 会被覆盖层欺骗
  - [x] **控件操作（2026-11-30，DESK-02）**：5 个 UIA 引擎 + `locate/count/read/click/input`
        + `actions` 门面按 kind 路由；`test_desktop_locate.py` 14 项 +
        `test_facade_desktop.py` 14 项；最小化窗口显式报错 / `restore=True` 还原
  - [x] **抓取入库（2026-11-30，DESK-03）**：倒计时点选 + Win32 定窗 + rect 最小面积取控件 +
        候选策略（含匹配数）+ `capture` 记进程名/窗口标题；`test_desktop_grab.py` 17 项
  - [x] **验证高亮（2026-11-30，DESK-04）**：`locate_first` + 2 秒叠层红框 + 状态栏；
        `test_highlight.py` 7 项（纯几何 5 + `gui` 2），`test_desktop_locate.py` 补 2 项
- [ ] **M3 SAP PoC**：确认 scripting 开关 + win32com 拿到 session
- [ ] **M4 内核实现**：统一 Locator 抽象 + 三 driver + Action 语义层
  - [x] **浏览器部分（2026-11-29 完成）**：`core`（models / errors / result）+
        `ElementLibrary`（YAML 扫描 + 三级索引 + mtime 热重载 + rename 保注释 + audit）+
        `BrowserDriver`（策略链 role→text→label→css→xpath + click / input / read /
        query + `mutation_safe` 反向遍历）+ `RPA` 门面；**18 项测试全绿**（含 6 项真实
        Chrome 集成测试），ruff 0 告警
  - [x] **参数化定位（2026-11-29）**：`params` 声明 + `{{name}}` 占位符在 resolve 前渲染；
        `MissingParam` 报缺失参数（多参数一次报全）；`match: exact/contains/regex/glob`；
        **XPath 引号安全**（值含引号自动改引号类型 / `concat()`）；示例库 `订单列表`
        （tgt_000007 参数化按钮 / tgt_000009 双参数 / tgt_000010 通配符）；
        `tests/test_render.py` + `tests/test_params_integration.py`（11 项真实页面验证）
  - [x] **浏览器链路收尾（2026-11-30，P0 / v0.2.0）**：CLI 六命令（`lib` 子命令组）+
        库导入导出（manifest + SHA256 + id 重映射 + 事务回滚）+ 抓取截图 + `url_pattern`
        守卫（`ContextMismatch`）+ 断线重连一次 + `wait`/`assert_that`/`scroll` +
        `query().filter()`/`texts(scroll_collect)` + 多标签 `switch_tab` + `frame_path`；
        新增 36 项测试（CLI 9 / 导入导出 13 / 浏览器扩展 14）
  - [ ] desktop driver（pywinauto）
  - [ ] image driver（OpenCV）
  - [ ] 编译缓存 `.cache/library.bin`（性能优化项，见 DESIGN.md §9.3）
- [ ] **M5 GUI 元素选择器（ElementPicker）**
  - [x] **v1 界面 + 结构化编辑器（2026-11-29）**：Tkinter 三栏界面（库树 / 详情 / YAML）；
        浏览库、查看详情、删除、新建分组；**属性结构化编辑**（名称 / expect / tags /
        aliases 表单）+ **策略链可视化编辑**（添加 / 编辑 / 上移 / 下移 / 移除，双击行编辑）；
        **「验证（编辑稿）」**——改完属性/策略不用先保存即可实时试匹配（页面高亮 + 匹配数 +
        命中策略 + 耗时）；「应用并保存」走 `update_target`（round-trip，头部注释保留）；
        `ScreenHighlighter` 叠层高亮；入口 `elementrpa-picker`；**25 项测试全绿**
  - [x] **浏览器抓取模式（2026-11-29）**：注入 pick 脚本（hover 描边 → 点击选中 →
        Esc/60s 超时）→ 自动生成 7 类候选策略（role 精确/子串、label、placeholder、
        test_id、text、css#id、css 结构、xpath）并逐条实时计算匹配数 → 候选对话框
        **自动勾选唯一命中的（匹配=1），多命中不勾** → 填名称/expect/分组 → 入库
        （`create_target` 自动分配 id、写 `tgt_NNNNNN.yaml`、capture 记录 Chrome 版本与
        采集时间）。pick 走后台线程独立 CDP 连接，界面不冻结。**30 项测试全绿**
        （含真实 pick 脚本模拟点击验证 + 候选生成真实页面验证）
  - [ ] 抓取模式：桌面 UIA ElementFromPoint
  - [ ] 抓取模式：图片框选屏幕区域
  - [x] **参数试值区（2026-11-29）**：详情面板按 `params` 声明生成输入框（占位符未声明时
        也显示并标「保存时自动登记」），填值后【验证（编辑稿）】按真实替换试匹配，
        状态栏报「匹配 N 个 · 命中策略 · 参数 N 个 · 耗时」；保存时自动补 ParamSpec
  - [x] **抓取参数化（2026-11-30，UX-01）**：抓取对话框「设为参数…」——在策略值里拖选片段
        → 改写成 `{{name}}` 并自动登记 `ParamSpec`（示例值同存）；匹配数置 `?` 提示需试值验证
  - [x] **体验补齐（2026-11-30，ROADMAP UX-02~05）**：搜索过滤（命中引用/名称/tag/
        策略值/祖先分组中文标题，`↑↓` 遍历、`Esc` 清空）+ 库操作菜单（导出分组/整库、
        导入 zip、体检）+「库体检」页签（双击跳元素）+ 库树显示分组中文 `title` +
        窗口/分栏/列宽记忆（`<project>/.cache/picker-ui.json`，损坏只回退默认值）。
        工具栏改三行，修复 125%/150% 缩放下按钮溢出。**113 项测试全绿**
- [ ] **M6 路径 B 扩展桥**（Native Messaging + content script 指令协议）

## 当前状态（2026-12-01 14:33 快照，本机实跑复核）

**版本与质量**

| 项 | 值 |
|----|----|
| 当前版本 | **v0.8.0**（2026-12-01 已发布，tag `v0.8.0`；同日还有 v0.7.0 便携包、v0.7.1 首次运行修复）；历史 tag：v0.1.0 / v0.2.0 / v0.2.1 / v0.4.0 / v0.5.0 / v0.6.0 / v0.7.0 / v0.7.1。P3 产品化 **4/5** |
| 远端 | `git@gitee.com:tanhao3202/element-select.git`（SSH，ed25519） |
| 测试 | **576 项** = 496 passed / 36 skipped（无 CDP、影刀未开）/ 44 deselected（含 5 项 picker GUI）；扩展 45 + native 48 + 通道一致性 8 + 打包路径与版本 29 + 选择器启动 8 |
| 静态检查 | `ruff` 0；本地闸门 `bash scripts/ci.sh` 全绿（basetemp 每次唯一目录） |
| 浏览器通道真机现状 | 扩展已加载：`mbccbedmfmfagdkjkchgndkokmkdcfdf`，0.4.0，路径 `%LOCALAPPDATA%\elementRPA\extension`；native host 注册已指向便携包 `D:\projects\myrpa01\elementrpa-native-host.exe`。用户日常 Chrome 主进程**没有** `--remote-debugging-port`，9222 未监听 → 执行通道可用、**抓取通道不可用**，抓元素必须 `elementrpa.exe chrome` 起独立 profile |

**能力面**

| 泳道 | 状态 |
|------|------|
| 三库定位 | 浏览器（CDP）✅ / 桌面（UIA）✅ / 图片（模板匹配）✅，链尾可跨库兜底 |
| 执行层（P2） | 全部完成：流程（`library/flows/*.yaml`）+ 数据驱动（CSV/xlsx）+ JSON/HTML 报告 + 重试曲线 + 图片 DPI 降级 |
| 安全（PROD-04） | DPAPI 凭据库 + `{{creds.name}}` + `cred set/list/rm` + UIPI 完整性检查（**未发版**，记在 CHANGELOG 未发布） |
| 扩展抓取/高亮（PROD-06） | **T1~T4/T6/T7 全部完成**（2026-12-01 23:40 真机 **10/10**）：页内 overlay 拾取 + 高亮 + 候选共享推导 + picker 自动回退扩展通道；日常 Chrome（无 9222）实测「抓取→候选」全链路通过。**剩余**：GrabDialog 里「保存到库」那一下（Tk 模态，建议人工抓一次） |
| 浏览器扩展桥（PROD-01） | **已完成**：`ExtensionBrowserDriver`（12 方法 + 能力拒收）+ 生产桥 `/info` `/command` + `RPA(browser=...)` 路由 + `transport` 进报告；PoC 17/17、真机 10/10、真机集成 9 项（Chromium） |
| 原生消息（PROD-02） | **S1 + S2 + S3 全部完成，真机通过**（2026-12-01 10:40）：帧 codec + 双半双工管道 + host + `native install/info/uninstall` + 扩展部署（`key`→ID 校验 + 漂移检测）+ `NativeMessagingClient` + `browser="native"` + `transport="native"`（`auto` = CDP→native→HTTP）+ **三通道一致性**（8 项确定性用例 + `scripts/parity_3way.py` 真机三条通道逐字段相同）+ **三条故障用例**（没注册 / ID 不符 / host 崩溃，另加"活着但沉默"对照） |
| 打包（PROD-03） | **已发布（v0.7.0）**：PyInstaller **onedir** 便携包，三个入口（`elementrpa` / `elementrpa-picker` / `elementrpa-native-host`），`_internal/extension` 随包，产物 336 MB（playwright driver 112 MB）；`paths.py` 分出 `bundle_root` / `data_root` 两个根（库在 exe 旁，升级不丢）；新增 `elementrpa chrome`（独立 profile 起调试 Chrome）与 `elementrpa setup`（建库 + 部署扩展 + 注册 host）。**不带浏览器**。升级演练暴露并修掉「残留 dist-info 让 `--version` 读旧版」的缺陷（改用定名 `_version.txt`，DESIGN §21.4） |
| 产品化（PROD-05） | **已完成（2026-12-14）**：仓库镜像到 GitHub，push 自动触发 lint + py3.12/3.13 × ubuntu/windows 四个测试矩阵；首次运行暴露的非 Windows 导入问题与 `_stop` 覆盖问题已修复；失败时 junit 转 check-run 注解 |
| 产品化（PROD-06） | **已完成（2026-12-02）**：扩展通道 pick/highlight + `core/candidates.py` 共享候选推导；真机 10/10（含完整抓取→候选→点击闭环）；技术债另登记（native 陈旧 host 抢管道、扩展漂移缺文件指纹） |

**已定案（2026-11-30，不再回头）**

1. `goto` 在扩展通道用 `open_tab`（新开标签页），v1 **不加** `navigate`；
2. `assert_that(visible)` 用 `getClientRects().length > 0` **近似并标注**，不拒收。

**真机状态（2026-12-01 09:45 复核）**

| 项 | 结果 |
|----|------|
| 扩展 | 0.4.0，从 `C:\Users\ThinkPad\AppData\Local\elementRPA\extension` 加载，ID `mbccbedmfmfagdkjkchgndkokmkdcfdf` |
| native 通道 | `elementrpa native info` → 「扩展目录：…（v0.4.0，与源一致）」+「扩展：在线，版本 0.4.0」 |
| native 驱动（S2） | 未起任何 HTTP 桥：`attached in 0.24s` → `goto` 开页 → `locate`（css 命中 6）→ `read` 读到正文 → `click` 返回 `transport=native`。host 是常驻的，不用等扩展退避重连 |
| 三通道一致性（S3） | `scripts/parity_3way.py`：同一 Chromium（调试端口 + 扩展）上 cdp / extension / native 逐字段相同（engine=css / idx=0 / matched=1 / 点击 0→1）；locate 耗时 0.12s / 0.65s / **0.02s** —— native 没有"桥 + 120ms 轮询"这一层 |
| 重启存活 | 已验证：重启 Chrome 后 `Secure Preferences` 仍有该 UNPACKED 记录、`disable_reasons` 为空（之前会整条消失，成因见 `DESIGN.md §20.11`） |
| 剩余真机项 | 浏览器 3 步流程（需 CDP 9222）、125%/150% 缩放下的人工核对 |

### 环境与文档（早期记录，仍有效）

- **开发环境已就绪**：
  - 虚拟环境：`D:\projects\element-select\.venv`（CPython 3.13.13，uv 创建；
    项目根 `.python-version` 声明 `3.13`，uv 解析到 uv 管理的 3.13.13，
    不依赖 WorkBuddy 内置运行时；系统级 `UV_PYTHON` 已移除，避免静默降级）
  - 依赖已安装（`uv sync`）：playwright 1.65.2 / pydantic 2.14.4 / ruamel.yaml 0.19.1 /
    typer 0.29.3 / pytest 9.2.0（dev）；锁文件 `uv.lock` 已生成
  - 注意：playwright 仅装 Python 包（用系统 Chrome 走 CDP，无需 `playwright install`
    下载浏览器）
- 文档体系（四份，职责不重叠）：
  - `docs/ARCHITECTURE.md` — 总体架构、底层选型、A/B 路径、风险清单
  - `docs/DESIGN.md` — 三库 YAML schema、Action 接口、参数化、缓存层、GUI 设计
  - `docs/ROADMAP.md` — **待办唯一权威**：任务 ID、依赖图、验收标准、版本门禁
  - `docs/PROGRESS.md` — 本文档（决策记录 + 已完成状态）
  - `docs/CHANGELOG.md` — 迭代变更说明
- **M1 已完成**：浏览器路径 A PoC 6/6 通过（Chrome 158 实测，独立 profile 启动，
  CDP attach + role/label 定位 + 集合 count/nth 全部可用），验收记录
  `poc/browser_poc/RESULT.md`。
- **内核浏览器部分已完成**：`src/elementrpa/`（core / library / drivers/browser /
  actions）以 hatchling 安装为 editable 包；示例库 `library/browser/poc/`（4 元素）；
  `examples/browser_quickstart.py` 端到端跑通（role 首策略命中 53.6ms，反向遍历 5 行归零）；
  `tests/` 18 项全绿。
- **ElementPicker v1 已完成**：`elementrpa-picker --project <root>` 启动 Tkinter 三栏界面
  （1180×760）；库树三色分组展开、元素详情与策略链表格、YAML 源码编辑保存（校验+保注释）、
  重命名/删除/新建分组、验证元素（页面绿色描边 + 状态栏匹配数与命中策略）。
  实测：`验证通过: 匹配 1 个 · 命中策略 #0 (role) · 50ms`。
- **浏览器抓取模式已完成**：pick 脚本（hover 描边 / 点击拦截 / Esc 取消）+ 7 类候选策略
  实时匹配数 + 自动勾选唯一命中 + 入库（自动 id / capture / url_pattern）。
- **参数化元素已完成**：`params` + `{{name}}` 占位符 + `MissingParam` + `match` 四种模式，
  支持多参数与 XPath 引号安全；GUI 参数试值区（每个参数一行）可即时验证。
  实测：`匹配 1 个 · 命中策略 #0 (xpath) · 参数 1 个 · 52ms`；
  `examples/params_quickstart.py` 按订单号循环处理 3 行全部成功。
- **存储与访问形态（2026-11-29）**：
  - 目录全 ASCII：`library/browser/poc/{login,tasks,orders}/tgt_*.yaml`（中文标题写
    `_group.yaml` 的 `title`），加载期校验，违规目录直接报错并给出改法
  - 对象访问：`lib.browser.poc.login.用户名输入框`（Target）/
    `rpa.elements.browser.poc.login.用户名输入框.click()`（ElementProxy，含
    `input/read/query/bind`）；名称含 `-` 用 `group["名称"]`
- **测试总计 425 项**（350 passed / 36 skipped 无 CDP / 39 deselected = gui + desktop + screen 标记），ruff 0 告警；`scripts/ci.sh` 与 CI 同一套命令。
- **DESK-01 已完成（2026-11-30）**：`drivers/desktop.py`（窗口枚举 / 控件树 dump /
  句柄缓存）+ CLI `elementrpa desk windows|dump`；影刀设计器实测 200 控件 / 1109ms。
- **UX-01 已完成（2026-11-30，P4 收尾）**：抓取对话框「设为参数…」把策略值里的选中片段
  改写成 `{{name}}` 并自动登记 `ParamSpec`；替换逻辑在 `core/render.slice_to_placeholder()`。
- **DESK-02 已完成（2026-11-30）**：`Engine` 新增 5 个 `uia_*` 引擎 +
  `DesktopDriver.for_target / locate / count / read / click / input` + `DesktopHandle`；
  `actions/api.py` 按 `target.kind` 路由并新增 `RPA.count`；最小化窗口在 attach 阶段显式
  报错或按 `restore=True` 还原。测试：`test_desktop_locate.py` 14 项 +
  `test_facade_desktop.py` 14 项。
- **DESK-04 已完成（2026-11-30）**：桌面元素可在选择器里「验证（编辑稿）」——`locate_first`
  取控件 → 屏幕叠层画 2 秒红框 → 状态栏报匹配数/策略/耗时；叠层鼠标穿透、焦点归还；
  DPI 物理→逻辑换算（100% 实测，125%/150% 为计算验证）。
- **DESK-03 已完成（2026-11-30）**：「抓取: 桌面」→ 3 秒倒计时 → 点选 → `window_at` /
  `control_at` / `build_candidates` → 确认对话框 → 写入 `library/desktop/`（`app` 记窗口标题 +
  进程名，`capture` 记 pid 与控件矩形）。真机：影刀 252 控件 / 1128ms，候选匹配数
  1（path）/ 5（id）/ 5（id+type）/ 41（type）。
  **样本**：`desktop/shadowbot/指令搜索框`（`tgt_000012`）已入库并真机闭环（count / read /
  input / click）。**遗留**：桌面侧暂无 `wait / assert_that / query / screenshot`；桌面元素无截图。
  倒计时点选已由用户真人点通；「注入点击不可观测」的旧结论**作废**——IMG-02 实测
  点图片元素后 UIA 读回 `has_keyboard_focus()==True`，`GetAsyncKeyState` 只是不可靠的观测手段。
- **IMG-01 已完成（2026-11-30）**：`drivers/image.py`（`mss` 抓屏 + OpenCV 模板匹配 +
  NMS + `ImageHandle`）+ `template` 引擎（库内匹配，`value: {templates/grayscale/region/multi}`）；
  `Engine.image` 收窄为跨库引用。门面 `RPA.count` 支持图片目标；CLI `elementrpa img match`
  （返回 rect/score/模板，未命中退出码 1）；`lib audit` 校验模板文件。真机：影刀搜索框
  `rect=(172,165,266,189)` 与 UIA 一致、`score=1.000`；**最小化影刀后同一命令「未命中」**。
  依赖 `opencv-python-headless` + `mss`；抓屏前判 `GetForegroundWindow()==0`（锁屏会抓到全黑帧，
  黑模板与黑屏是满分假命中）。
- **PROD-01 PoC 通过（2026-11-30，任务未完成）**：`poc/browser_ext/` —— MV3 扩展 +
  `find/click/read_text` 三原语 + 零依赖 HTTP 桥；13/13 检查通过（role/text/css 命中同一矩形，
  click 让计数 0→1→2）。**发现**：品牌版 Chrome 已禁止 `--load-extension`（M137+），
  `match` 挂在 `Strategy` 上而非 `value`，`text` 引擎必须取最深命中。
  **未做**：input/scroll/wait_for/iframe、Native Messaging、双通道探测（PROD-02）。
- **PROD-04 已完成（2026-11-30，未发版）**：DPAPI 凭据库（`%LOCALAPPDATA%\elementRPA\credentials.dat`）
  + `{{creds.name}}` 渲染 + `cred set/list/rm` + `rpa.cred()` + 报告脱敏（`<cred:name>`）
  + UIPI 完整性级别检查（`PrivilegeRequired`）。真机：影刀控制台搜索框读回 `'凭据真机-2026'`。
  **未覆盖**：提权窗口真机（单测覆盖）；凭据轮换不做。
- **P2 全部完成（v0.5.0，2026-11-30 发布）**：`--data` 表格驱动（CSV/xlsx，缺列先报）、
  JSON + 自包含 HTML 报告（命中策略分布 / 失败截图）、重试曲线三档、图片 DPI 漂移重采样兜底。
  真机：`run 数据-桌面计数 --data rows.csv` → 2/2 行 ok；失败行带截图且退出码 1。
- **RUN-01 / RUN-05 已完成（2026-11-30）**：`library/flows/*.yaml` 流程（10 种动作、两层渲染、
  加载期校验）+ `FlowRunner`（步骤日志 / 重试 / 失败截图 / abort）+ `elementrpa run`（JSON 报告、
  退出码 0/1/2）；桌面与图片补齐 `screenshot` / `wait` / `assert_that`。
  真机：`run 示例-桌面搜索框` 3 步 ok（2743ms）。**未覆盖**：浏览器 3 步流程（无 CDP）、HTML 报告。
- **IMG-03 已完成（2026-11-30，图片库闭环）**：「抓取: 图片」→ 全屏半透明叠层拖拽框选 →
  截图 → `tpl/<名称>_<缩放>.png` → 入库（`capture` 记 `dpi_scale` / `resolution` / `theme`）；
  同名再抓默认追加变体；图片元素的「验证（编辑稿）」也换成真实匹配 + 2 秒红框 + `score`。
  两套坐标（叠层逻辑 / 抓屏物理）只在 `to_physical_box` / `to_logical_box` 两处换算。
  **未覆盖**：150% 缩放的第二次框选（本机 100%）；叠层只覆盖主屏。
- **IMG-02 已完成（2026-11-30）**：图片元素可 `click`（点 rect 中心，
  `physical_to_input` 做物理→逻辑换算）；浏览器/桌面元素**链尾** `engine: image, ref: tgt_xxx`
  在语义定位全部超时后降级为像素定位（`Strategy.timeout` 独立预算，默认 2000ms），
  `ActionResult` 报 `engine=image` + 兜底位置 + warning。`Target` 加载时校验 `image` 必须在链尾。
  真机：主策略必失败的桌面元素 `rpa.click()` → `strategy_index=1`、`matched=1`。
  **未覆盖**：125%/150% 缩放的**真机**点击（本机 100%）、混合 DPI 多屏。
- **v0.2.1 已发布（2026-11-30）**：选择器体验补齐（UX-02~05）+ 版本号 / CI 收尾。要点：
  搜索过滤、库操作菜单 + 体检页签、分组中文标题、界面状态记忆；新增 `picker/state.py`、
  `.github/workflows/ci.yml`、`scripts/ci.sh`、`.python-version`；`__version__` 改为从包元数据
  读取；`pyproject` 版本 0.2.0 → 0.2.1；CI 暂只本地可跑（Gitee 个人仓库无托管 CI）。
- **v0.2.0 已完成（2026-11-30）**：P0 全部 11 项（见 ROADMAP §4 验收证据）。
  - CLI：`elementrpa lib list/tree/audit/export/import/rename-group`（缺库退出码 2，
    audit 有问题退出码 1）
  - 库资产化：导出 zip（manifest 逐文件 SHA256）→ 导入（id 冲突整包重映射 +
    `strategies[].ref` / 截图文件名同步；merge/skip/overwrite；校验失败零写入）
  - 浏览器健壮性：URL 守卫、断线自愈一次、`wait`/`assert_that`/`scroll`、
    集合 `filter`/`scroll_collect`、多标签与嵌套 iframe
  - 抓取入库自动存 `shots/<id>.png`；修复默认分组中文导致保存失败
    （`browser/抓取` → `browser/grab`）
- **变更说明**：`docs/CHANGELOG.md`（v0.2.0 章节：CLI / 导入导出 / 守卫 / 自愈 /
  wait 等，含兼容性说明与文件级清单；v0.1.x 基线段保留在后半部分）。
- **版本管理**：git 仓库（默认分支 **`master`**，与 Gitee 远端一致）；tag `v0.1.0`
  （基线 `03325c5`）、`v0.2.0`（P0 完成）、**`v0.4.0`（三库补齐：桌面 + 图片，
  2026-11-30 发布）**，并补打遗漏的 `v0.2.1`（发布提交 `b1261ac`）。发布动作按 ROADMAP §10：
  全量测试 → ruff → PROGRESS/CHANGELOG → tag → push（含 tag）；已推送至
  `https://gitee.com/tanhao3202/element-select.git`（含 Gitee 初始 README 的合并，
  全程未强制推送）。**远端已切到 SSH**：`git@gitee.com:tanhao3202/element-select.git`
  （ed25519，指纹 `SHA256:XMxi0xU8xqDV9QwU3X8lNnPmc3Dwif+RFeqFa5bn68w`，`~/.ssh/config`
  固定 IdentityFile + IdentitiesOnly）。`.venv/`、缓存、Chrome 调试 profile、临时截图不入库。

## 下一步

待办与依赖以 **`docs/ROADMAP.md`** 为准，此处只列当前起手顺序：

> **2026-11-30 决定：SAP 线暂缓**（`SAP-00~02` 不排期）；P2 已全部完成；P3 进行中。

1. ~~**PROD-06**~~ ✅（2026-12-02）：扩展抓取 + 页内高亮，真机 10/10（含完整抓取→候选→点击闭环）；
   两条技术债已登记（native 陈旧 host 抢管道、扩展漂移缺文件指纹），见 ROADMAP §9。
2. ~~**PROD-05**~~ ✅（2026-12-14）：GitHub Actions 四个矩阵 + lint 全绿（run #49204138436）。
3. 编译缓存（`.cache/library.bin`）为性能项，不阻塞版本，见 DESIGN.md §9.3。

**倒计时点选仍需人工验证一次**：DESK-03 的取点内核（`GetAsyncKeyState` + `interpret_click`）
已由 `gui` 测试与单测覆盖，但「真人点一下能被捕获」这一环尚未验证；首个桌面元素是用控件中心
坐标程序化写入的（见 `capture.note`）。建议在影刀上点一次「抓取: 桌面」走完整链路。

**未覆盖的真机项**：浏览器 3 步流程（需 CDP 9222 会话）、125%/150% 缩放下的桌面高亮与图片点击。

**扩展通道待人工确认（2026-12-01）**：`elementrpa setup` 已把扩展部署到
`%LOCALAPPDATA%\elementRPA\extension` 并注册 `com.elementrpa.bridge`；但 Chrome 里现存的旧加载记录
指向 `poc/browser_ext`（该目录已无 `manifest.json`）。需在 chrome://extensions 删除旧条目、
重新加载安装目录，然后 `elementrpa native info` 应报「扩展：在线」。
