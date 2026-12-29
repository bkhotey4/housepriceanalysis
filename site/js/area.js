// 追蹤的區：每月摘要（「看屋」分頁最上面）。追蹤行政區或整個縣市，每個月資料到齊後看那個月的單價、總價、件數，
// 和上個月、去年同月、近 3 個月和去年同期比，另列近 30 天的新消息。清單只存在這台裝置（S.settings.areas）。
import * as L from "./logic.js";
import { D, S, areaBook, esc, isNation, logError, renderPanel, saveStore, toast } from "./main.js";
import { cmpCode } from "./compare.js";

export const AREA_MAX = 10;
const NEWS_DAYS = 30, NEWS_MAX = 3;
const keyOf = a => a.code + "|" + a.name;
// 清單可能來自匯入的備份檔：只收認得的格式（code 會拿去組檔案路徑）、不重複、最多 AREA_MAX 個
export function cleanAreas(list) {
  const seen = new Set();
  return (Array.isArray(list) ? list : []).filter(a => a && typeof a.name === "string" && a.name && /^[A-Z]$/.test(a.code) && !seen.has(keyOf(a)) && seen.add(keyOf(a)))
    .slice(0, AREA_MAX).map(a => ({ code: a.code, name: a.name, county: String(a.county || "") }));
}
export const areaList = () => cleanAreas(S.settings.areas);
// 目前看的地方：行政區或整個縣市；全台總覽沒有單一縣市可以追蹤
function areaHere() {
  if (isNation()) return null;
  return { code: cmpCode(), name: S.current, county: D.county ? D.county.short : L.CITY };
}
const latestYm = () => (D.tw ? D.tw.complete_through : D.book && D.book.complete_through) || "";
export function areaButton() {
  const a = areaHere();
  if (!a) return "";
  const on = areaList().some(x => keyOf(x) === keyOf(a));
  return `<button class="btn small${on ? " primary" : ""}" data-act="area-toggle" aria-pressed="${on}">${on ? `✓ 追蹤中（按一下取消）` : `⭐ 追蹤${esc(a.name)}`}</button>`;
}
export function areaToggle() {
  const a = areaHere(), list = areaList();
  if (!a) return;
  if (list.some(x => keyOf(x) === keyOf(a))) { areaRemove(keyOf(a)); return; }
  if (list.length >= AREA_MAX) { toast(`最多追蹤 ${AREA_MAX} 個區，先到「看屋」分頁取消不看的。`); return; }
  if (!list.length) S.settings.areaSeen = latestYm();       // 剛開始追蹤：現在這個月不算「新」
  S.settings.areas = [...list, a]; saveStore();
  toast(`已追蹤${a.name}：每個月的摘要在「看屋」分頁`);
}
export function areaRemove(key) {
  const a = areaList().find(x => keyOf(x) === key);
  if (!a) return;
  S.settings.areas = areaList().filter(x => keyOf(x) !== key); saveStore();
  toast(`已取消追蹤${a.name}`);
}
// 有新的月份到齊、還沒看過：「看屋」分頁的紅點加 1
export const areaNew = () => areaList().length > 0 && latestYm() > (S.settings.areaSeen || "");

// ---- 資料：各縣市的每月統計，看到才下載
const BOOKS = new Map();          // 代碼 → 每月統計｜"loading"｜"error"
export function areaRetry() { for (const [k, v] of BOOKS) if (v === "error") BOOKS.delete(k); renderPanel(); }
function bookOf(code) {
  if (!D.tw) return code === "D" ? D.book : null;
  if (!D.tw.counties.some(c => c.code === code && c.has_data)) return null;
  if (!BOOKS.has(code)) {
    BOOKS.set(code, "loading");
    areaBook(code).then(b => BOOKS.set(code, b), e => { BOOKS.set(code, "error"); logError("載入追蹤區的每月統計", e, true); })
      .then(() => { if (S.tab === "watch") renderPanel(); });
  }
  return BOOKS.get(code);
}
const ymText = ym => `${+ym.slice(0, 4)} 年 ${+ym.slice(5)} 月`;
const pctText = v => v == null ? "—" : `${v > 0.05 ? "+" : v < -0.05 ? "−" : ""}${Math.abs(v).toFixed(1)}%`;
const pctCell = v => `<td class="r${v == null || Math.abs(v) < 0.05 ? "" : v > 0 ? " up" : " down"}">${pctText(v)}</td>`;

