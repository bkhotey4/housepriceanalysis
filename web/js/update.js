// 兩個入口都在載入資料前開始檢查。未經部署的本機預覽不註冊離線快取。
(() => {
  const { release: pageVersion, legacy } = document.currentScript.dataset;
  if (!pageVersion) return;

  // 只從部署指定的舊站跳到這頁的固定正式網址。備份入口與已快取的離線頁保留在原站。
  const target = document.querySelector('link[rel="canonical"]')?.href;
  if (legacy && location.href.startsWith(legacy) && navigator.onLine && target &&
      new URL(target).origin !== location.origin && new URLSearchParams(location.search).get("backup") !== "1") {
    document.documentElement.dataset.redirecting = "true";
    const next = target + location.search + location.hash;
    let count = 0;
    try {
      if (!localStorage.getItem("dth_watch_moved_v1")) {
        const list = JSON.parse(localStorage.getItem("dth_v1") || "{}").watch;
        if (Array.isArray(list)) count = list.length;
      }
    } catch { /* 不改寫讀不到的舊資料，仍可從備份入口重試 */ }
    if (count && window.top === window) {
      import("./transfer.js").then(m => m.offerTransfer(count, next)).catch(() => location.replace(next));
    } else location.replace(next);
    return;
  }
  if (!("serviceWorker" in navigator)) return;

  const sw = navigator.serviceWorker;
  const entry = location.href; // 首頁載入後會把 find=1 等一次性參數從網址移除。
  const guard = "house-update:" + location.pathname;
  let busy = false, reloading = false;

  // 不強制重載已開始操作的頁面。下次開啟時就會直接使用已安裝的新版。
  for (const event of ["pointerdown", "keydown", "input", "change", "wheel", "touchstart"]) {
    window.addEventListener(event, () => { busy = true; }, { capture: true, passive: true, once: true });
  }

  function askVersion() {
    sw.controller?.postMessage({ type: "HOUSE_GET_VERSION" });
  }
  sw.addEventListener("message", event => {
    if (event.source !== sw.controller || event.data?.type !== "HOUSE_VERSION") return;
    const version = event.data.version;
    if (!version || reloading || busy || document.hidden) return;
    if (version === pageVersion) {
      try { sessionStorage.removeItem(guard); } catch { /* 隱私模式 */ }
      return;
    }
    // 同一版最多自動重載一次，避免 CDN 尚未同步時反覆刷新。
    try {
      if (sessionStorage.getItem(guard) === version) return;
      sessionStorage.setItem(guard, version);
    } catch {
      if (history.state?.houseReload === version) return;
      history.replaceState({ ...history.state, houseReload: version }, "");
    }
    reloading = true;
    if (location.href !== entry) history.replaceState(history.state, "", entry);
    location.reload();
  });
  // 既要接住背景安裝完成，也要涵蓋新 worker 在頁面程式執行前就接管的情況。
  sw.addEventListener("controllerchange", askVersion);
  askVersion();

  let checking = false;
  async function check() {
    if (checking || reloading || document.hidden) return;
    checking = true;
    try {
      const reg = await sw.register("sw.js", { updateViaCache: "none" });
      if (reg.active && !reg.installing && !reg.waiting) await reg.update();
    } catch { /* 斷線或更新失敗時，繼續用已安裝的完整版本。 */ }
    finally { checking = false; }
  }
  check();
  window.addEventListener("online", check);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) { askVersion(); check(); }
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) { askVersion(); check(); }
  });
})();
