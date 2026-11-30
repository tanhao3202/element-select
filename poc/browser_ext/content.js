/*
 * content.js — DOM primitives for the extension bridge (DESIGN.md §18.3).
 *
 * The whole point of the PoC lives in `findAll()`: our library stores strategies
 * (role / text / css / xpath / label / placeholder / test_id), and every one of
 * them has to resolve to *the same* element. Matching semantics (exact /
 * contains / regex / glob) are copied from the Python library so a selector that
 * works through CDP also works here.
 */
(function () {
  "use strict";

  const IMPLICIT_ROLES = {
    button: (el) => el.tagName === "BUTTON",
    link: (el) => el.tagName === "A" && el.hasAttribute("href"),
    textbox: (el) =>
      (el.tagName === "INPUT" &&
        ["", "text", "search", "email", "tel", "url"].includes(
          (el.getAttribute("type") || "").toLowerCase()
        )) ||
      el.tagName === "TEXTAREA",
    checkbox: (el) =>
      el.tagName === "INPUT" && (el.getAttribute("type") || "").toLowerCase() === "checkbox",
    radio: (el) =>
      el.tagName === "INPUT" && (el.getAttribute("type") || "").toLowerCase() === "radio",
    combobox: (el) => el.tagName === "SELECT",
    heading: (el) => /^H[1-6]$/.test(el.tagName),
    list: (el) => el.tagName === "UL" || el.tagName === "OL",
    listitem: (el) => el.tagName === "LI",
    img: (el) => el.tagName === "IMG",
    table: (el) => el.tagName === "TABLE",
    row: (el) => el.tagName === "TR",
    cell: (el) => el.tagName === "TD" || el.tagName === "TH",
  };

  function norm(value) {
    return (value == null ? "" : String(value)).replace(/\s+/g, " ").trim();
  }

  function globToRegExp(pattern) {
    const escaped = pattern
      .replace(/[.+^${}()|[\]\\]/g, "\\$&")
      .replace(/\*/g, ".*")
      .replace(/\?/g, ".");
    return new RegExp("^" + escaped + "$");
  }

  function textMatches(value, expected, mode) {
    const text = norm(value);
    const wanted = norm(expected);
    switch (mode || "exact") {
      case "contains":
        return text.includes(wanted);
      case "regex":
        return new RegExp(wanted).test(text);
      case "glob":
        return globToRegExp(wanted).test(text);
      default:
        return text === wanted;
    }
  }

  function labelFor(el) {
    if (el.id) {
      const explicit = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (explicit) return norm(explicit.innerText);
    }
    const wrapping = el.closest("label");
    return wrapping ? norm(wrapping.innerText) : "";
  }

  function accessibleName(el) {
    const aria = el.getAttribute("aria-label");
    if (norm(aria)) return norm(aria);
    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      const joined = labelledBy
        .split(/\s+/)
        .map((id) => {
          const node = document.getElementById(id);
          return node ? node.innerText : "";
        })
        .join(" ");
      if (norm(joined)) return norm(joined);
    }
    const fromLabel = labelFor(el);
    if (fromLabel) return fromLabel;
    const own = el.innerText || el.value || el.getAttribute("title") || "";
    if (norm(own)) return norm(own);
    return norm(el.getAttribute("alt") || "");
  }

  function roleOf(el) {
    const explicit = el.getAttribute("role");
    if (explicit) return norm(explicit).split(" ")[0];
    for (const [role, test] of Object.entries(IMPLICIT_ROLES)) {
      if (test(el)) return role;
    }
    return "";
  }

  // 库里的 match 挂在 Strategy 上（DESIGN §5.2），不是塞在 value 里；
  // value 内联 match 允许覆盖，方便单条策略试验。
  function mode(value, strategyMatch) {
    if (value && typeof value === "object" && value.match) return value.match;
    return strategyMatch || "exact";
  }

  function payload(value) {
    if (value && typeof value === "object") return value;
    return { value: value };
  }

  function allElements() {
    return Array.from(document.querySelectorAll("*"));
  }

  function byEngine(engine, rawValue, strategyMatch) {
    const spec = payload(rawValue);
    const matchMode = mode(rawValue, strategyMatch);
    switch (engine) {
      case "css": {
        return Array.from(document.querySelectorAll(String(spec.value || spec.selector || "")));
      }
      case "xpath": {
        const expression = String(spec.value || spec.expression || "");
        const result = document.evaluate(
          expression,
          document,
          null,
          XPathResult.ORDERED_NODE_SNAPSHOT_TYPE,
          null
        );
        const nodes = [];
        for (let i = 0; i < result.snapshotLength; i += 1) nodes.push(result.snapshotItem(i));
        return nodes.filter((node) => node && node.nodeType === 1);
      }
      case "role": {
        const wantedRole = norm(spec.role || spec.value || "");
        const wantedName = spec.name == null ? null : spec.name;
        return allElements().filter((el) => {
          // role 留空 = 不按 role 过滤，只按可及名称找（命令行调试用）
          if (wantedRole && roleOf(el) !== wantedRole) return false;
          if (wantedName == null) return true;
          return textMatches(accessibleName(el), wantedName, spec.name_match || matchMode);
        });
      }
      case "label": {
        const wanted = String(spec.value || spec.label || "");
        return allElements().filter((el) =>
          ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)
            ? textMatches(labelFor(el), wanted, matchMode)
            : false
        );
      }
      case "placeholder": {
        const wanted = String(spec.value || spec.placeholder || "");
        return allElements().filter((el) => {
          const attr = el.getAttribute("placeholder");
          if (!attr) return false;
          return textMatches(attr, wanted, matchMode);
        });
      }
      case "test_id": {
        const wanted = String(spec.value || spec.test_id || "");
        return Array.from(
          document.querySelectorAll('[data-testid="' + CSS.escape(wanted) + '"]')
        );
      }
      case "text": {
        const wanted = String(spec.value || spec.text || "");
        const candidates = allElements().filter((el) =>
          textMatches(el.innerText, wanted, matchMode)
        );
        // Keep the deepest matches only: <body> also "contains" the text, but the
        // element the user means is the innermost one (Playwright semantics).
        return candidates.filter(
          (el) => !candidates.some((other) => other !== el && el.contains(other))
        );
      }
      default:
        throw new Error("unsupported engine: " + engine);
    }
  }

  function describe(el) {
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    return {
      rect: {
        left: Math.round(rect.left),
        top: Math.round(rect.top),
        width: Math.round(rect.width),
        height: Math.round(rect.height),
      },
      tag: el.tagName.toLowerCase(),
      id: el.id || "",
      role: roleOf(el),
      name: accessibleName(el).slice(0, 120),
      text: norm(el.tagName === "INPUT" ? el.value : el.innerText).slice(0, 200),
    };
  }

  function find(strategy) {
    if (!strategy || !strategy.engine) throw new Error("strategy.engine is required");
    const hits = byEngine(strategy.engine, strategy.value, strategy.match).filter(
      (el) => el && el.getClientRects().length > 0
    );
    return {
      ok: true,
      count: hits.length,
      engine: strategy.engine,
      ...describe(hits[0]),
    };
  }

  function countMatches(strategy) {
    return byEngine(strategy.engine, strategy.value, strategy.match).filter(
      (el) => el && el.getClientRects().length > 0
    );
  }

  // 歧义判定属于驱动（它知道 expect: one / many），DOM 层只负责"取第 index 个"。
  // 不传 index 时保留 PoC 的老行为：多命中直接报歧义、不猜。
  function pickElement(strategy, index) {
    const hits = countMatches(strategy);
    if (hits.length === 0) return { hits, element: null, error: "0 命中" };
    if (index == null && hits.length > 1) {
      return { hits, element: null, error: "歧义 " + hits.length + " 个（不猜）" };
    }
    const position = Number(index || 0);
    if (position < 0 || position >= hits.length) {
      return { hits, element: null, error: "index 越界：" + position + " / " + hits.length };
    }
    return { hits, element: hits[position], error: null };
  }

  function click(strategy, options) {
    const { hits, element, error } = pickElement(strategy, options.index);
    if (error) return { ok: false, count: hits.length, error };
    element.scrollIntoView({ block: "center", inline: "center" });
    element.click();
    return { ...describe(element), ok: true, count: hits.length };
  }

  function readText(strategy, index) {
    const { hits, element, error } = pickElement(strategy, index);
    if (error) return { ok: false, count: hits.length, error };
    const value = element.tagName === "INPUT" || element.tagName === "TEXTAREA"
      ? element.value
      : element.innerText;
    return { ok: true, count: hits.length, text: norm(value), ...describe(element) };
  }

  function input(strategy, text, clear, index) {
    const { hits, element, error } = pickElement(strategy, index);
    if (error) return { ok: false, count: hits.length, error };
    const el = element;
    const editable =
      ["INPUT", "TEXTAREA"].includes(el.tagName) || el.isContentEditable;
    if (!editable) return { ok: false, count: hits.length, error: "元素不可输入：" + el.tagName };

    el.focus();
    const value = clear === false ? String(el.value || "") + text : String(text);
    if (el.isContentEditable) {
      el.textContent = value;
    } else {
      // 直接走原型上的 setter：React 的受控输入靠它感知变化
      const proto =
        el.tagName === "TEXTAREA"
          ? HTMLTextAreaElement.prototype
          : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
      setter.call(el, value);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return { ok: true, count: hits.length, text: value, ...describe(el) };
  }

  function scroll(args) {
    if (args.strategy) {
      const { hits, element, error } = pickElement(args.strategy, args.index);
      if (error) return { ok: false, count: hits.length, error };
      element.scrollIntoView({ block: "center", inline: "nearest" });
      return { ok: true, count: hits.length, text: String(Math.round(window.scrollY)) };
    }
    window.scrollBy(Number(args.dx || 0), Number(args.dy || args.amount || 500));
    return { ok: true, count: 1, text: String(Math.round(window.scrollY)) };
  }

  async function waitFor(args) {
    const state = args.state || "appear";
    const timeout = Number(args.timeout_ms || 5000);
    const deadline = Date.now() + timeout;
    let seen = 0;
    while (Date.now() < deadline) {
      seen = countMatches(args.strategy).length;
      if (state === "appear" && seen > 0) return { ok: true, count: seen };
      if (state === "disappear" && seen === 0) return { ok: true, count: 0 };
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    return {
      ok: false,
      count: seen,
      error: "等待 " + state + " 超时（" + timeout + "ms，当前 " + seen + " 个）",
    };
  }

  function handle(message) {
    const args = message.args || {};
    switch (message.cmd) {
      case "ping":
        return { ok: true, text: document.title, count: 1 };
      case "find":
        return find(args.strategy);
      case "click":
        return click(args.strategy, args);
      case "read_text":
        return readText(args.strategy, args.index);
      case "input":
        return input(
          args.strategy,
          args.text == null ? "" : args.text,
          args.clear !== false,
          args.index
        );
      case "scroll":
        return scroll(args);
      case "wait_for":
        return waitFor(args);
      case "eval":
        return { ok: true, text: String(window.eval(args.script)), count: 1 };
      default:
        return { ok: false, error: "unsupported cmd: " + message.cmd };
    }
  }

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    // handle() 可能返回 Promise（wait_for 要轮询），统一按异步回包
    Promise.resolve()
      .then(() => handle(message))
      .then((result) => sendResponse(result))
      .catch((error) =>
        sendResponse({ ok: false, error: String(error && error.message ? error.message : error) })
      );
    return true;
  });
})();
