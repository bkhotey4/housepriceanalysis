// 搜尋：即時自動補全、地址／地標／路名搜尋與標記（從 main.js 拆出來；共用的狀態與小工具從 main.js 匯入）
import * as L from "./logic.js";
import { showPoi } from "./poi.js";
import { $, D, S, ZOOM, allLines, enterCounty, esc, getJSON, isNation, loadRoads, main, pick, refreshPins, refreshRoads, renderPanel, roadsNow, selectDistrict, sheet, toast, view } from "./main.js";

// 車站：全台版先切到車站所在的縣市（看路線標的縣市；跨縣市的線用最近的縣市中心），再移到最近的行政區
async function gotoStation(lineName, st) {
  const [name, lat, lng] = st;
  if (D.tw) {
    const ln = allLines().find(l => l.name === lineName) || {};
    const near = D.tw.counties.filter(c => c.has_data && (!(ln.counties || []).length || ln.counties.includes(c.code)))
      .map(c => [c, L.distKm(lat, lng, c.lat, c.lng)]).sort((a, b) => a[1] - b[1]);
    const code = (ln.counties || []).length === 1 ? ln.counties[0] : near.length ? near[0][0].code : null;
    if (code && (!D.county || D.county.code !== code)) { if (!(await enterCounty(code, false))) return; }
  }
  const d = (D.districts || []).map(x => [x, L.distKm(lat, lng, x.lat, x.lng)]).sort((a, b) => a[1] - b[1])[0];
  if (d && d[1] <= 15 && d[0].name !== S.current) selectDistrict(d[0].name, false);
  pick(["station", [lineName, name]]);
  view.flyTo(lat, lng, Math.max(view.zoom, ZOOM.point));
  toast(`已定位車站：${name}（${lineName}）`);
}

// 找咖啡、飲料、甜點、蛋糕：在指定的區、剛搜尋的地址或目前這一區打開「周邊」，捲到咖啡甜點那一段
export async function searchSweets(sw) {
  let lat, lng, label;
  if (sw.district && D.dmap && D.dmap[sw.district]) { const d = D.dmap[sw.district]; if (S.current !== sw.district) selectDistrict(sw.district, false); [lat, lng, label] = [d.lat, d.lng, sw.district]; }
  else if (S.pin) [lat, lng, label] = [S.pin.lat, S.pin.lng, S.pin.label || "搜尋的地點"];
  else if (D.dmap && D.dmap[S.current]) { const d = D.dmap[S.current]; [lat, lng, label] = [d.lat, d.lng, S.current]; }
  if (lat == null) { toast(`先選一個行政區或搜尋地址，再找${sw.label}（例如「善化 ${sw.kw}」）`); return false; }
  await showPoi(lat, lng, label + "（" + sw.label + "）");
  const go = () => { const h = [...document.querySelectorAll("#tab-body h2")].find(x => /咖啡、飲料/.test(x.textContent)); if (h) h.scrollIntoView({ block: "start" }); };
  go(); setTimeout(go, 300);
  return true;
}

// ------------------------------------------------------------------ 最近搜尋紀錄（Google Maps 風格）
const RECENT_KEY = "house_recent_searches_v1";
export function getRecentSearches() {
  try {
    const s = localStorage.getItem(RECENT_KEY);
    return s ? JSON.parse(s) : [];
  } catch (_) { return []; }
}
export function saveRecentSearch(item) {
  if (!item || !item.title) return;
  try {
    const list = getRecentSearches().filter(x => x.title !== item.title);
    list.unshift({
      type: item.type,
      title: item.title,
      sub: item.sub,
      badge: item.badge,
      icon: item.icon,
      name: item.name,
      countyCode: item.countyCode,
      road: item.road,
      dist: item.dist,
      st: item.st,
      line: item.line,
      lm: item.lm ? { id: item.lm.id, name: item.lm.name, county: item.lm.county } : null,
      school: item.school ? { id: item.school.id, name: item.school.name, county: item.school.county } : null,
      pr: item.pr ? { id: item.pr.id, name: item.pr.name } : null,
      addr: item.addr
    });
    localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 5)));
  } catch (_) {}
}
export function removeRecentSearch(idx) {
  try {
    const list = getRecentSearches();
    list.splice(idx, 1);
    localStorage.setItem(RECENT_KEY, JSON.stringify(list));
  } catch (_) {}
}
export function clearRecentSearches() {
  try {
    localStorage.removeItem(RECENT_KEY);
  } catch (_) {}
}

