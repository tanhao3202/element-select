# elementSelect

> A generic, element-oriented desktop automation framework (RPA-style): browsers, desktop
> applications and image regions are all modelled as **locatable targets** with one shared API.

**Status: v0.9.0** — three libraries (browser / desktop / image), a **flow runner**
and a **portable onedir package**. Browsers are driven over CDP, an extension bridge
or native messaging; the extension channel also handles element picking and
in-page highlighting when no debugging port is available. CI runs on GitHub
Actions (py3.12/3.13 × ubuntu/windows). The SAP track is deferred.

## Features

- **Three libraries** — `browser` / `desktop` / `image`, sharing one `Target` model
- **Strategy chain** — `role → text → label → placeholder → css → xpath → test_id`,
  first match wins, fall back on failure
- **YAML library** — one file per element, free-form ASCII group directories, rename,
  mtime hot reload, `audit()`
- **Portable library** — CLI export/import (zip + SHA256 manifest + id remapping)
- **Parameterised locators** — `{{order_no}}` placeholders rendered before resolve,
  multiple parameters, defaults, XPath quote-safe substitution
- **Match modes** — `exact / contains / regex / glob` for text-like engines
- **Collections** — `expect: many` + lazy `query()`, `filter()`, `texts(scroll_collect=True)`,
  `mutation_safe` iteration
- **Resilience** — `url_pattern` page guard (`ContextMismatch`), reconnect-once on CDP loss,
  `wait` / `assert_that` / `scroll`, `switch_tab()`, nested iframe `frame_path`
- **Object-style access** — `rpa.elements.browser.poc.login.登录按钮.click()`
- **GUI picker** — browse (Chinese group titles), edit, verify with 2-second highlight,
  grab candidates in page, search filter, audit panel, remembered layout
- **Desktop UIA driver** (v0.3.0) — `elementrpa desk windows / dump` lists windows and dumps
  control trees; library desktop elements support `rpa.click / input / read / count`, routed by
  `target.kind`. **Desktop grabbing**: 3-second countdown, then Win32 `WindowFromPoint` plus
  "smallest rectangle containing the point" to pick the control, candidates with match counts,
  saved with `app.window_title` / `process_name` and a `capture` note. **Desktop verify**:
  "验证（编辑稿）" flashes a 2-second box on screen and reports the match count (the overlay is
  click-through and returns focus)
- **Image matching** (v0.4.0) — `mss` screen capture + OpenCV template matching + NMS.
  The `template` engine picks template variants by display scale and supports
  `grayscale` / relative `region` / `multi`; `elementrpa img match <ref>` returns
  `rect` / `score` / the winning template (exit code 1 when nothing matches).
  `rpa.count` / `rpa.click` work on image targets (clicks the rectangle centre,
  physical→logical coordinate conversion). **Cross-library fallback**: append
  `engine: image, ref: tgt_xxx` to a browser/desktop chain and it degrades to
  pixels once every semantic engine timed out (`Strategy.timeout`, default 2000ms).
  **Grabbing**: "抓取: 图片" → drag a rectangle → stored as `tpl/<name>_<scale>.png`
  with DPI scale / resolution / theme in `capture` (same-name grabs append variants)

## Quick start

Requires Python ≥ 3.11, [uv](https://docs.astral.sh/uv/) and Chrome.

```bash
uv sync                                        # create .venv + install deps
poc/browser_poc/start_chrome_debug.bat         # Chrome with CDP on 127.0.0.1:9222
uv run pytest -q                               # 473 tests (CDP / desktop / gui ones skip)
bash scripts/ci.sh                             # same gate as CI: frozen sync + ruff + pytest
uv run python examples/params_quickstart.py    # parameterised locator demo
uv run elementrpa-picker --project .           # open the element picker
uv run elementrpa lib audit                    # library health check
uv run elementrpa lib export browser/poc/orders -o orders.zip
uv run elementrpa desk windows                 # list visible windows (Windows only)
uv run elementrpa desk dump -w 影刀 -d 2       # dump control tree (read-only)
uv run elementrpa img match image/poc/指令搜索框 --json   # template match on screen
```

## Example

```yaml
# library/browser/poc/orders/tgt_000007.yaml
id: tgt_000007
name: 订单行-编辑按钮
kind: browser
params:
  - name: order_no
strategies:
  - engine: xpath
    value: "//tr[td[1][normalize-space()='{{order_no}}']]//button[normalize-space()='编辑']"
```

```python
from elementrpa import RPA

with RPA(".") as rpa:
    rpa.click("browser/poc/orders/订单行-编辑按钮", params={"order_no": "SO-20261129-002"})
    rpa.elements.browser.poc.login.登录按钮.click()
```

## Documentation

Chinese documentation lives in [`docs/`](docs/):

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — architecture and technology choices
- [`docs/DESIGN.md`](docs/DESIGN.md) — schemas, action contracts, library design
- [`docs/PROGRESS.md`](docs/PROGRESS.md) — decisions and milestone status
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — task backlog with dependencies and acceptance criteria
- [`docs/CHANGELOG.md`](docs/CHANGELOG.md) — versioned change log

## Roadmap

- [x] v0.1.0 Browser: library + strategy-chain driver + parameterisation + collections + object API
- [x] v0.1.0 GUI picker: browse / edit / verified highlight / browser grabbing
- [x] v0.2.0 CLI + portable library export/import + grab screenshots + URL guard + reconnect + wait/assert
- [x] v0.2.1 Picker UX (search / audit panel / group titles / layout memory) + dynamic `__version__` + CI
- [x] v0.3.0 Desktop driver (pywinauto / UIA): read / actions / countdown grab / verified highlight (shipped with v0.4.0)
- [x] v0.4.0 Image driver (mss + OpenCV): locate / click + cross-library fallback / rectangle grabbing (SAP driver deferred)
- [x] v0.5.0 Flow runner, data-driven runs, JSON/HTML reporting, retry curves
- [ ] v1.0.0 Chrome-extension bridge (path B), packaging, CI

## Known limitations

- Desktop driver supports `click / input / read / count`; `wait / assert_that / query / screenshot` remain browser-only and raise `UnsupportedAction` for desktop targets. Desktop highlight (DESK-04) is implemented but only verified at 100% scaling; 125%/150% and multi-monitor are untested
- Desktop grabbing only sees controls **visible on screen**; occluded controls cannot be hit by a screen point
- Desktop elements carry no screenshot yet (needs mss cropping, bundled with IMG-01)
- Image driver is not implemented yet
- `css` / `xpath` do not support `match`; browsers implement XPath 1.0 only (no `matches()`)
- `texts(scroll_collect=True)` de-duplicates by text, so identical rows collapse
- Rewriting the strategy chain may drop YAML comments attached to that block (ruamel limitation)
- Import `overwrite` only covers same-group/same-id; use `merge` for copies
- Automating elevated windows requires an equally elevated runner (Windows UIPI)
