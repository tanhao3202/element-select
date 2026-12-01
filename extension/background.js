/*
 * background.js — transport for the PoC bridge (DESIGN.md §18.1).
 *
 * Polls a local HTTP endpoint for one command, relays it to the content script
 * of the localhost tab, posts the result back. Deliberately dumb: the transport
 * is the part that gets swapped for Native Messaging in PROD-02, so nothing
 * about the DOM work should live here.
 */
importScripts("config.js");

const CONFIG = self.ELEMENTRPA_BRIDGE || {};
const BASE = CONFIG.base || "http://127.0.0.1:8765";
const TOKEN = CONFIG.token || "";
const POLL_MS = CONFIG.poll_ms || 120;
const NATIVE_HOST = CONFIG.native_host || "";

let running = false;
let lastError = "";
// PROD-02：native 通道（有 native_host 才启用；与 HTTP 轮询并存，驱动挑一条用）
let nativePort = null;
let nativeRetryMs = 1500;
let lastNativeError = "";
// 驱动通过 use_tab 固定目标标签页；为空时退回"当前活动页"。
let pinnedTabId = null;

function withToken(path) {
  return BASE + path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(TOKEN);
}

function usable(tab) {
  // 只对真实页面发 DOM 原语：chrome:// / about: 里没有 content script
  return /^(https?|file):/i.test(tab.url || "");
}

async function targetTab() {
  if (pinnedTabId != null) {
    try {
      const tab = await chrome.tabs.get(pinnedTabId);
      if (tab && usable(tab)) return tab;
    } catch (error) {
      pinnedTabId = null; // 标签页已被关闭
    }
  }
  const tabs = await chrome.tabs.query({});
  const pages = tabs.filter(usable);
  return pages.find((tab) => tab.active) || pages[0] || null;
}

async function listTabs() {
  const tabs = await chrome.tabs.query({});
  return {
    ok: true,
    count: tabs.length,
    tabs: tabs.map((tab) => ({
      id: tab.id,
      url: tab.url || "",
      title: tab.title || "",
      active: Boolean(tab.active),
    })),
  };
}

async function useTab(tabId) {
  const tab = await chrome.tabs.get(Number(tabId));
  if (!tab) return { ok: false, error: "找不到标签页 " + tabId };
  pinnedTabId = tab.id;
  return {
    ok: true,
    count: 1,
    text: String(tab.id),
    tabs: [{ id: tab.id, url: tab.url || "", title: tab.title || "", active: Boolean(tab.active) }],
  };
}

async function openTab(url) {
  const tab = await chrome.tabs.create({ url, active: true });
  pinnedTabId = tab.id; // 新开的页就是后续动作的目标
  return { ok: true, count: 1, text: String(tab.id), tabs: [{ id: tab.id, url }] };
}

async function info() {
  const manifest = chrome.runtime.getManifest();
  return {
    ok: true,
    count: 1,
    text: manifest.version,
    version: manifest.version,
    name: manifest.name,
    id: chrome.runtime.id,
    base: BASE,
    poll_ms: POLL_MS,
    native_host: NATIVE_HOST,
    native_connected: Boolean(nativePort),
    native_error: lastNativeError,
  };
}

async function runCommand(command) {
  if (command.cmd === "info") return info();
  if (command.cmd === "list_tabs") return listTabs();
  if (command.cmd === "use_tab") return useTab(command.args.tab_id);
  if (command.cmd === "open_tab") return openTab(String(command.args.url || ""));
  const tab = await targetTab();
  if (!tab) return { ok: false, error: "no usable tab（先打开一个 http/https 页面）" };
  try {
    const response = await chrome.tabs.sendMessage(tab.id, {
      cmd: command.cmd,
      args: command.args || {},
    });
    return response || { ok: false, error: "empty response from content script" };
  } catch (error) {
    return { ok: false, error: String(error && error.message ? error.message : error) };
  }
}

async function post(path, payload) {
  await fetch(withToken(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

async function loop() {
  if (running) return;
  running = true;
  while (true) {
    try {
      const response = await fetch(withToken("/poll"));
      const command = await response.json();
      if (command && command.id) {
        const result = await runCommand(command);
        await post("/result", { id: command.id, result });
      } else {
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      }
      lastError = "";
    } catch (error) {
      lastError = String(error && error.message ? error.message : error);
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
  }
}

// ---------------------------------------------------------------- native 通道

// Chrome 会拉起 host（elementrpa-native-host），框架是一条独立进程；host 再去连
// 驱动的命名管道。驱动没起时 host 连不上管道就退出，这里退避重连。
function startNative() {
  if (!NATIVE_HOST || nativePort) return;
  let port;
  try {
    port = chrome.runtime.connectNative(NATIVE_HOST);
  } catch (error) {
    lastNativeError = String(error && error.message ? error.message : error);
    return;
  }
  nativePort = port;
  port.onMessage.addListener((message) => {
    if (!message || !message.id) return;
    runCommand(message).then((result) => {
      try {
        port.postMessage({ id: message.id, result });
      } catch (error) {
        lastNativeError = String(error && error.message ? error.message : error);
      }
    });
  });
  port.onDisconnect.addListener(() => {
    const message = chrome.runtime.lastError && chrome.runtime.lastError.message;
    lastNativeError = message || "native host 已断开";
    if (nativePort === port) nativePort = null;
    const wait = Math.min(nativeRetryMs, 30000);
    nativeRetryMs = Math.min(nativeRetryMs * 2, 30000);
    setTimeout(startNative, wait);
  });
  nativeRetryMs = 1500;
  lastNativeError = "";
}

// MV3 的 service worker 空闲 30s 就会被回收，回收后没有任何事件→再也不轮询。
// alarms 负责把它叫醒（最小周期 30s），tabs.onUpdated 让"切到目标页"立刻生效。
chrome.alarms.create("keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(() => {
  loop();
  startNative();
});
chrome.tabs.onUpdated.addListener(() => {
  loop();
  startNative();
});

chrome.runtime.onInstalled.addListener(() => {
  loop();
  startNative();
});
chrome.runtime.onStartup.addListener(() => {
  loop();
  startNative();
});
loop();
startNative();