// ------------------------------------------------------------------ 即時自動補全與搜尋提示（Google Maps 風格）
export const sugState = { index: -1, list: [], timer: null };      // 目前的提示清單、鍵盤選到第幾個、輸入防抖計時器

export function highlightMatch(text, query) {
  if (!text) return "";
  if (!query) return esc(text);
  const qClean = (query || "").trim();
  if (!qClean) return esc(text);
  const tokens = L.normSearchQuery(qClean).split(/\s+/).filter(Boolean);
  if (!tokens.length) return esc(text);

  // 1:1 字元對齊標準化（臺/台與路段轉換），確保 mark 範圍索引與原文精確對應
  let tNorm = (text || "").replace(/臺/g, "台").toLowerCase();
  for (const [k, v] of Object.entries(L.SECTION_NORM || {})) {
    tNorm = tNorm.replaceAll(k, v);
  }

  const ranges = [];
  for (const tok of tokens) {
    if (!tok) continue;
    let pos = 0;
    while (pos < tNorm.length) {
      const idx = tNorm.indexOf(tok, pos);
      if (idx === -1) break;
      ranges.push([idx, idx + tok.length]);
      pos = idx + 1;
    }
  }

  if (!ranges.length) return esc(text);

  // 排序並合併重疊或相鄰的標註區間
  ranges.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  const merged = [ranges[0]];
  for (let i = 1; i < ranges.length; i++) {
    const prev = merged[merged.length - 1];
    const curr = ranges[i];
    if (curr[0] <= prev[1]) {
      prev[1] = Math.max(prev[1], curr[1]);
    } else {
      merged.push(curr);
    }
  }

  let html = "";
  let lastIdx = 0;
  for (const [s, e] of merged) {
    if (s > lastIdx) html += esc(text.slice(lastIdx, s));
    html += `<mark>${esc(text.slice(s, e))}</mark>`;
    lastIdx = e;
  }
  if (lastIdx < text.length) html += esc(text.slice(lastIdx));
  return html;
}

export function updateActiveSug() {
  const items = document.querySelectorAll("#search-sug .sug-item");
  items.forEach((el, i) => {
    if (i === sugState.index) {
      el.classList.add("active");
      el.scrollIntoView({ block: "nearest" });
    } else {
      el.classList.remove("active");
    }
  });
}

export function hideSuggestions() {
  const sug = $("#search-sug");
  if (sug) {
    sug.hidden = true;
    sug.innerHTML = "";
  }
  sugState.index = -1;
  sugState.list = [];
}

