// 舊站與新站各在自己的頂層分頁操作 localStorage。只在使用者同意後傳送看屋物件。
// 獨立入口不依賴舊站已快取的地圖模組，支援原本尚未有轉址程式的版本。
const PUBLIC = "https://housepricetw.pages.dev";
const STORE = "dth_v1", MOVED = "dth_watch_moved_v1";
const CHANNEL = "housepricetw-watch-v1";
const textFields = ["code", "district", "address", "type", "url", "note", "pros", "cons", "visit", "seen"];
const numberFields = ["price", "ping", "age", "lat", "lng", "rating"];

// 新舊兩端都只接受清單的已知欄位。附近店家快取可重查，個人設定與追蹤清單留在原站。
function watchItems(list) {
  if (!Array.isArray(list) || !list.length) throw new Error("清單無法讀取");
  return list.map(w => {
    if (!w || typeof w.id !== "string" || !w.id || typeof w.name !== "string" || !w.name ||
        ["__proto__", "constructor", "prototype"].includes(w.id)) throw new Error("物件格式錯誤");
    const item = { id: w.id, name: w.name };
    for (const k of textFields) if (typeof w[k] === "string") item[k] = w[k];
    for (const k of numberFields) item[k] = Number.isFinite(w[k]) ? w[k] : null;
    if (w.trip === true) item.trip = true;
    if (w.check) {
      item.check = {};
      for (const [key, mark] of Object.entries(w.check)) {
        if (/^[a-z]{2,16}$/.test(key) && ["0", "1", "2"].includes(mark)) item.check[key] = mark;
      }
    }
    if (Array.isArray(w.seenKeys)) item.seenKeys = w.seenKeys.filter(k => typeof k === "string");
    return item;
  });
}

function merge(items) {
  const raw = localStorage.getItem(STORE);
  const data = raw === null ? {} : JSON.parse(raw);
  if (!data || typeof data !== "object" || Array.isArray(data) ||
      ("watch" in data && !Array.isArray(data.watch))) throw new Error("保留原資料");
  const list = data.watch || [], seen = new Set(list.map(w => w.id));
  const before = list.length;
  for (const item of watchItems(items)) {
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    list.push(item);
  }
  const added = list.length - before;
  if (added) {
    const saved = JSON.stringify({ ...data, watch: list });
    if (localStorage.getItem(STORE) !== raw) throw new Error("清單已變更");
    localStorage.setItem(STORE, saved);
    if (localStorage.getItem(STORE) !== saved) throw new Error("未確認寫入");
  }
  return added;
}

// 僅在新站獨立的接收頁執行。核對開啟此頁的視窗及完整來源，不信任網址參數或萬用網域。
function receiveTransfer() {
  const status = document.getElementById("status"), source = window.opener;
  if (!source || window.top !== window || location.origin !== PUBLIC) {
    status.textContent = "請從舊站的看屋清單開始移轉。";
    return;
  }
  const allowed = document.querySelector('meta[name="watch-origins"]').content.split(" ");
  let origin = "";
  async function receive(e) {
    if (e.source !== source || e.data?.channel !== CHANNEL) return;
    if (e.data.type === "hello" && !origin) {
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(e.origin));
      if (!allowed.includes(btoa(String.fromCharCode(...new Uint8Array(digest))))) return;
      origin = e.origin;
      source.postMessage({ channel: CHANNEL, type: "ready" }, origin);
    } else if (origin && e.origin === origin && e.data.type === "items") {
      window.removeEventListener("message", receive);
      try {
        const added = merge(e.data.items);
        status.textContent = "已儲存看屋清單，可關閉此頁。";
        source.postMessage({ channel: CHANNEL, type: "saved", added }, origin);
      } catch {
        status.textContent = "無法確認儲存結果，請回舊站使用備份功能。";
        source.postMessage({ channel: CHANNEL, type: "error" }, origin);
      }
    }
  }
  window.addEventListener("message", receive);
  setTimeout(() => {
    window.removeEventListener("message", receive);
    if (!origin) status.textContent = "無法連上舊站。請關閉此頁，回舊站重試或匯出備份。";
  }, 30000);
}

