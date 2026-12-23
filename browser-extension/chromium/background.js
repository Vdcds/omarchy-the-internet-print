/* The Internet Print — One-click companion extension (Chromium / Chrome / Brave / Edge / Firefox / Zen) */

const api = typeof browser !== "undefined" ? browser : chrome;
const NATIVE_HOST = "site.theinternetprint.omarchy";
const TRACKING_PARAMS = new Set([
  "ref",
  "ref_src",
  "ref_url",
  "fbclid",
  "gclid",
  "dclid",
  "mc_cid",
  "mc_eid",
  "igshid",
  "si",
  "s",
  "t",
  "_hsenc",
  "_hsmi",
  "mkt_tok",
  "spm",
  "yclid",
]);

let collectedSet = new Set();
let totalCount = 0;
let showBadge = true;
let lastAddedUrl = "";

function canonicalUrl(raw) {
  try {
    const u = new URL(String(raw || "").trim());
    if (u.protocol !== "http:" && u.protocol !== "https:") return "";
    u.hash = "";
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    const kept = [];
    for (const [k, v] of u.searchParams.entries()) {
      const low = k.toLowerCase();
      if (!low.startsWith("utm_") && !TRACKING_PARAMS.has(low)) {
        kept.push([k, v]);
      }
    }
    kept.sort((a, b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1]));
    const params = new URLSearchParams(kept);
    const path = u.pathname === "/" ? "/" : u.pathname.replace(/\/+$/, "");
    const q = params.toString();
    const port =
      u.port &&
      !((u.protocol === "http:" && u.port === "80") || (u.protocol === "https:" && u.port === "443"))
        ? `:${u.port}`
        : "";
    return `${u.protocol}//${host}${port}${path}${q ? "?" + q : ""}`;
  } catch {
    return "";
  }
}

function sourceFromUrl(raw) {
  try {
    const u = new URL(raw);
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    if (host === "x.com" || host === "twitter.com") return "X";
    if (host === "news.ycombinator.com") return "Hacker News";
    if (host === "reddit.com" || host.endsWith(".reddit.com")) {
      const m = u.pathname.match(/^\/r\/([^/]+)/i);
      return m ? `r/${m[1]}` : "Reddit";
    }
    return host || "Web";
  } catch {
    return "Web";
  }
}

function sendNative(payload) {
  return new Promise((resolve, reject) => {
    try {
      const maybePromise = api.runtime.sendNativeMessage(NATIVE_HOST, payload, (response) => {
        const err = api.runtime.lastError;
        if (err) reject(new Error(err.message));
        else resolve(response);
      });
      if (maybePromise && typeof maybePromise.then === "function") {
        maybePromise.then(resolve, reject);
      }
    } catch (err) {
      reject(err);
    }
  });
}

async function loadPrefs() {
  const data = await api.storage.local.get(["showBadge", "pendingQueue"]);
  if (typeof data.showBadge === "boolean") showBadge = data.showBadge;
  return data;
}

async function applyBadge(count = totalCount) {
  totalCount = Number(count || 0);
  const text = showBadge && totalCount > 0 ? String(totalCount) : "";
  await api.action.setBadgeText({ text });
  await api.action.setBadgeBackgroundColor({ color: "#181816" });
  if (api.action.setBadgeTextColor) {
    await api.action.setBadgeTextColor({ color: "#faf9f6" });
  }
}

async function flashBadge(symbol, color) {
  await api.action.setBadgeText({ text: symbol });
  await api.action.setBadgeBackgroundColor({ color });
  setTimeout(() => {
    void applyBadge(totalCount);
  }, 1400);
}

function iconPaths(collected) {
  const prefix = collected ? "icons/collected" : "icons/icon";
  return {
    16: `${prefix}-16.png`,
    32: `${prefix}-32.png`,
    48: `${prefix}-48.png`,
    128: `${prefix}-128.png`,
  };
}

async function updateTabIndicator(tabId, url) {
  if (!tabId) return;
  const canon = canonicalUrl(url);
  const isCollected = Boolean(canon && collectedSet.has(canon));
  try {
    await api.action.setIcon({ tabId, path: iconPaths(isCollected) });
    await api.action.setTitle({
      tabId,
      title: isCollected
        ? "In The Internet Print (click for options)"
        : "Add to The Internet Print (Alt+P)",
    });
  } catch {}
}

async function refreshActiveTabIndicator() {
  try {
    const [tab] = await api.tabs.query({ active: true, currentWindow: true });
    if (tab?.id) await updateTabIndicator(tab.id, tab.url);
  } catch {}
}

async function syncFromNative() {
  try {
    const resp = await sendNative({ action: "get_state" });
    if (resp?.ok) {
      collectedSet = new Set(Array.isArray(resp.collectedUrls) ? resp.collectedUrls : []);
      await applyBadge(resp.totalCount || 0);
      await flushPendingQueue();
      await refreshActiveTabIndicator();
      return true;
    }
  } catch {}
  return false;
}

