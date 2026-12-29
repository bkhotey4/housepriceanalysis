// 近期房價走勢（trend.html）：各縣市最近一季的中位價與成交件數，和上一季、去年同一季比較。
// 資料是 tools/build_long.py 產生的 data/tw/long.json（全台各縣市每月 [件數, 中位單價, 中位總價]），全部在裝置上計算。
import * as L from "./logic.js";

const NATION = "全台", LOW_N = 30, MIN_N = 10, SPARK_Q = 8;
const S = { cat: "all", metric: "u", lag: 4, sort: { key: "p4", dir: -1 }, sel: NATION };
let LB = null, IDX = null, ORDER = [];

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtPct = v => v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`;
const pctCls = v => v == null || Math.abs(v) < 0.05 ? "" : v > 0 ? "up" : "down";
const pctTd = (v, low) => `<td class="${low ? "low" : pctCls(v)}">${fmtPct(v)}</td>`;
const fmtV = v => v == null ? "—" : S.metric === "u" ? v.toFixed(1) : L.fmtNum(Math.round(v));
const UNIT = () => S.metric === "u" ? "萬/坪" : "萬";
const MNAME = () => S.metric === "u" ? "單價" : "總價";
const LAGNAME = () => S.lag === 1 ? "季增" : "年增";
const LAGLONG = () => S.lag === 1 ? "和上一季比" : "和去年同一季比";
const qLabel = k => { const n = +k.slice(5); return `${k.slice(0, 4)} 年第 ${n} 季（${n * 3 - 2}–${n * 3} 月）`; };
const qShort = k => `${k.slice(2, 4)}Q${k.slice(5)}`;

async function getJSON(path) {
  const r = await fetch(path, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${path}：HTTP ${r.status}`);
  return r.json();
}

async function load() {
  try {
    LB = await getJSON("data/tw/long.json");
  } catch (e) {
    $("#app").innerHTML = `<div class="card warn"><b>這一頁需要全台資料。</b><br>網站版（GitHub Pages）每次更新時會自動產生；
      在自己電腦上預覽請先執行 <code>python tools/export_tw.py --update</code> 和 <code>python tools/build_long.py</code>。<br>
      <span class="muted">（${esc(e.message)}）</span><br><a href="./">← 回到地圖</a></div>`;
    return;
  }
  IDX = await getJSON("data/tw/index.json").catch(() => null);
  const names = Object.keys(LB.data).filter(n => n !== NATION);
  const byIdx = IDX ? IDX.counties.map(c => c.short).filter(n => names.includes(n)) : [];
  ORDER = [...byIdx, ...names.filter(n => !byIdx.includes(n)).sort()];
  render();
}

// 目前選的房型下，每個縣市（加全台）的資料列
function rows() {
  const nat = L.longQuarters(LB, NATION, S.cat);
  const all = ORDER.map(n => [n, L.longQuarters(LB, n, S.cat)]);
  // 「本季」＝全台最新的完整季；全台沒有就用各縣市最新的
  const Q = nat.length ? nat[nat.length - 1].q : all.map(([, s]) => s.length ? s[s.length - 1].q : "").sort().pop();
  const mk = (name, s, i) => {
    const cur = s.find(p => p.q === Q) || null, a = L.longQuarterChange(s, Q, S.lag, MIN_N);
    return { name, i, s, cur, n: cur ? cur.n : 0, v: cur ? cur[S.metric] : null, low: !cur || cur.n < LOW_N,
             p: a ? a[S.metric] : null, nq: a ? a.n : null,
             q1: L.longQuarterChange(s, Q, 1, MIN_N), q4: L.longQuarterChange(s, Q, 4, MIN_N) };
  };
  return { Q, nation: mk(NATION, nat, -1), list: all.map(([n, s], i) => mk(n, s, i)).filter(r => r.s.length) };
}