// 搜尋別名的縣市範圍：台南專版是 D；全台版在縣市裡是那個縣市，全台總覽是 "*"（通用名稱不套用）
const aliasCtx = () => D.tw ? (D.county ? D.county.code : "*") : "D";
export function renderSuggestions(query) {
  query = (query || "").trim();
  const sug = $("#search-sug");
  if (!sug) return;

  const data = {
    districts: D.districts || [],
    roadCatalog: D.roadCatalog || [],
    landmarks: D.landmarks || [],
    schools: D.schools || [],
    intel: D.intel || [],
    twCounties: D.tw ? D.tw.counties : [],
    lines: allLines()
  };

  if (!query) {
    const popular = L.popularLandmarks(data, { currentDistrict: S.current, cityName: L.CITY, limit: 8 });
    const recent = getRecentSearches();
    if (!popular.length && !recent.length) { hideSuggestions(); return; }
    sugState.list = [...recent, ...popular];
    sugState.index = -1;

    let recentHtml = "";
    if (recent.length) {
      recentHtml = `
        <div class="sug-section">
          <div class="sug-header-row">
            <div class="sug-header">🕒 最近搜尋</div>
            <button type="button" class="sug-clear-all" data-act="clear-recent" aria-label="全部清除">全部清除</button>
          </div>
          <ul class="sug-list" role="listbox">
            ${recent.map((item, idx) => `
              <li class="sug-item sug-item-recent" role="option" data-idx="${idx}">
                <span class="sug-icon" aria-hidden="true">${item.icon || "🕒"}</span>
                <div class="sug-main">
                  <div class="sug-title">${esc(item.title)}<span class="sug-badge">${item.badge || "最近"}</span></div>
                  <div class="sug-sub">${esc(item.sub || "")}</div>
                </div>
                <button type="button" class="sug-remove-btn" data-act="del-recent" data-del-idx="${idx}" aria-label="刪除此紀錄" title="刪除">✕</button>
              </li>
            `).join("")}
          </ul>
        </div>
      `;
    }

    const chipsHtml = L.LANDMARK_CATEGORIES.map(c => `
      <button type="button" class="sug-chip" data-kw="${esc(c.kw)}">
        <span aria-hidden="true">${c.icon}</span> ${esc(c.label)}
      </button>
    `).join("");

    sug.innerHTML = `
      ${recentHtml}
      <div class="sug-section">
        <div class="sug-header">📍 熱門生活地標捷徑</div>
        <div class="sug-chips">${chipsHtml}</div>
      </div>
      <div class="sug-section">
        <div class="sug-section-title">熱門推薦地標</div>
        <ul class="sug-list" role="listbox">
          ${popular.map((item, pIdx) => {
            const idx = recent.length + pIdx;
            return `
            <li class="sug-item" role="option" data-idx="${idx}">
              <span class="sug-icon" aria-hidden="true">${item.icon}</span>
              <div class="sug-main">
                <div class="sug-title">${esc(item.title)}<span class="sug-badge">${item.badge}</span></div>
                <div class="sug-sub">${esc(item.sub)}</div>
              </div>
            </li>
          `;}).join("")}
        </ul>
      </div>
    `;
    sug.hidden = false;
    return;
  }

  const items = L.quickSuggest(query, data, { currentDistrict: S.current, cityName: L.CITY, limit: 8, county: aliasCtx() });
  sugState.list = items;
  sugState.index = -1;
  if (!items.length) { hideSuggestions(); return; }
  sug.innerHTML = items.map((item, idx) => `
    <li class="sug-item" role="option" data-idx="${idx}">
      <span class="sug-icon" aria-hidden="true">${item.icon}</span>
      <div class="sug-main">
        <div class="sug-title">${highlightMatch(item.title, query)}<span class="sug-badge">${item.badge}</span></div>
        <div class="sug-sub">${highlightMatch(item.sub, query)}</div>
      </div>
    </li>
  `).join("");
  sug.hidden = false;
}

export async function selectSuggestion(item) {
  if (!item) return;
  saveRecentSearch(item);
  hideSuggestions();
  $("#q").value = item.title;
  $("#btn-clear").hidden = false;
  $("#q").blur();

  if (item.type === "other_county" && D.tw && item.countyCode) { await enterCounty(item.countyCode, true); return; }
  if (item.type === "other_county") {
    toast(`「${item.title}」非台南地區。目前本站為【台南房價專版】，暫未收錄該縣市實價行情。`);
    return;
  }
  if (!D.tw && item.type === "landmark" && (item.isOtherCounty || (item.lm && item.lm.county && item.lm.county !== "D"))) {
    const co = L.COUNTIES.find(x => x.code === (item.countyCode || (item.lm && item.lm.county)));
    const coName = co ? co.short : "其他縣市";
    toast(`「${item.title}」位於${coName}。目前本站為【台南房價專版】，暫未收錄該區實價行情。`);
    return;
  }
  if (!D.tw && item.type === "school" && item.school && item.school.county && item.school.county !== "D") {
    const co = L.COUNTIES.find(x => x.code === item.school.county);
    const coName = co ? co.short : "其他縣市";
    toast(`「${item.title}」位於${coName}。目前本站為【台南房價專版】，暫未收錄該區實價行情。`);
    return;
  }

  if (item.type === "district") {
    selectDistrict(item.name, true);
    toast(`已移到${item.name}`);
    sheet("peek");
  } else if (item.type === "tw_district") {
    if (item.countyCode && (!D.county || D.county.code !== item.countyCode)) {
      if (!(await enterCounty(item.countyCode, true))) return;
    }
    if (!D.dmap[item.town]) { toast(`${item.town}還沒有行政區資料。`); return; }
    selectDistrict(item.town, true);
    toast(`已移到${item.town}`);
    sheet("peek");
  } else if (item.type === "county") {
    enterCounty(item.countyCode, true);
    toast(`已前往${item.title}`);
    sheet("peek");
  } else if (item.type === "school") {
    pick(["school", item.school.id]);
    toast(`已定位學區：${item.title}`);
  } else if (item.type === "landmark") {
    pick(["landmark", item.lm.id]);
    toast(`已定位地標：${item.title}`);
  } else if (item.type === "project") {
    pick(["project", item.pr.id]);
    toast(`已定位建設：${item.title}`);
  } else if (item.type === "station") {
    await gotoStation(item.line, item.st);
  } else if (item.type === "road") {
    await showAddress({ district: item.dist, road: item.road, text: item.road });
  } else if (item.type === "address") {
    // 建議、最近搜尋和直接按 Enter 一律先確認縣市，切換後再用當地的行政區解析。
    const county = L.COUNTIES.find(c => c.code === item.countyCode);
    await search(item.addr?.text ? (county?.short || "") + item.addr.text : item.title);
  } else if (item.type === "sweets") {
    await searchSweets(item.sweet);
  }
}