function newsOf(a) {
  const since = new Date(Date.now() - NEWS_DAYS * 864e5).toLocaleDateString("sv-SE");
  return L.areaNews([...(D.intel || []), ...((D.openings && D.openings.items) || [])], a.code, a.name === a.county ? "" : a.name, since);
}
// 一句話結論：用近 3 個月和去年同期比，單月的中位數會因為剛好賣了哪幾間而跳動
function verdict(g) {
  const q = g.q3, say = (v, up, down, flat) => v == null ? null : Math.abs(v) < 2 ? flat : `${v > 0 ? up : down} ${Math.abs(v).toFixed(1)}%`;
  const p = q && say(q.u, "漲", "跌", "持平"), n = q && say(q.n, "多", "少", "差不多");
  if (!p && !n) return "件數太少或資料不滿一年，不和去年同期比。";
  return `近 3 個月和去年同期比：${[p && `單價${p}`, n && `成交件數${n}`].filter(Boolean).join("，")}。`;
}
function card(a, ym) {
  const b = bookOf(a.code), where = a.name === a.county ? "整個縣市" : a.county;
  let h = `<div class="area-card" data-area="${esc(keyOf(a))}"><div class="area-head"><button type="button" class="linklike" data-area-go="${esc(keyOf(a))}">${esc(a.name)}</button><span class="muted">${esc(where)}</span>` +
    `<button type="button" class="btn small" data-area-del="${esc(keyOf(a))}" aria-label="取消追蹤${esc(a.name)}">取消追蹤</button></div>`;
  if (b === "loading") return h + `<p class="muted">載入中…</p></div>`;
  if (b === "error") return h + `<p class="note">載入失敗。<button class="btn small" data-act="area-retry">重試</button></p></div>`;
  const g = b && L.areaDigest(b, a.name, S.cat, ym);
  if (!g) h += `<p class="muted">${b && L.areaMonths(b).slice(-1)[0] < ym ? `這個縣市的資料只到齊到 ${ymText(L.areaMonths(b).slice(-1)[0])}。` : `${ymText(ym)}沒有這個房型的成交。`}</p>`;
  else {
    const row = (t, v, k) => `<tr><td>${t}</td><td class="r"><b>${v}</b></td>${pctCell(g.mom && g.mom[k])}${pctCell(g.yoy && g.yoy[k])}${pctCell(g.q3 && g.q3[k])}</tr>`;
    h += `<div class="summary">${verdict(g)}</div><table class="list area-tbl"><thead><tr><th></th><th class="r">${+ym.slice(5)} 月</th><th class="r">比上月</th><th class="r">比去年<br>同月</th><th class="r">近 3 個月<br>比去年同期</th></tr></thead><tbody>` +
      row("單價（萬/坪）", g.u == null ? "—" : g.u.toFixed(1), "u") + row("總價（萬）", L.fmtNum(g.t), "t") + row("成交件數", L.fmtNum(g.n), "n") + `</tbody></table>` +
      (g.n < L.AREA_MIN_N ? `<p class="muted">這個月只有 ${g.n} 件，中位價容易被一兩筆成交拉動。</p>` : "");
  }
  const news = newsOf(a);
  const ul = xs => `<ul>${xs.map(x => `<li>${/^https?:\/\//i.test(x.url) ? `<a target="_blank" rel="noopener noreferrer" href="${esc(x.url)}">${esc(x.name)}</a>` : esc(x.name)} <span class="muted">${esc(x.date.slice(5).replace("-", "/"))}</span></li>`).join("")}</ul>`;
  if (news.length) h += `<div class="area-news"><b>近 ${NEWS_DAYS} 天的新消息</b>${ul(news.slice(0, NEWS_MAX))}` +
    (news.length > NEWS_MAX ? `<details><summary>再看 ${news.length - NEWS_MAX} 則</summary>${ul(news.slice(NEWS_MAX))}</details>` : "") + `</div>`;
  return h + `</div>`;
}
// 可以選的月份：近 12 個月，最新的是全台資料到齊的月份
function monthPick() {
  const end = latestYm(), ms = end ? Array.from({ length: 12 }, (_, i) => L.ymBack(end, i)) : [];
  return { ms, ym: ms.includes(S.areaYm) ? S.areaYm : ms[0] };
}
export function areaSection() {
  const list = areaList();
  if (!list.length) return `<p class="muted">想每個月看固定幾個區的變化：到「概況」按「⭐ 追蹤」，這裡就會列出每月摘要（單價、總價、件數和新消息）。</p>`;
  const { ms, ym } = monthPick();
  if (!ym) return "";
  if (areaNew()) { S.areaFresh = ms[0]; S.settings.areaSeen = ms[0]; saveStore(); }
  return `<details class="more" data-det="areaOpen"${S.settings.areaOpen === false ? "" : " open"}><summary>追蹤的區：每月摘要（${list.length}）${S.areaFresh === ms[0] ? ` <span class="pill new">${+ms[0].slice(5)} 月新到齊</span>` : ""}</summary>` +
    `<div class="row"><select id="area-ym" aria-label="月份">${ms.map(m => `<option value="${m}"${m === ym ? " selected" : ""}>${ymText(m)}</option>`).join("")}</select>` +
    `<span class="muted">房型：${esc(L.CAT_LABEL[S.cat])}</span><button class="btn small" data-act="area-copy">複製摘要</button></div>` +
    list.map(a => card(a, ym)).join("") +
    `<p class="muted">成交後約 3 個月才登錄齊，所以只列到 ${ymText(ms[0])}；更近的月份件數還不完整，不拿來比。價格是中位數，近 3 個月是每月中位數依件數加權（近似值）。任一邊不到 ${L.AREA_MIN_N} 件就不算漲跌（顯示「—」）。</p></details>`;
}
export function areaText() {
  const { ym } = monthPick();
  const lines = [`${ymText(ym)}房價摘要（${L.CAT_LABEL[S.cat]}）`];
  for (const a of areaList()) {
    const b = bookOf(a.code), g = b && typeof b === "object" ? L.areaDigest(b, a.name, S.cat, ym) : null;
    lines.push("", `【${a.name === a.county ? a.name : a.county + a.name}】`);
    if (!g) { lines.push("這個月沒有資料"); continue; }
    lines.push(`單價 ${g.u == null ? "—" : g.u.toFixed(1)} 萬/坪、總價 ${L.fmtNum(g.t)} 萬、成交 ${L.fmtNum(g.n)} 件`, verdict(g));
    for (const x of newsOf(a).slice(0, NEWS_MAX)) lines.push(`・${x.name}（${x.date.slice(5).replace("-", "/")}）`);
  }
  return lines.join("\n");
}
export const areaByKey = key => areaList().find(a => keyOf(a) === key) || null;
