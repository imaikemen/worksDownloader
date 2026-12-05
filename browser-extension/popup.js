const BRIDGE_HEADER = "works-appreciation-downloader";
const DEFAULT_PORTS = [18765, 18766, 18767, 8000, 8786];
const PLATFORM_DOMAINS = {
  douyin: ["douyin.com", "iesdouyin.com"],
  xiaohongshu: ["xiaohongshu.com"],
  rednote: ["rednote.com"],
  weibo: ["weibo.com", "weibo.cn", "sina.com.cn"],
  x: ["x.com", "twitter.com"],
  bilibili: ["bilibili.com"],
};
const PLATFORM_NAMES = {
  douyin: "抖音",
  xiaohongshu: "小红书（国内）",
  rednote: "RedNote（海外）",
  weibo: "微博",
  x: "X",
  bilibili: "B站",
};

let activePort = null;
let cachedCookies = { douyin: [], xiaohongshu: [], rednote: [], weibo: [], x: [], bilibili: [] };

function detectBrowserName() {
  return /Edg\//i.test(navigator.userAgent) ? "edge" : "chrome";
}

function setStatus(text, kind = "") {
  const box = document.getElementById("status-box");
  box.textContent = text;
  box.className = "status show" + (kind ? " " + kind : "");
}

function setConnBadge(text, kind = "") {
  const el = document.getElementById("conn-badge");
  el.textContent = text;
  el.className = "badge" + (kind ? " " + kind : "");
}

function getAllCookiesForDomain(domain) {
  return new Promise((resolve) => {
    try {
      chrome.cookies.getAll({ domain }, (list) => {
        if (chrome.runtime.lastError || !Array.isArray(list)) {
          resolve([]);
          return;
        }
        resolve(list);
      });
    } catch {
      resolve([]);
    }
  });
}

async function collectPlatformCookies(platform) {
  const domains = PLATFORM_DOMAINS[platform] || [];
  const seen = new Map();
  for (const dom of domains) {
    const list = await getAllCookiesForDomain(dom);
    for (const c of list) {
      if (!c || !c.name || !c.domain) continue;
      const key = `${c.domain}|${c.path || "/"}|${c.name}`;
      seen.set(key, {
        name: c.name,
        value: c.value || "",
        domain: c.domain,
        path: c.path || "/",
        expires: typeof c.expirationDate === "number" ? Math.floor(c.expirationDate) : null,
        secure: Boolean(c.secure),
        httponly: Boolean(c.httpOnly),
      });
    }
  }
  return Array.from(seen.values());
}

async function scanAllLocalCookies() {
  for (const platform of Object.keys(PLATFORM_DOMAINS)) {
    const items = await collectPlatformCookies(platform);
    cachedCookies[platform] = items;
    const el = document.getElementById(`meta-${platform}`);
    if (!el) continue;
    if (items.length > 0) {
      if (platform === "xiaohongshu" || platform === "rednote") {
        const names = new Set(items.map((c) => c.name));
        const hasSession = names.has("web_session") || names.has("a1");
        el.textContent = hasSession
          ? `已登录（检测到 ${items.length} 条 Cookie）`
          : `已检测到 ${items.length} 条 Cookie（未见登录态）`;
        el.className = hasSession ? "meta ready" : "meta";
      } else {
        el.textContent = `已检测到 ${items.length} 条 Cookie`;
        el.className = "meta ready";
      }
    } else {
      el.textContent = "当前浏览器未检测到登录态";
      el.className = "meta";
    }
  }
}

async function probePort(port) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1200);
  try {
    const res = await fetch(`http://127.0.0.1:${port}/api/health`, {
      method: "GET",
      headers: { "X-Works-Bridge": BRIDGE_HEADER },
      signal: controller.signal,
    });
    if (!res.ok) return null;
    const data = await res.json();
    if (data && data.ok) {
      return { port, version: data.version || "" };
    }
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
  return null;
}

async function discoverApp(extraPort = null) {
  setConnBadge("连接中…");
  const ports = [];
  if (extraPort && Number.isFinite(Number(extraPort))) {
    ports.push(Number(extraPort));
  }
  for (const p of DEFAULT_PORTS) {
    if (!ports.includes(p)) ports.push(p);
  }
  for (const port of ports) {
    const found = await probePort(port);
    if (found) {
      activePort = found.port;
      document.getElementById("custom-port").value = String(found.port);
      setConnBadge(`已连接 v${found.version || "2.1.2"}`, "ok");
      return true;
    }
  }
  activePort = null;
  setConnBadge("未检测到桌面端", "warn");
  return false;
}