// ------------------------------------------------------------------ 地址搜尋
// 輸入看起來像地址：有路、街、大道或門牌號碼
const looksAddr = t => /[路街]|大道|[0-9０-９]+\s*號/.test(t);
export async function search(text) {
  text = (text || "").trim();
  if (!text) return;
  hideSuggestions();
  const sw = L.parseSweetQuery(text, (D.districts || []).map(d => d.name));
  if (sw) { await searchSweets(sw); return "sweets"; }
  // 車站：有「站」字就先找站名（例如「善化車站」「善化火車站」「台南高鐵站」）；前面帶縣市的先拿掉
  if (/站/.test(text) && !looksAddr(text)) {
    const bare = L.splitCounty(text)[1] || text;
    const hits = L.findStations(bare, allLines());
    if (hits.length) { await gotoStation(hits[0].line.name, hits[0].st); return "station"; }
  }
  if (D.tw) {
    // 全台版：先判斷縣市；地址開頭有縣市就切過去，沒有就在目前的縣市找，首頁時再用鄉鎮名稱猜縣市
    let [c, rest] = looksAddr(text) ? L.addressCounty(text, D.tw.counties) : L.splitCounty(text);
    if (!c && isNation()) {
      // 只打鄉鎮名（「善化」「永康」）是要看那一區，不是同名的車站或地標；看起來像地址的也不要被地標搶走
      const nt = L.normTw(text), isTown = D.tw.counties.some(x => (x.town_names || []).some(t => { const n = L.normTw(t); return n === nt || n.replace(/[區鄉鎮市]$/, "") === nt; }));
      if (!isTown && !looksAddr(text)) {
        const lm = D.landmarks.find(l => text.length >= 2 && (l.name.includes(text) || text.includes(l.name)));
        if (lm) { pick(["landmark", lm.id]); return "landmark"; }
        const sc = (D.schools || []).find(s => text.length >= 2 && (s.name.includes(text) || text.includes(s.name)));
        if (sc) { pick(["school", sc.id]); return "school"; }
        const pr = D.intel.find(it => it.build && nt.length >= 2 && L.normTw(it.name).includes(nt));
        if (pr) { pick(["project", pr.id]); return "project"; }
      }
      const hits = D.tw.counties.filter(x => (x.town_names || []).some(t => text.startsWith(t) || L.normTw(text).startsWith(L.normTw(t))));
      if (hits.length === 1) c = hits[0];
      else {
        toast(hits.length ? `有好幾個縣市都有這個地名（${hits.map(x => x.short).join("、")}），請在前面加上縣市，例如「${hits[0].short}${text}」。`
          : "請在地址前面加上縣市，例如「台北市大安區信義路三段」。");
        return "none";
      }
      rest = text;
    }
    if (c) {
      if (!D.county || D.county.code !== c.code) { if (!(await enterCounty(c.code, false))) return "none"; }
      if (!rest) { selectDistrict(L.CITY); return "county"; }
      text = rest;
    }
  } else {
    // 台南單一專版：若輸入帶有其他縣市名稱（如「台中市」、「台中市政府」、「台北101」）
    const [c, rest] = L.splitCounty(text);
    if (c && c.code !== "D") {
      toast(`「${c.short}」非台南地區。目前本站為【台南房價專版】，暫未收錄${c.short}實價行情與圖資。`);
      return "other_county";
    }
  }

  // 只打區名（「善化」「善化區」）：直接到那一區，不要被「善化火車站」這類地標搶走
  {
    const names = D.districts.map(d => d.name), nt = L.normTw(text);
    const only = names.find(n => L.normTw(n) === nt || L.normTw(n).replace(/[區鄉鎮市]$/, "") === nt);
    if (only) {
      saveRecentSearch({ type: "district", title: only, name: only, icon: "📍", badge: "行政區", sub: `${D.county ? D.county.name : "台南市"} · 行政區` });
      selectDistrict(only); toast(`已移到${only}`); sheet("peek"); return "district";
    }
  }
  // 先以完整關鍵字尋找地標與學區（避免被 parseAddress 拆掉縣市名或路段名導致誤判為其他同名地點）
  // 看起來像地址（有路、街、門牌）時只認完整的地標名稱：「中華東路一段101號」不是台北101、「崇明路」不是崇明國中
  const normT = L.normTw(text), addr = looksAddr(text);
  const here = l => !D.county || (l.county || "D") === D.county.code;        // 同名地標先找目前縣市的
  const lmFind = f => D.landmarks.find(l => here(l) && f(l)) || D.landmarks.find(f);
  let lmHit = normT.length >= 2 ? (addr ? lmFind(l => L.normTw(l.name) === normT)
    : lmFind(l => L.normTw(l.name) === normT || L.normTw(l.name).startsWith(normT) || normT.startsWith(L.normTw(l.name)))) : null;
  if (!lmHit && !addr && normT.length >= 2) {
    lmHit = lmFind(l => L.normTw(l.name).includes(normT) || normT.includes(L.normTw(l.name)));
  }
  const ctx = aliasCtx();
  if (!lmHit && !addr) {
    for (const al of L.SEARCH_ALIASES) {
      const hit = D.landmarks.find(l => l.name.includes(al.target) || (l.note && l.note.includes(al.target)));
      if (hit && L.aliasMatch(al, normT, hit.county, ctx)) { lmHit = hit; break; }
    }
  }
  if (lmHit) {
    if (!D.tw && lmHit.county && lmHit.county !== "D") {
      const co = L.COUNTIES.find(x => x.code === lmHit.county);
      const coName = co ? co.short : "其他縣市";
      toast(`「${lmHit.name}」位於${coName}。目前本站為【台南房價專版】，暫未收錄該區實價行情。`);
      return "other_county";
    }
    pick(["landmark", lmHit.id]);
    toast(`已定位地標：${lmHit.name}`);
    return "landmark";
  }

  // 學區完整名稱比對
  let scHit = (D.schools || []).find(sc => normT.length >= 2 && (addr ? L.normTw(sc.name) === normT : (L.normTw(sc.name).includes(normT) || normT.includes(L.normTw(sc.name)))));
  if (!scHit && !addr) {
    for (const al of L.SEARCH_ALIASES) {
      const hit = (D.schools || []).find(x => x.name.includes(al.target));
      if (hit && L.aliasMatch(al, normT, hit.county, ctx)) { scHit = hit; break; }
    }
  }
  if (scHit) {
    if (!D.tw && scHit.county && scHit.county !== "D") {
      const co = L.COUNTIES.find(x => x.code === scHit.county);
      const coName = co ? co.short : "其他縣市";
      toast(`「${scHit.name}」位於${coName}。目前本站為【台南房價專版】，暫未收錄該區實價行情。`);
      return "other_county";
    }
    pick(["school", scHit.id]);
    toast(`已定位學區：${scHit.name}`);
    return "school";
  }

  // 重大建設完整名稱比對
  const prHit = addr ? null : D.intel.find(it => it.build && normT.length >= 2 && L.normTw(it.name).includes(normT));
  if (prHit) {
    pick(["project", prHit.id]);
    toast(`已定位建設：${prHit.name}`);
    return "project";
  }

  // 行政區與門牌地址比對
  const names = D.districts.map(d => d.name), q = L.parseAddress(text, names), s = q.text;
  const only = names.includes(s) ? s : names.includes(s + "區") ? s + "區" : null;
  if (only || (q.district && !q.road)) {
    selectDistrict(only || q.district); toast(`已移到${only || q.district}`); sheet("peek"); return "district";
  }
  if (!q.road) { toast("看不出這是哪一條路。請輸入像「善化區中山路123號」「大同路一段」這樣的地址或路名。"); return "none"; }
  if (!q.district) {
    if (!D.txs && D.txPromise) {
      const pending = D.txPromise, scope = S.current;
      await pending;
      if (pending !== D.txPromise || scope !== S.current) return "none";
    }
    if (!D.txs) {
      const catRoad = (D.roadCatalog || []).find(r => r.road === q.road);
      if (catRoad && catRoad.dists.length === 1) q.district = catRoad.dists[0];
      else { toast(D.txErr ? "成交資料載入失敗，請到「成交」分頁按「重試」。" : "成交資料還在載入，請稍候再試一次。"); return "none"; }
    } else {
      const found = [...new Set(D.txs.filter(x => x.road === q.road).map(x => x.dist))];
      let cand = found;
      if (found.length > 1 && q.lane != null) {
        const narrow = [...new Set(D.txs.filter(x => x.road === q.road && x.lane === q.lane).map(x => x.dist))];
        if (narrow.length === 1) cand = narrow;
      }
      if (cand.length === 1) q.district = cand[0];
      else {
        S.pendingAddr = q; S.roadKw = q.road;
        selectDistrict(L.CITY, false);
        S.pendingAddr = q;
        S.tab = "roads"; renderPanel(); sheet("half");
        toast(cand.length ? `有 ${cand.length} 個行政區都有「${q.road}」，請在下面挑一區。` : `沒有剛好叫「${q.road}」的路段，下面列出路名相近的。`);
        return "choose";
      }
    }
  }
  await showAddress(q);
  return "address";
}
export async function showAddress(q) {
  if (S.current !== q.district) selectDistrict(q.district, false);
  if (S.pin) { S.pin = null; refreshPins(); }
  S.addr = q; S.roadFilter = q.road; S.pendingAddr = null;
  view.select("road", q.road);
  S.tab = "tx"; renderPanel(); sheet("half");

  // 若尚未取得精確道路資料，先順暢將鏡頭飛往行政區中心，讓使用者感到完全零停頓
  const d = D.dmap && D.dmap[q.district];
  if (d && !roadsNow(q.district)) {
    view.flyTo(d.lat, d.lng, Math.max(view.zoom, ZOOM.district));
  }
  await pinAt(q, `${q.district} ${L.describe(q)}`, L.describe(q), true);
}
// 只保留最近一區，失敗不快取。下載網址只含行政區，門牌在本機比對。
let houseIndex = null;
let lodgingIndex = null;
function loadLodgingIndex() {
  if (!lodgingIndex) {
    lodgingIndex = getJSON("data/addresses/lodging.json.gz", 5000)
      .catch(() => { lodgingIndex = null; return null; });
  }
  return lodgingIndex;
}
function loadHouseIndex(code, district) {
  const path = "data/addresses/" + code + "/" + encodeURIComponent(L.normTw(district)) + ".json.gz";
  if (houseIndex?.path !== path) {
    const promise = getJSON(path, 12000)
      .catch(() => {
        if (houseIndex?.promise === promise) houseIndex = null;
        return null;
      });
    houseIndex = { path, promise };
  }
  return houseIndex.promise;
}

