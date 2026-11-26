import { btcBearTab } from "./tabs/btcBear.js";

/**
 * 可扩展的多标签页注册表。
 * 后续新增页面只需在 src/tabs/ 下创建模块，并追加到此数组即可。
 */
const TABS = [
  btcBearTab,
];

let currentTabId = null;
let currentCleanup = null;

function getTabIdFromHash() {
  const raw = window.location.hash.replace(/^#\/?/, "").trim();
  if (raw && TABS.some((t) => t.id === raw)) {
    return raw;
  }
  return TABS[0].id;
}

function renderNav(activeId) {
  const nav = document.getElementById("tab-nav");
  if (!nav) return;
  nav.innerHTML = TABS.map(
    (t) =>
      `<button class="tab-btn ${t.id === activeId ? "active" : ""}" data-tab="${t.id}" type="button">${t.label}</button>`
  ).join("");
  nav.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.tab;
      if (id !== currentTabId) {
        window.location.hash = `#${id}`;
      }
    });
  });
}

async function mountTab(tabId) {
  const tab = TABS.find((t) => t.id === tabId) || TABS[0];
  if (currentCleanup) {
    try { currentCleanup(); } catch (_) {}
    currentCleanup = null;
  }
  currentTabId = tab.id;
  renderNav(tab.id);

  const root = document.getElementById("app-root");
  const headerMeta = document.getElementById("header-meta");
  root.innerHTML = `<div class="loading-state"><div class="spinner"></div><p>正在加载「${tab.label}」数据…</p></div>`;

  try {
    const cleanup = await tab.mount(root, headerMeta);
    if (typeof cleanup === "function") {
      currentCleanup = cleanup;
    }
  } catch (err) {
    console.error(err);
    root.innerHTML = `
      <div class="alert-banner error">
        <div>
          <strong>页面加载失败</strong>：${err.message || err}。<br/>
          请稍后刷新重试，或检查仓库 <code>data/summary.json</code> 是否已生成。
        </div>
      </div>`;
  }
}

window.addEventListener("hashchange", () => {
  const nextId = getTabIdFromHash();
  if (nextId !== currentTabId) {
    mountTab(nextId);
  }
});

document.addEventListener("DOMContentLoaded", () => {
  mountTab(getTabIdFromHash());
});