async function queueOfflineClip(article) {
  const { pendingQueue } = await api.storage.local.get(["pendingQueue"]);
  const queue = Array.isArray(pendingQueue) ? pendingQueue : [];
  const canon = canonicalUrl(article.url);
  if (!queue.some((item) => canonicalUrl(item.url) === canon)) {
    queue.push(article);
    await api.storage.local.set({ pendingQueue: queue });
  }
}

async function flushPendingQueue() {
  const { pendingQueue } = await api.storage.local.get(["pendingQueue"]);
  if (!Array.isArray(pendingQueue) || pendingQueue.length === 0) return;
  const remaining = [];
  for (const item of pendingQueue) {
    try {
      const resp = await sendNative({ action: "add", article: item, fetchIfMissing: false });
      if (resp?.ok) {
        collectedSet = new Set(resp.collectedUrls || []);
        totalCount = resp.totalCount || totalCount;
      } else {
        remaining.push(item);
      }
    } catch {
      remaining.push(item);
      break;
    }
  }
  await api.storage.local.set({ pendingQueue: remaining });
  await applyBadge(totalCount);
}

async function notifyInPage(tabId, opts) {
  if (!tabId) return false;
  try {
    await api.scripting.executeScript({
      target: { tabId },
      files: ["toast.js"],
    });
    await api.tabs.sendMessage(tabId, { type: "TIP_SHOW_TOAST", ...opts });
    return true;
  } catch {
    return false;
  }
}

async function fallbackBrowserNotification(title, message) {
  try {
    await api.notifications.create(`tip-${Date.now()}`, {
      type: "basic",
      iconUrl: api.runtime.getURL("icons/icon-128.png"),
      title,
      message,
    });
  } catch {}
}

async function showFeedback(tabId, opts) {
  const shown = await notifyInPage(tabId, opts);
  if (!shown) {
    await fallbackBrowserNotification(opts.message, opts.detail || "");
  }
}

async function submitArticle(article, tabId, { fetchIfMissing = false } = {}) {
  try {
    const resp = await sendNative({
      action: "add",
      article,
      fetchIfMissing,
    });
    if (!resp?.ok) {
      throw new Error(resp?.error || "Native host error");
    }
    collectedSet = new Set(Array.isArray(resp.collectedUrls) ? resp.collectedUrls : []);
    totalCount = Number(resp.totalCount || 0);
    await applyBadge(totalCount);
    if (tabId) await updateTabIndicator(tabId, article.url);

    if (resp.status === "duplicate") {
      await flashBadge("•", "#696962");
      await showFeedback(tabId, {
        message: "Already in The Print",
        detail: resp.article?.title || article.title,
        showUndo: true,
        undoAction: "REMOVE_ACTIVE_TAB",
        tone: "warn",
      });
      return resp;
    }

    lastAddedUrl = resp.article?.url || article.url;
    await flashBadge("✓", "#e84a24");
    const mins = resp.article?.readingTimeMin ? `${resp.article.readingTimeMin} min · ` : "";
    const statusNote =
      article.extractionStatus === "paywalled"
        ? "URL saved (paywall respected)"
        : article.extractionStatus === "pending"
          ? "URL saved (retry import in panel)"
          : `${mins}${resp.article?.source || article.source}`;
    await showFeedback(tabId, {
      message: "Added to The Print",
      detail: statusNote,
      showUndo: true,
      undoAction: "UNDO_LAST",
      tone: "ok",
    });
    return resp;
  } catch (err) {
    await queueOfflineClip(article);
    await flashBadge("!", "#b45309");
    await showFeedback(tabId, {
      message: "Queued locally (run install.sh)",
      detail: String(err?.message || "Native host unavailable"),
      showUndo: false,
      tone: "warn",
    });
    return { ok: false, error: String(err?.message || err) };
  }
}

async function clipTab(tab) {
  if (!tab?.id || !tab.url || !/^https?:\/\//i.test(tab.url)) {
    await flashBadge("–", "#696962");
    await fallbackBrowserNotification("The Internet Print", "Open any public http/https article to add it.");
    return;
  }

  let extracted = null;
  try {
    const results = await api.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["extractor.js"],
    });
    extracted = results?.[0]?.result || null;
  } catch {
    extracted = null;
  }

  const article = extracted?.url
    ? extracted
    : {
        url: tab.url,
        title: String(tab.title || sourceFromUrl(tab.url)).slice(0, 260),
        source: sourceFromUrl(tab.url),
        author: "",
        leadImage: "",
        readingTimeMin: 3,
        wordCount: 0,
        summary: "",
        body: "",
        kind: "article",
        extractionStatus: "pending",
      };

  await submitArticle(article, tab.id, { fetchIfMissing: false });
}