async function syncPlatforms(platforms) {
  if (!activePort) {
    const ok = await discoverApp(document.getElementById("custom-port").value);
    if (!ok) {
      setStatus("未检测到正在运行的桌面软件。请先打开 WorksDownloader，或点击「复制为 cookies.txt」手动导入。", "err");
      return;
    }
  }
  await scanAllLocalCookies();
  const payload = {};
  for (const p of platforms) {
    if ((cachedCookies[p] || []).length > 0) {
      payload[p] = cachedCookies[p];
    }
  }
  if (Object.keys(payload).length === 0) {
    setStatus("当前浏览器中没有检测到所选平台的 Cookie，请先在本浏览器登录对应网站。", "err");
    return;
  }
  setStatus("正在同步到桌面端…");
  try {
    const res = await fetch(`http://127.0.0.1:${activePort}/api/extension/sync-cookies`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Works-Bridge": BRIDGE_HEADER,
      },
      body: JSON.stringify({
        source_browser: detectBrowserName(),
        platforms: payload,
      }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      setStatus("同步失败：" + ((data && data.error) || `HTTP ${res.status}`), "err");
      return;
    }
    const parts = Object.entries(data.synced || {}).map(
      ([p, info]) => `${PLATFORM_NAMES[p] || p}（${info.cookie_count || 0} 条）`
    );
    setStatus(`同步成功：${parts.join("、")}。现在可以直接回到桌面端点击「盘点作品」！`, "ok");
  } catch (err) {
    setStatus("连接桌面端失败：" + (err && err.message ? err.message : String(err)), "err");
  }
}

function toNetscapeText(allPlatforms) {
  const lines = ["# Netscape HTTP Cookie File"];
  for (const p of allPlatforms) {
    for (const c of cachedCookies[p] || []) {
      const dom = c.domain;
      const includeSub = dom.startsWith(".") ? "TRUE" : "FALSE";
      const path = c.path || "/";
      const secure = c.secure ? "TRUE" : "FALSE";
      const exp = c.expires ? String(c.expires) : "0";
      const prefix = c.httponly ? "#HttpOnly_" : "";
      lines.push(`${prefix}${dom}\t${includeSub}\t${path}\t${secure}\t${exp}\t${c.name}\t${c.value}`);
    }
  }
  return lines.join("\n") + "\n";
}

document.addEventListener("DOMContentLoaded", async () => {
  await Promise.all([scanAllLocalCookies(), discoverApp()]);

  const allSlots = ["douyin", "xiaohongshu", "rednote", "weibo", "x", "bilibili"];
  document.getElementById("btn-sync-all").addEventListener("click", () => {
    void syncPlatforms(allSlots);
  });
  document.querySelectorAll("[data-sync]").forEach((btn) => {
    btn.addEventListener("click", () => {
      void syncPlatforms([btn.dataset.sync]);
    });
  });
  document.getElementById("btn-reconnect").addEventListener("click", async () => {
    const ok = await discoverApp(document.getElementById("custom-port").value);
    if (ok) setStatus(`已重新连接到桌面端（端口 ${activePort}）`, "ok");
    else setStatus("未检测到桌面端，请确认已打开 WorksDownloader v2.1.1。", "err");
  });
  document.getElementById("btn-use-port").addEventListener("click", async () => {
    const val = document.getElementById("custom-port").value.trim();
    const ok = await discoverApp(val);
    if (ok) setStatus(`端口 ${activePort} 连接成功！`, "ok");
    else setStatus(`端口 ${val || "(空)"} 未响应。`, "err");
  });
  document.getElementById("btn-copy-txt").addEventListener("click", async () => {
    await scanAllLocalCookies();
    const txt = toNetscapeText(allSlots);
    try {
      await navigator.clipboard.writeText(txt);
      setStatus("已复制全部平台 Netscape cookies.txt 到剪贴板，可粘贴到桌面端「手动导入」。", "ok");
    } catch {
      setStatus("剪贴板写入失败，请先打开桌面端并使用「一键同步」。", "err");
    }
  });
});