function sparkline(s, Q) {
  const pts = s.filter(p => p.q <= Q).slice(-SPARK_Q), vals = pts.map(p => p[S.metric]).filter(v => v != null);
  if (vals.length < 2) return "";
  const w = 96, h = 26, lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const x = i => 3 + i * (w - 6) / Math.max(1, pts.length - 1), y = v => 3 + (hi - v) / span * (h - 6);
  const d = pts.map((p, i) => p[S.metric] == null ? null : `${x(i).toFixed(1)},${y(p[S.metric]).toFixed(1)}`).filter(Boolean).join(" ");
  const last = pts[pts.length - 1];
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline fill="none" stroke="var(--accent)" stroke-width="1.6" points="${d}"/>` +
    (last[S.metric] != null ? `<circle cx="${x(pts.length - 1)}" cy="${y(last[S.metric])}" r="2.6" fill="var(--accent)"/>` : "") + "</svg>";
}

// 價量四象限：橫軸件數變動、縱軸價格變動（件數太少的縣市不畫，避免一兩筆大案子把點甩到角落）
function scatter(R) {
  const pts = [R.nation, ...R.list].filter(r => !r.low && r.p != null && r.nq != null);
  const skipped = R.list.filter(r => !pts.includes(r)).map(r => r.name);
  if (pts.length < 3) return "<p class='muted'>這個房型件數足夠的縣市太少，畫不出價量圖。</p>";
  const W = 680, H = 380, ml = 52, mr = 16, mt = 14, mb = 44, w = W - ml - mr, h = H - mt - mb;
  const ext = (k, pad) => { const v = pts.map(r => r[k]); let lo = Math.min(0, ...v), hi = Math.max(0, ...v); const p = (hi - lo) * pad || 1; return [lo - p, hi + p]; };
  const [x0, x1] = ext("nq", 0.08), [y0, y1] = ext("p", 0.12);
  const X = v => ml + (v - x0) / (x1 - x0) * w, Y = v => mt + (y1 - v) / (y1 - y0) * h;
  const ticks = (a, b) => { const raw = (b - a) / 5, m = Math.pow(10, Math.floor(Math.log10(raw))), st = [1, 2, 5, 10].map(k => k * m).find(k => k >= raw); const out = []; for (let t = Math.ceil(a / st) * st; t <= b; t += st) out.push(+t.toFixed(6)); return out; };
  let g = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="各縣市${MNAME()}${LAGNAME()}與件數${LAGNAME()}散布圖">`;
  for (const t of ticks(y0, y1)) g += `<line x1="${ml}" x2="${W - mr}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--grid)"/><text x="${ml - 6}" y="${Y(t) + 4}" text-anchor="end">${t}%</text>`;
  for (const t of ticks(x0, x1)) g += `<line y1="${mt}" y2="${mt + h}" x1="${X(t)}" x2="${X(t)}" stroke="var(--grid)"/><text x="${X(t)}" y="${mt + h + 16}" text-anchor="middle">${t}%</text>`;
  g += `<line x1="${ml}" x2="${W - mr}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--muted)" stroke-width="1"/><line y1="${mt}" y2="${mt + h}" x1="${X(0)}" x2="${X(0)}" stroke="var(--muted)" stroke-width="1"/>`;
  const qd = [["價漲・量增", W - mr - 6, mt + 14, "end"], ["價漲・量縮", ml + 6, mt + 14, "start"], ["價跌・量縮", ml + 6, mt + h - 6, "start"], ["價跌・量增", W - mr - 6, mt + h - 6, "end"]];
  for (const [t, x, y, a] of qd) g += `<text x="${x}" y="${y}" text-anchor="${a}" style="font-size:12px;font-weight:600">${t}</text>`;
  g += `<text x="${ml + w / 2}" y="${H - 6}" text-anchor="middle">成交件數 ${LAGNAME()}（${LAGLONG()}）→</text>`;
  g += `<text transform="translate(13 ${mt + h / 2}) rotate(-90)" text-anchor="middle">中位${MNAME()} ${LAGNAME()} →</text>`;
  // 名稱標籤：越偏離原點的越優先，和已放的標籤重疊就不標（滑過去一樣看得到）
  const placed = pts.map(r => [X(r.nq) - 6, Y(r.p) - 6, 12, 12]), label = [];      // 先把每個點佔的位置放進去，標籤不要蓋到別的點
  for (const r of [...pts].sort((a, b) => (b.name === NATION) - (a.name === NATION) || (Math.abs(b.p) / (y1 - y0) + Math.abs(b.nq) / (x1 - x0)) - (Math.abs(a.p) / (y1 - y0) + Math.abs(a.nq) / (x1 - x0)))) {
    const tw = r.name.length * 12 + 2, cx = X(r.nq), cy = Y(r.p);
    const hit = (bx, by) => placed.some(b => bx < b[0] + b[2] && b[0] < bx + tw && by < b[1] + b[3] && b[1] < by + 14);
    // 右、左、上、下依序試，找不到不重疊的位置就不標
    const spot = [[cx + 8, cy - 7], [cx - 8 - tw, cy - 7], [cx - tw / 2, cy - 23], [cx - tw / 2, cy + 9]]
      .find(([bx, by]) => bx >= ml && bx + tw <= W - mr && by >= mt && by + 14 <= mt + h && !hit(bx, by));
    if (!spot) continue;
    placed.push([spot[0], spot[1], tw, 14]);
    label.push(`<text x="${spot[0] + tw / 2}" y="${spot[1] + 11}" text-anchor="middle" style="fill:var(--ink)${r.name === NATION ? ";font-weight:700" : ""}">${esc(r.name)}</text>`);
  }
  for (const r of [...pts.slice(1), pts[0]]) {        // 全台最後畫，疊在最上面
    const nat = r.name === NATION;
    g += `<g class="pt" data-name="${esc(r.name)}" tabindex="0"><circle cx="${X(r.nq)}" cy="${Y(r.p)}" r="13" fill="transparent"/>` +
      `<circle cx="${X(r.nq)}" cy="${Y(r.p)}" r="${nat ? 7 : 5}" fill="${nat ? "var(--ink)" : "var(--dot)"}" stroke="var(--surface)" stroke-width="2"/></g>`;
  }
  g += label.join("") + "</svg>";
  return `<div class="chart" id="scatter">${g}<div class="tip" hidden></div></div>` +
    `<p class="muted">每個點是一個縣市（深色大點是全台）；滑過或點一下看數字。${skipped.length ? `本季件數少於 ${LOW_N} 件、不畫進圖裡：${esc(skipped.join("、"))}。` : ""}</p>`;
}