export function offerTransfer(count, next) {
  if (new URL(next).origin !== PUBLIC || location.origin === PUBLIC) return;
  const card = document.createElement("dialog");
  card.id = "watch-move";
  card.setAttribute("aria-labelledby", "move-title");
  card.innerHTML = `<style>
    #watch-move {box-sizing:border-box;width:min(430px,92vw);height:fit-content;max-height:94dvh;overflow:auto;margin:auto;padding:clamp(20px,5vw,30px);border:0;border-radius:20px;background:#fff;color:#18353d;text-align:left;font:16px/1.65 system-ui,sans-serif;box-shadow:0 16px 60px #042a3730}
    #watch-move::backdrop {background:#eff7f5}
    #watch-move h1 {font:700 23px/1.4 system-ui,sans-serif;color:#14323e;margin:10px 0;outline:none}
    #watch-move p {margin:12px 0;color:#435761;font-size:15px}
    #watch-move a, #watch-move strong {color:#006c60;font-weight:650}
    #watch-move button {width:100%;padding:12px 10px;margin:6px 0;border-radius:10px;color:#075c52;background:#ecf5f3;border:0;font:600 16px system-ui;cursor:pointer}
    #watch-move #move-yes {background:#007565;color:#fff}
    #watch-move button:disabled {opacity:.6;cursor:wait}
    #watch-move [hidden] {display:none}
    #watch-move #move-status {font-weight:600;color:#854400}
  </style>
  <strong>台灣房價地圖</strong>
  <h1 id="move-title" tabindex="-1" autofocus>${count ? "要移轉 " + count + " 筆看屋物件嗎？" : "找不到可移轉的看屋清單"}</h1>
  <p>${count ? "同意後會開啟新分頁，在這個瀏覽器內將物件、地址、價格、評分和筆記複製到 housepricetw.pages.dev。" : "請確認使用當初儲存物件的裝置、瀏覽器和舊網址。"}</p>
  <p ${count ? "" : "hidden"}>保留舊站資料。重複物件以新站為準。清單不會上傳到伺服器，預算、上班地點和追蹤設定不會移轉。</p>
  <div role="status" id="move-status"></div>
  <button type="button" id="move-yes" ${count ? "" : "hidden"}>同意並移轉</button>
  <button type="button" id="move-skip">${count ? "暫不移轉，前往新站" : "回到新站"}</button>
  <p><a href="./?backup=1">查看舊清單或匯出備份</a></p>`;
  document.body.appendChild(card);
  const yes = card.querySelector("#move-yes"), skip = card.querySelector("#move-skip");
  const status = card.querySelector("#move-status");
  card.addEventListener("cancel", e => { e.preventDefault(); if (!skip.disabled) skip.click(); });
  skip.onclick = () => location.replace(next);
  card.showModal();

  yes.onclick = () => {
    let items;
    try { items = watchItems(JSON.parse(localStorage.getItem(STORE)).watch); }
    catch { status.textContent = "無法讀取清單。請先查看舊清單或匯出備份。"; return; }
    if (items.length !== count) { location.reload(); return; }
    const receiver = window.open(PUBLIC + "/watch-transfer", "_blank");
    if (!receiver) { status.textContent = "瀏覽器阻擋了新分頁，請允許開啟後重試，或匯出備份。"; return; }
    yes.disabled = skip.disabled = true;
    status.textContent = "正在連接新站…";
    let sent = false;
    const timer = setTimeout(() => finish(false), 25000);
    const check = setInterval(() => {
      if (receiver.closed) return finish(false);
      if (!sent) receiver.postMessage({ channel: CHANNEL, type: "hello" }, PUBLIC);
    }, 400);
    function finish(ok, added) {
      clearTimeout(timer);
      clearInterval(check);
      window.removeEventListener("message", reply);
      receiver.close();
      if (!ok) {
        status.textContent = "未能確認新站已儲存。舊清單仍在，可重試或匯出備份。";
        yes.disabled = skip.disabled = false;
        return;
      }
      try { localStorage.setItem(MOVED, "1"); } catch { /* 不影響已儲存的新站清單 */ }
      status.textContent = `已新增 ${added} 筆，保留新站已有的 ${items.length - added} 筆。正在前往新站…`;
      setTimeout(() => location.replace(next), 1500);
    }
    function reply(e) {
      if (e.source !== receiver || e.origin !== PUBLIC || e.data?.channel !== CHANNEL) return;
      if (e.data.type === "ready" && !sent) {
        sent = true;
        receiver.postMessage({ channel: CHANNEL, type: "items", items }, PUBLIC);
      } else if (sent && e.data.type === "saved" && Number.isInteger(e.data.added)) finish(true, e.data.added);
      else if (e.data.type === "error") finish(false);
    }
    window.addEventListener("message", reply);
  };
}

// 從新站「我的看屋」主動重試時直接載入這個獨立頁，略過舊首頁的自動跳轉與完成標記。
const entry = document.querySelector('meta[name="watch-origins"]');
if (entry && location.origin === PUBLIC) receiveTransfer();
else if (entry && location.href.startsWith(entry.dataset.legacy) && window.top === window) {
  let count = 0;
  try {
    const items = JSON.parse(localStorage.getItem(STORE) || "{}").watch;
    if (Array.isArray(items)) count = items.length;
  } catch { /* 顯示備份連結 */ }
  offerTransfer(count, PUBLIC + "/?backup=1");
}
