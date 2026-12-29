// 地圖和走勢頁各載入一次。站點代號由 Pages 部署時填入，本機及其他站台不送資料。
(() => {
  if (document.documentElement.dataset.redirecting) return;
  const token = document.currentScript?.dataset.site;
  const host = document.currentScript?.dataset.host;
  if (!/^[0-9a-f]{32}$/.test(token) || !host || location.origin !== "https://" + host) return;
  const entry = host === "housepricetw.pages.dev" ? /^\/(?:index\.html|trend(?:\.html)?)?$/ :
    /^\/housepriceanalysis\/(?:index\.html|trend\.html)?$/;
  if (!entry.test(location.pathname)) return;
  if (navigator.doNotTrack === "1" || navigator.globalPrivacyControl || navigator.webdriver) return;
  try {
    // 與地圖選單共用獨立偏好；舊版設定只在尚未明確選擇時採用。
    const preference = localStorage.getItem("housepriceanalysis.analytics");
    if (preference !== null ? preference !== "on" :
        JSON.parse(localStorage.getItem("dth_v1") || "{}")?.settings?.analytics === false) return;
  } catch { return; }
  if (document.querySelector("script[data-cf-beacon]") || !navigator.onLine) return;
  // 縣市、篩選與分享連結會改寫網址。只計整頁瀏覽，不把站內操作當成新頁面。
  const beacon = document.createElement("script");
  beacon.type = "module";
  beacon.async = true;
  beacon.referrerPolicy = "strict-origin";
  beacon.src = "https://static.cloudflareinsights.com/beacon.min.js";
  beacon.dataset.cfBeacon = JSON.stringify({ token, spa: false });
  document.head.append(beacon);
})();