function summary(R) {
  const n = R.nation, ok = R.list.filter(r => !r.low && r.p != null), out = [];
  if (n.cur) out.push(`全台中位${MNAME()}（各縣市加權） <b>${fmtV(n.v)} ${UNIT()}</b>，和上一季比 <span class="${pctCls(n.q1 && n.q1[S.metric])}">${fmtPct(n.q1 && n.q1[S.metric])}</span>、和去年同一季比 <span class="${pctCls(n.q4 && n.q4[S.metric])}">${fmtPct(n.q4 && n.q4[S.metric])}</span>；成交 ${L.fmtNum(n.n)} 件，和去年同一季比 <span class="${pctCls(n.q4 && n.q4.n)}">${fmtPct(n.q4 && n.q4.n)}</span>。`);
  if (ok.length) {
    const up = ok.filter(r => r.p > 0).length, dn = ok.filter(r => r.p < 0).length;
    out.push(`件數足夠的 ${ok.length} 個縣市中，${MNAME()}${LAGNAME()}為正的有 ${up} 個、為負的有 ${dn} 個。`);
    const byP = [...ok].sort((a, b) => b.p - a.p), top = byP.slice(0, 3), bot = byP.slice(-3).reverse();
    out.push(`${LAGNAME()}最多：${top.map(r => `${esc(r.name)} <span class="${pctCls(r.p)}">${fmtPct(r.p)}</span>`).join("、")}；最少：${bot.map(r => `${esc(r.name)} <span class="${pctCls(r.p)}">${fmtPct(r.p)}</span>`).join("、")}。`);
    const okN = R.list.filter(r => !r.low && r.nq != null).sort((a, b) => b.nq - a.nq);
    if (okN.length >= 2) out.push(`成交件數${LAGNAME()}最多是 ${esc(okN[0].name)}（${fmtPct(okN[0].nq)}），最少是 ${esc(okN[okN.length - 1].name)}（${fmtPct(okN[okN.length - 1].nq)}）。`);
  }
  return `<ul class="summary">${out.map(s => `<li>${s}</li>`).join("")}</ul>`;
}