async function clipLink(linkUrl, linkText, tabId) {
  if (!linkUrl || !/^https?:\/\//i.test(linkUrl)) return;
  const source = sourceFromUrl(linkUrl);
  const title = String(linkText || source).trim().slice(0, 260) || source;
  const article = {
    url: linkUrl,
    title,
    source,
    kind: "link",
    extractionStatus: "pending",
    readingTimeMin: 3,
  };
  await submitArticle(article, tabId, { fetchIfMissing: true });
}

async function clipSelection(selectionText, tab) {
  const cleanSel = String(selectionText || "").trim();
  if (!cleanSel) return;
  const url = tab?.url && /^https?:\/\//i.test(tab.url) ? tab.url : "";
  const source = url ? sourceFromUrl(url) : "Selection";
  const pageTitle = tab?.title ? String(tab.title).slice(0, 180) : cleanSel.slice(0, 100);
  const words = cleanSel.split(/\s+/).filter(Boolean).length;
  const article = {
    url,
    title: `Excerpt: ${pageTitle}`.slice(0, 260),
    source,
    summary: cleanSel.slice(0, 280),
    body: cleanSel.slice(0, 12000),
    selectionText: cleanSel.slice(0, 12000),
    wordCount: words,
    readingTimeMin: Math.max(1, Math.round(words / 225)),
    kind: "selection",
    extractionStatus: "extracted",
  };
  await submitArticle(article, tab?.id, { fetchIfMissing: false });
}

async function undoLastAddition(tabId) {
  try {
    const resp = await sendNative({ action: "undo_add" });
    if (resp?.ok) {
      collectedSet = new Set(Array.isArray(resp.collectedUrls) ? resp.collectedUrls : []);
      await applyBadge(resp.totalCount || 0);
      await refreshActiveTabIndicator();
      if (resp.status === "undone" && tabId) {
        await showFeedback(tabId, {
          message: "Undid last addition",
          detail: resp.title || "",
          showUndo: false,
          tone: "warn",
        });
      }
      return resp;
    }
  } catch {}
  return { ok: false };
}

function registerContextMenus() {
  api.contextMenus.removeAll(() => {
    api.contextMenus.create({
      id: "tip-add-page",
      title: "Add to The Print",
      contexts: ["page"],
    });
    api.contextMenus.create({
      id: "tip-add-link",
      title: "Add link to The Print",
      contexts: ["link"],
    });
    api.contextMenus.create({
      id: "tip-add-selection",
      title: "Add selection to The Print",
      contexts: ["selection"],
    });
    api.contextMenus.create({
      id: "tip-undo-last",
      title: "Undo last addition to The Print",
      contexts: ["action"],
    });
    api.contextMenus.create({
      id: "tip-toggle-badge",
      type: "checkbox",
      checked: showBadge,
      title: "Show collection count badge",
      contexts: ["action"],
    });
  });
}

// ONE CLICK on the toolbar icon — no popup, no dialog, no redirect!
api.action.onClicked.addListener((tab) => {
  void clipTab(tab);
});

api.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "tip-add-page" && tab) {
    await clipTab(tab);
  } else if (info.menuItemId === "tip-add-link" && info.linkUrl) {
    await clipLink(info.linkUrl, info.selectionText || info.linkUrl, tab?.id);
  } else if (info.menuItemId === "tip-add-selection" && info.selectionText) {
    await clipSelection(info.selectionText, tab);
  } else if (info.menuItemId === "tip-undo-last") {
    await undoLastAddition(tab?.id);
  } else if (info.menuItemId === "tip-toggle-badge") {
    showBadge = Boolean(info.checked);
    await api.storage.local.set({ showBadge });
    await applyBadge(totalCount);
  }
});

api.commands.onCommand.addListener(async (command) => {
  const [tab] = await api.tabs.query({ active: true, currentWindow: true });
  if (command === "add-current-page" && tab) {
    await clipTab(tab);
  } else if (command === "undo-last-add") {
    await undoLastAddition(tab?.id);
  }
});

api.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    const tab = await api.tabs.get(tabId);
    await updateTabIndicator(tabId, tab.url);
  } catch {}
});

api.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.url || changeInfo.status === "complete") {
    void updateTabIndicator(tabId, changeInfo.url || tab.url);
  }
});

api.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    if (msg?.type === "UNDO_LAST") {
      sendResponse(await undoLastAddition(sender?.tab?.id));
    } else if (msg?.type === "REMOVE_ACTIVE_TAB" && sender?.tab?.url) {
      try {
        const resp = await sendNative({ action: "remove_by_url", url: sender.tab.url });
        if (resp?.ok) {
          collectedSet = new Set(resp.collectedUrls || []);
          await applyBadge(resp.totalCount || 0);
          await updateTabIndicator(sender.tab.id, sender.tab.url);
        }
        sendResponse(resp);
      } catch {
        sendResponse({ ok: false });
      }
    } else {
      sendResponse({ ok: false });
    }
  })();
  return true;
});

api.runtime.onInstalled.addListener(async () => {
  await loadPrefs();
  registerContextMenus();
  await syncFromNative();
});

api.runtime.onStartup.addListener(async () => {
  await loadPrefs();
  registerContextMenus();
  await syncFromNative();
});

// Initialize on worker wake
void loadPrefs().then(() => syncFromNative());