let pinSeq = 0;
export async function pinAt(q, what, label, isSearch) {
  const seq = ++pinSeq, cached = roadsNow(q.district), county = D.county, scope = S.current;
  const stale = () => seq !== pinSeq || county !== D.county || scope !== S.current || (isSearch && S.addr !== q);
  if (!cached) toast(`正在定位 ${what}...`);
  let pos = null;
  const code = county?.code || (!D.tw ? "D" : null);
  if (code && q.house && D.dmap[q.district]) {
    const index = await loadHouseIndex(code, q.district);
    if (stale()) return;
    pos = L.housePosition(index, q, code);
    if (!pos && (code === "G" || code === "Z")) {
      pos = L.lodgingPosition(await loadLodgingIndex(), q, code);
      if (stale()) return;
      if (!pos && code === "G") pos = L.yilanEstimate(index, q);
    }
  }
  const data = pos ? null : cached || await loadRoads(q.district);
  if (stale()) return;
  if (!pos && !data) {
    S.pin = null; refreshPins();
    const failed = D.roadsErr.has((D.county ? D.county.code + "/" : "") + q.district);
    toast(failed ? `${what}：道路位置暫時抓不到（網路或 OpenStreetMap 伺服器忙），稍後再試一次。` : `${what}：這一區還沒有道路位置資料，無法標在地圖上。`);
    return;
  }
  if (!pos) {
    pos = L.position(data, q);
    if (pos && q.num != null) pos.note = "概略位置・" + pos.note;
  }
  if (!pos) { S.pin = null; refreshPins(); toast(`${what}：OpenStreetMap 上找不到「${q.road}」的位置。`); return; }
  S.pin = { lat: pos.lat, lng: pos.lng, label, radius: pos.radius, note: pos.note, precision: pos.precision, isSearch, what };
  refreshPins();
  if (isSearch && S.tab === "tx") renderPanel();
  if (isSearch) refreshRoads();
  view.flyTo(pos.lat, pos.lng, Math.max(view.zoom, ZOOM.pin[pos.precision] || ZOOM.address));
  toast(`已標出 ${what}（${pos.note}）`);
}