function table(R) {
  const { key, dir } = S.sort;
  const val = r => key === "name" ? r.i : r[key];
  const list = [...R.list].sort((a, b) => {
    const va = val(a), vb = val(b);
    if (va == null && vb == null) return a.i - b.i;
    if (va == null) return 1; if (vb == null) return -1;
    return key === "name" ? (va - vb) * -dir : (va - vb) * dir;
  });
  const th = (k, t) => `<th${S.sort.key === k ? ` aria-sort="${(k === "name" ? -S.sort.dir : S.sort.dir) > 0 ? "ascending" : "descending"}"` : ""}><button type="button" data-sort="${k}">${t}</button></th>`;
  const tr = r => `<tr data-name="${esc(r.name)}" class="${r.name === NATION ? "nation" : ""}${r.name === S.sel ? " sel" : ""}">` +
    `<td>${esc(r.name)}${r.low && r.cur ? `<span class="tag">件數少</span>` : ""}</td><td class="spark">${sparkline(r.s, R.Q)}</td>` +
    `<td>${fmtV(r.v)}</td>${pctTd(r.q1 && r.q1[S.metric], r.low)}${pctTd(r.q4 && r.q4[S.metric], r.low)}` +
    `<td>${r.cur ? L.fmtNum(r.n) : "—"}</td>${pctTd(r.q1 && r.q1.n, r.low)}${pctTd(r.q4 && r.q4.n, r.low)}</tr>`;
  return `<div class="tablewrap"><table><thead><tr>${th("name", "縣市")}<th class="spark">近 ${SPARK_Q} 季</th>${th("v", `中位${MNAME()}`)}` +
    `${th("p1", `${MNAME()}季增`)}${th("p4", `${MNAME()}年增`)}${th("n", "件數")}${th("n1", "件數季增")}${th("n4", "件數年增")}</tr></thead>` +
    `<tbody>${tr(R.nation)}${list.map(tr).join("")}</tbody></table></div>`;
}

function detail(R) {
  const r = S.sel === NATION ? R.nation : R.list.find(x => x.name === S.sel) || R.nation;
  const s = r.s.filter(p => p.q <= R.Q).slice(-SPARK_Q).reverse();
  const rowsH = s.map(p => {
    const a = L.longQuarterChange(r.s, p.q, 1, MIN_N), b = L.longQuarterChange(r.s, p.q, 4, MIN_N), low = p.n < LOW_N;
    return `<tr><td>${qShort(p.q)}</td><td>${p.u == null ? "—" : p.u.toFixed(1)}</td><td>${p.t == null ? "—" : L.fmtNum(Math.round(p.t))}</td><td>${L.fmtNum(p.n)}</td>` +
      `${pctTd(a && a[S.metric], low)}${pctTd(b && b[S.metric], low)}${pctTd(b && b.n, low)}</tr>`;
  }).join("");
  return `<h2>${esc(r.name)}：最近 ${s.length} 季</h2><div class="tablewrap"><table><thead><tr><th>季</th><th>中位單價（萬/坪）</th><th>中位總價（萬）</th><th>件數</th>` +
    `<th>${MNAME()}季增</th><th>${MNAME()}年增</th><th>件數年增</th></tr></thead><tbody>${rowsH}</tbody></table></div>` +
    `<p class="muted">點上面表格的其他縣市可以換。</p>`;
}

