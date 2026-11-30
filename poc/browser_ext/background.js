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

let running = false;
let lastError = "";

function withToken(path) {
  return BASE + path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(TOKEN);
}

async function targetTab() {
  const tabs = await chrome.tabs.query({ url: "http://127.0.0.1/*" });
  if (tabs.length === 0) return null;
  // prefer the active one, else the first localhost tab
  return tabs.find((tab) => tab.active) || tabs[0];
}

async function listTabs() {
  const tabs = await chrome.tabs.query({});
  return {
    ok: true,
    count: tabs.length,
    tabs: tabs.map((tab) => ({ id: tab.id, url: tab.url || "", title: tab.title || "" })),
  };
}

async function openTab(url) {
  const tab = await chrome.tabs.create({ url, active: true });
  return { ok: true, count: 1, text: String(tab.id), tabs: [{ id: tab.id, url }] };
}

async function runCommand(command) {
  if (command.cmd === "list_tabs") return listTabs();
  if (command.cmd === "open_tab") return openTab(String(command.args.url || ""));
  const tab = await targetTab();
  if (!tab) return { ok: false, error: "no localhost tab" };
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

chrome.runtime.onInstalled.addListener(() => {
  loop();
});
chrome.runtime.onStartup.addListener(() => {
  loop();
});
loop();