function render() {
  const R = rows();
  // 排序鍵：p1/p4/n1/n4＝單價（或總價）、件數的季增／年增
  for (const r of [R.nation, ...R.list]) { r.p1 = r.q1 && r.q1[S.metric]; r.p4 = r.q4 && r.q4[S.metric]; r.n1 = r.q1 && r.q1.n; r.n4 = r.q4 && r.q4.n; }
  if (!R.Q) { $("#app").innerHTML = `<div class="card warn">這個房型沒有足夠的資料。</div>`; return; }
  const last = LB.months[LB.months.length - 1], nextQ = L.qBack(R.Q, -1);
  const seg = (k, opts) => `<span class="seg" role="group">${opts.map(([v, t]) => `<button type="button" data-${k}="${v}" aria-pressed="${String(S[k]) === String(v)}">${t}</button>`).join("")}</span>`;
  const kpi = (k, v, u, n) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}<small> ${u}</small></div><div class="n">${n}</div></div>`;
  const n = R.nation;
  $("#app").innerHTML = `
  <section class="card">
    <h2>${qLabel(R.Q)}：各縣市房價與成交量</h2>
    <p class="muted">${esc(IDX ? IDX.describe : "")}${IDX ? "｜" : ""}成交資料到齊到 ${esc(last)}；${qShort(nextQ)} 要等該季三個月都到齊後才會出現。</p>
    <div class="controls noprint">
      <label>房型 ${seg("cat", L.CATS)}</label>
      <label>看 ${seg("metric", [["u", "單價"], ["t", "總價"]])}</label>
      <label>比較 ${seg("lag", [[4, "去年同季"], [1, "上一季"]])}</label>
    </div>
    <div class="kpis">
      ${kpi(`全台中位${MNAME()}（各縣市加權）`, fmtV(n.v), UNIT(), `${L.CAT_LABEL[S.cat]}｜<span title="各縣市中位數依成交件數加權平均，台北市比重高會把數字拉高；地圖頁的全台中位數是全台合在一起算，所以會比較低">和地圖頁算法不同 ⓘ</span>`)}
      ${kpi(`${MNAME()}季增`, `<span class="${pctCls(n.p1)}">${fmtPct(n.p1)}</span>`, "", `和 ${n.q1 ? qShort(n.q1.from) : "—"} 比`)}
      ${kpi(`${MNAME()}年增`, `<span class="${pctCls(n.p4)}">${fmtPct(n.p4)}</span>`, "", `和 ${n.q4 ? qShort(n.q4.from) : "—"} 比`)}
      ${kpi("成交件數", L.fmtNum(n.n), "件", `季增 <span class="${pctCls(n.n1)}">${fmtPct(n.n1)}</span>｜年增 <span class="${pctCls(n.n4)}">${fmtPct(n.n4)}</span>`)}
    </div>
    ${summary(R)}
  </section>
  <section class="card">
    <h2>價量變化（${LAGLONG()}）</h2>
    ${scatter(R)}
  </section>
  <section class="card">
    <h2>各縣市一覽</h2>
    <p class="muted noprint">點欄位標題排序；點一列看那個縣市最近 ${SPARK_Q} 季。紅色是上升、藍色是下降。</p>
    ${table(R)}
  </section>
  <section class="card" id="detail">${detail(R)}</section>
  <section class="card">
    <h2>怎麼算的</h2>
    <ul class="notes muted">
      <li>資料：內政部實價登錄開放資料（買賣；預售屋另外一類），排除親友交易、持分、店面辦公室等特殊交易，跟地圖頁的統計同一套規則。</li>
      <li>「季」是依<b>交易日期</b>分的日曆季（1–3 月是第 1 季），不是實價登錄公布的季別。只列三個月都已到齊的季。</li>
      <li>每季的中位單價、總價是三個月各自的中位數依件數加權平均，是近似值，不是整季合在一起重算的中位數（和地圖頁「近 5 年走勢」同一個算法）。全台是各縣市中位數依成交量加權，台北市房價高、件數又多，會把數字拉高，所以會比地圖頁的「全台中位單價」（全台所有成交合在一起取中位數）高一成多；兩個數字都對，只是算法不同，看漲跌時以同一頁的數字互相比較。</li>
      <li>單價、總價的漲跌只在兩季都至少 ${MIN_N} 件時才算；本季少於 ${LOW_N} 件的縣市標「件數少」、數字用灰色，也不畫進價量圖，一兩筆大案子就可能讓中位數跳很多。</li>
      <li>預設和「去年同一季」比，避開季節差異（例如第 1 季有農曆年，件數本來就少）。</li>
      <li>中位價變動也會受當季賣的是哪些房子影響（例如新案集中交屋、蛋黃區或蛋白區比例變了），不完全等於同一間房子漲跌。僅供參考，不構成投資或購屋建議。</li>
    </ul>
  </section>`;
  wire(R);
}

function wire(R) {
  document.querySelectorAll("[data-cat],[data-metric],[data-lag]").forEach(b => b.addEventListener("click", () => {
    if (b.dataset.cat) S.cat = b.dataset.cat;
    if (b.dataset.metric) S.metric = b.dataset.metric;
    if (b.dataset.lag) S.lag = +b.dataset.lag;
    render();
  }));
  document.querySelectorAll("th [data-sort]").forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.sort;
    S.sort = S.sort.key === k ? { key: k, dir: -S.sort.dir } : { key: k, dir: -1 };
    render();
  }));
  document.querySelectorAll("tbody tr[data-name]").forEach(tr => tr.addEventListener("click", () => {
    if (!tr.closest("#detail")) { S.sel = tr.dataset.name; render(); $("#detail").scrollIntoView({ behavior: "smooth", block: "nearest" }); }
  }));
  const box = $("#scatter"), tip = box && box.querySelector(".tip");
  if (!box) return;
  const all = new Map([R.nation, ...R.list].map(r => [r.name, r]));
  const show = (g, ev) => {
    const r = all.get(g.dataset.name); if (!r) return;
    tip.innerHTML = `<b>${esc(r.name)}</b><br>中位${MNAME()} ${fmtV(r.v)} ${UNIT()}（${LAGNAME()} <span class="${pctCls(r.p)}">${fmtPct(r.p)}</span>）<br>件數 ${L.fmtNum(r.n)}（${LAGNAME()} <span class="${pctCls(r.nq)}">${fmtPct(r.nq)}</span>）`;
    tip.hidden = false;
    const bb = box.getBoundingClientRect(), c = g.querySelector("circle:last-child").getBoundingClientRect();
    const x = c.left - bb.left + box.scrollLeft + c.width / 2, y = c.top - bb.top;
    tip.style.left = Math.max(box.scrollLeft, Math.min(box.scrollLeft + bb.width - tip.offsetWidth, x - tip.offsetWidth / 2)) + "px";
    tip.style.top = Math.max(0, y - tip.offsetHeight - 8) + "px";
  };
  box.querySelectorAll(".pt").forEach(g => {
    g.addEventListener("mouseenter", e => show(g, e)); g.addEventListener("focus", e => show(g, e)); g.addEventListener("click", e => show(g, e));
    g.addEventListener("mouseleave", () => { tip.hidden = true; }); g.addEventListener("blur", () => { tip.hidden = true; });
  });
}

if (!document.documentElement.dataset.redirecting) load();
