// 房貸試算、交屋前現金、租金行情、買房還是租房（從 main.js 拆出來；共用的狀態與小工具從 main.js 匯入）
import * as L from "./logic.js";
import { $, D, S, esc } from "./main.js";

// ---- 房貸試算：總價預設帶入這一區的中位總價，其他條件記在這台裝置
// 利率、年限用 getter：data/loan.json 載入後（L.setLoanTerms）才會是最新的參考值
export const LOAN_DEFAULT = { price: "", down: 20, get rate() { return L.NORMAL_LOAN.rate; }, get years() { return L.NORMAL_LOAN.years; }, grace: 0, youth: false, youthKind: "general", auto: true };
// auto：利率、年限、寬限期跟著程式裡的參考條件（政策或利率調整時自動更新）；使用者自己改過這三欄就不再自動帶入
export function loanState() {
  const st = Object.assign({}, LOAN_DEFAULT, S.settings.loan || {});
  // 只自動帶利率、年限、寬限期；自備款是使用者自己填的（按方案按鈕時才會換成該方案的成數），不然改了自備款也沒有作用
  if (st.auto) { const p = presetTerms(st.preset || (st.youth ? "youth" : "normal")); Object.assign(st, { rate: p.rate, years: p.years, grace: p.grace }); }
  return st;
}
export function presetTerms(key) {
  const y = L.YOUTH_LOAN, n = L.NORMAL_LOAN, cr = L.LOAN_RULES.credit;
  const isYouth = key === true || key === "youth";
  if (isYouth) {
    return { rate: y.rate, years: y.years, grace: y.grace, down: 20, youth: true, preset: "youth" };
  }
  if (key === "second") {
    const ltv = cr && cr.second_ltv != null ? cr.second_ltv : 70;
    return { rate: n.rate, years: n.years, grace: 0, down: Math.max(0, 100 - ltv), youth: false, preset: "second" };
  }
  if (key === "third") {
    const ltv = cr && cr.third_ltv != null ? cr.third_ltv : 30;
    return { rate: n.rate, years: n.years, grace: 0, down: Math.max(0, 100 - ltv), youth: false, preset: "third" };
  }
  // 一般首購不一定有寬限期：預設 0（月付才不會看起來偏低），需要的人自己在「寬限期」欄填
  return { rate: n.rate, years: n.years, grace: 0, down: 20, youth: false, preset: "normal" };
}
// 新青安原方案過了期限：按鈕與說明都標「原方案」，提醒續辦條件以官方公告為準
export function youthNote() {
  const p = L.YOUTH_POLICY;
  return L.youthExpired() ? `<p class="note">${p.name}原方案的申請期限已在 ${p.until} 截止（政府的利息補貼也只到這天）。續辦方案的額度、利率與資格，請以財政部與承辦銀行的最新公告為準；` +
    `這裡的「${p.name}」仍是用原方案的條件（利率 ${L.YOUTH_LOAN.rate}%、上限 ${L.fmtNum(L.YOUTH_LOAN.cap)} 萬、${L.YOUTH_LOAN.years} 年、寬限期 ${L.YOUTH_LOAN.grace} 年）試算，僅供比較。</p>` : "";
}
// 「前 3 年 1.775%，之後逐年調升到 2.275%」；每段數字來自 data/loan.json
const youthStepText = () => {
  const s = L.YOUTH_LOAN.steps;
  return s.length ? `利率前 ${s[0].from_year - 1} 年 ${L.YOUTH_LOAN.rate}%，之後逐年調升，第 ${s[s.length - 1].from_year} 年起 ${s[s.length - 1].rate}%（試算已計入）；` : "";
};
export const youthLabel = () => L.youthExpired() ? `${L.YOUTH_POLICY.name}（原方案）` : L.YOUTH_POLICY.name;
// 依目前的條件試算；選了「新青安」時，超過額度（一般 1,000 萬、新婚 1,200 萬、育兒 1,500 萬）的部分用一般房貸的利率與年限另外算
const youthCap = st => L.youthCapFor(st.youthKind);
// hike：升息試算用，所有利率（含新青安各段、超過額度的一般房貸）一起加幾個百分點
function loanCalc(st, price, hike = 0) {
  if (!price) return null;
  const rate = +st.rate + hike;
  if (st.youth) return L.mortgageCapped(price, +st.down, rate, +st.years, +st.grace, youthCap(st), LOAN_DEFAULT.rate + hike, LOAN_DEFAULT.years, L.youthSteps(rate));
  return L.mortgage(price, +st.down, rate, +st.years, +st.grace);
}
// ---- 升息試算：利率比現在高半碼、1 碼、2 碼、4 碼時，月付與總利息各多多少（1 碼＝0.25 個百分點）
const RATE_HIKES = [[0.125, "半碼"], [0.25, "1 碼"], [0.5, "2 碼"], [1, "4 碼"]];
function hikeTable(st, price, base) {
  const yuan = v => Math.round(v).toLocaleString("zh-TW"), fmtWan = v => L.fmtNum(Math.round(v));
  const rateText = h => `${+(+st.rate + h).toFixed(3)}%${st.youth && L.YOUTH_LOAN.steps.length ? " 起" : ""}`;
  // 差額用顯示出來的整數相減，才不會和表上的數字差 1
  const cell = (v, b, fmt) => `<td class="r">${fmt(v)}${v === b ? "" : `<div class="up">+${fmt(Math.round(v) - Math.round(b))}</div>`}</td>`;
  const row = (name, h, m) => `<tr><td>${name}<div class="muted">${rateText(h)}</div></td>` +
    (base.graceMonthly ? cell(m.graceMonthly, base.graceMonthly, yuan) : "") + cell(m.monthly, base.monthly, yuan) + cell(m.totalInterest, base.totalInterest, fmtWan) + `</tr>`;
  const rows = RATE_HIKES.map(([h, name]) => ({ h, name, m: loanCalc(st, price, h) }));
  const two = rows.find(r => r.h === 0.5).m, more = Math.round(two.monthly) - Math.round(base.monthly);
  return `<h4>升息試算：利率再升，每月多繳多少</h4>` +
    `<p>利率升 2 碼（0.5 個百分點）時，${base.graceMonthly ? "寬限期結束後" : ""}每月多繳 <b class="up">${yuan(more)}</b> 元、一年多 ${yuan(more * 12)} 元，家庭月收入約需 ${yuan(two.income)} 元。</p>` +
    `<table class="list loan-hike"><thead><tr><th>利率</th>${base.graceMonthly ? `<th class="r">寬限期月付</th>` : ""}<th class="r">${base.graceMonthly ? "攤還期月付" : "月付"}</th><th class="r">總利息（萬）</th></tr></thead><tbody>` +
    row("目前", 0, base) + rows.map(r => row(`升${r.name.replace(/^\d/, " $&")}`, r.h, r.m)).join("") + `</tbody></table>` +
    `<p class="muted">假設從第一個月起就用升息後的利率繳到期滿；1 碼是 0.25 個百分點。已經在繳一般房貸的人，總價填剩餘本金、自備款填 0、年利率填現在的利率、年限填剩餘年數，就能看自己的月付會多多少。</p>`;
}
export function loanResult(median) {
  const st = loanState(), price = +st.price || median;
  const m = loanCalc(st, price);
  if (!m) return `<p class="muted">輸入總價就能試算。</p>`;
  const yuan = v => Math.round(v).toLocaleString("zh-TW");
  let h = `<div class="summary">總價 ${L.fmtNum(price)} 萬：自備款 ${L.fmtNum(Math.round(m.down))} 萬、貸款 ${L.fmtNum(Math.round(m.loan))} 萬` +
    (m.rest ? `（其中 ${L.fmtNum(Math.round(m.rest))} 萬超過新青安額度 ${L.fmtNum(youthCap(st))} 萬，以一般房貸 ${LOAN_DEFAULT.rate}%、${LOAN_DEFAULT.years} 年試算）` : "") + `<br>` +
    (m.graceMonthly ? `寬限期每月只繳利息 <b>${yuan(m.graceMonthly)}</b> 元起，之後` : "") + `每月約繳 <b>${yuan(m.monthly)}</b> 元` +
    (m.firstMonthly && Math.round(m.firstMonthly) !== Math.round(m.monthly) ? `（利率調升前約 ${yuan(m.firstMonthly)} 元）` : "") + `<br>` +
    `總利息約 ${L.fmtNum(Math.round(m.totalInterest))} 萬｜月付控制在收入三分之一，家庭月收入約需 ${yuan(m.income)} 元</div>`;
  // 和另一種方案並排：選一般房貸時比新青安，選新青安時比一般房貸
  const y = L.YOUTH_LOAN, other = st.youth ? { ...st, ...LOAN_DEFAULT, price: st.price, down: st.down, youth: false }
    : { ...st, rate: y.rate, years: y.years, grace: y.grace, youth: true };
  const o = loanCalc(other, price);
  if (o) {
    const [a, b] = st.youth ? [o, m] : [m, o], col = (x, k) => x[k] ? yuan(x[k]) : "—";
    const diff = Math.round(b.totalInterest - a.totalInterest);
    h += `<table class="list loan-cmp"><thead><tr><th></th><th class="r">一般房貸<div class="muted">${st.youth ? `${LOAN_DEFAULT.rate}%・${LOAN_DEFAULT.years} 年` : `${+st.rate}%・${+st.years} 年`}</div></th>` +
      `<th class="r">${youthLabel()}<div class="muted">${st.youth ? `${+st.rate}%・${+st.years} 年` : `${y.rate}%・${y.years} 年`}</div></th></tr></thead><tbody>` +
      `<tr><td>寬限期月付</td><td class="r">${col(a, "graceMonthly")}</td><td class="r">${col(b, "graceMonthly")}</td></tr>` +
      `<tr><td>攤還期月付</td><td class="r">${yuan(a.monthly)}</td><td class="r">${yuan(b.monthly)}</td></tr>` +
      `<tr><td>總利息（萬）</td><td class="r">${L.fmtNum(Math.round(a.totalInterest))}</td><td class="r">${L.fmtNum(Math.round(b.totalInterest))}</td></tr></tbody></table>` +
      `<p class="muted">新青安${diff > 0 ? `年限較長、加上寬限期，總利息反而多約 ${L.fmtNum(diff)} 萬` : `總利息少約 ${L.fmtNum(-diff)} 萬`}；寬限期結束後月付會明顯變高，要先確認那時繳得起。</p>`;
  }
  return h + hikeTable(st, price, m) + loanRuleNotes(st, price);
}
// 貸款成數：loan.json 存的是百分比（70 → 7 成）
const ltvText = v => v % 10 === 0 ? `${v / 10} 成` : `${v}%`;
const pct = ltvText;
// 房價超過新青安上限、名下已有房子（央行信用管制）的提醒；數字來自 data/loan.json，沒有查證到就不顯示
function loanRuleNotes(st, price) {
  let h = "";
  const cap = D.county ? L.youthPriceCap(D.county.code) : null;      // 全台首頁沒有特定縣市：不拿台南的上限來比
  if (st.youth && cap && price > cap)
    h += `<p class="note">總價 ${L.fmtNum(price)} 萬超過${youthLabel()}的房價上限（這個縣市 ${L.fmtNum(cap)} 萬），可能不能申請，請改用一般房貸試算。</p>`;
  const cr = L.LOAN_RULES.credit;
  if (cr) {
    h += `<p class="muted">名下已經有房子再買：央行選擇性信用管制規定第二戶最多貸 ${pct(cr.second_ltv)}${cr.second_grace === false ? "、沒有寬限期" : ""}` +
      `${cr.third_ltv != null ? `；第三戶以上最多 ${pct(cr.third_ltv)}` : ""}${cr.checked ? `（${esc(cr.checked)} 查證）` : ""}。${cr.note ? esc(cr.note) : ""}</p>`;
  }
  return h;
}
export function loanSection(median) {
  const st = loanState(), num = (k, label, step, unit, ph) =>
    `<label class="loan-f"><span>${label}</span><input type="number" inputmode="decimal" step="${step}" data-loan="${k}" value="${esc(String(st[k]))}"${ph ? ` placeholder="${esc(ph)}"` : ""}><small>${unit}</small></label>`;
  const cr = L.LOAN_RULES.credit;
  const curPreset = st.preset || (st.youth ? "youth" : "normal");
  const preset = (k, label) => `<button type="button" class="btn small${curPreset === k ? " primary" : ""}" data-act="loan-preset" data-preset="${k}" aria-pressed="${curPreset === k}">${label}</button>`;
  const secondLtv = cr && cr.second_ltv != null ? cr.second_ltv : 70;
  const thirdLtv = cr && cr.third_ltv != null ? cr.third_ltv : 30;

  let policyNotice = "";
  if (curPreset === "second") {
    policyNotice = `<p class="note">已套用央行選擇性信用管制「名下已有房屋（第 2 戶）」限制：最高貸款 ${ltvText(secondLtv)}（自備款 ${100 - secondLtv}%）${cr && cr.second_grace === false ? "、無寬限期" : ""}。</p>`;
  } else if (curPreset === "third") {
    policyNotice = `<p class="note">已套用央行信用管制「第 3 戶以上或高價住宅」限制：最高貸款 ${ltvText(thirdLtv)}（自備款 ${100 - thirdLtv}%）、無寬限期。</p>`;
  } else if (st.youth) {
    // 額度依身分不同：選了就照那個額度算，超過的部分用一般房貸
    const kind = L.YOUTH_KINDS.some(([k]) => k === st.youthKind) ? st.youthKind : "general";
    policyNotice = `<div class="row loan-kind"><label class="loan-f"><span>身分</span><select data-loan="youthKind" aria-label="新青安申請身分">` +
      L.YOUTH_KINDS.map(([k, label]) => `<option value="${k}"${k === kind ? " selected" : ""}>${label}（額度 ${L.fmtNum(L.youthCapFor(k))} 萬）</option>`).join("") +
      `</select></label></div>` + youthNote();
  }

  return `<h3>房貸試算</h3><div class="row loan-presets">${preset("normal", "首購一般")}${preset("youth", youthLabel())}${preset("second", `第2戶(${ltvText(secondLtv)})`)}${preset("third", `第3戶(${ltvText(thirdLtv)})`)}</div>` + policyNotice +
    `<div class="loan">${num("price", "總價", 10, "萬", median ? String(Math.round(median)) : "")}${num("down", "自備款", 5, "%")}` +
    `${num("rate", "年利率", 0.05, "%")}${num("years", "年限", 5, "年")}${num("grace", "寬限期", 1, "年")}</div>` +
    `<div id="loan-out">${loanResult(median)}</div><p class="muted">本息平均攤還的估算，總價空白就用這一區的中位總價。${youthLabel()}：貸款額度一般 ${L.fmtNum(L.YOUTH_LOAN.cap)} 萬、新婚家庭 ${L.fmtNum(L.youthCapFor("newlywed"))} 萬、育有未成年子女 ${L.fmtNum(L.youthCapFor("kids"))} 萬，最長 ${L.YOUTH_LOAN.years} 年、寬限期最長 ${L.YOUTH_LOAN.grace} 年，限名下無自有住宅者${L.YOUTH_POLICY.note ? `（${esc(L.YOUTH_POLICY.note)}）` : ""}；${youthStepText()}` +
    `利率是參考值（${L.YOUTH_POLICY.checked} 整理，一般房貸 ${L.NORMAL_LOAN.rate}%、${L.YOUTH_POLICY.name} ${L.YOUTH_LOAN.rate}%），會隨央行與銀行調整。` +
    `實際利率、成數、寬限期與申請資格以承辦銀行公告為準，這不是貸款建議。</p>`;
}
// ---- 交屋前要準備的現金：自備款＋買方稅費（契稅、印花稅、規費、代書、仲介…）
export const loanPrice = median => +loanState().price || median;
export function costState() { return Object.assign({}, L.COST_DEFAULT, S.settings.cost || {}); }
const wan = v => v >= 100 ? L.fmtNum(v) : v >= 10 ? v.toFixed(1) : v.toFixed(2).replace(/0$/, "");
export function costResult(median) {
  const st = loanState(), price = loanPrice(median), c = price ? L.purchaseCosts(price, +st.down, costState()) : null;
  if (!c) return `<p class="muted">輸入總價就能試算。</p>`;
  const m = loanCalc(st, price);
  const reserve = m ? Math.max(m.monthly, m.graceMonthly || 0) * 6 / 10000 : 0;
  let h = `<table class="list cost"><tbody>` + c.items.filter(([k, , v]) => v > 0 || k === "agent")
    .map(([k, label, v, note]) => `<tr${k === "down" ? ' class="strong"' : ""}><td>${esc(label)}<div class="muted">${esc(note)}</div></td><td class="r">${wan(v)} 萬</td></tr>`).join("") +
    `<tr class="total"><td>合計（交屋前要準備）</td><td class="r">${L.fmtNum(c.total)} 萬</td></tr></tbody></table>`;
  h += `<div class="summary">頭期款以外的稅費與雜支約 <b>${wan(c.fees)} 萬</b>（總價的 ${(c.fees / price * 100).toFixed(1)}%）` +
    (reserve ? `<br>另外建議預留 6 個月房貸約 ${wan(reserve)} 萬，以免收入中斷時繳不出來` : "") + `</div>`;
  if (c.estimated) h += `<p class="muted">房屋評定現值、土地公告現值沒填，暫用總價的 ${L.COST_RATIO.house * 100}%、${L.COST_RATIO.land * 100}% 粗估（新大樓通常更低、老透天的土地比例更高）；實際數字看賣方的房屋稅單、地價稅單，或請代書查。${L.LOAN_RULES.taxChecked ? `（比例 ${L.LOAN_RULES.taxChecked} 查證）` : ""}</p>`;
  return h;
}
export function costSection(median) {
  const st = costState(), num = (k, label, step, unit, ph) =>
    `<label class="loan-f"><span>${label}</span><input type="number" inputmode="decimal" step="${step}" data-cost="${k}" value="${esc(String(st[k]))}"${ph ? ` placeholder="${esc(ph)}"` : ""}><small>${unit}</small></label>`;
  const price = loanPrice(median);
  return `<details class="more" data-det="costOpen"${S.settings.costOpen ? " open" : ""}><summary>交屋前要準備多少現金</summary>` +
    `<div class="loan">${num("hv", "房屋現值", 1, "萬", price ? "約 " + Math.round(price * L.COST_RATIO.house) : "")}${num("lv", "土地現值", 1, "萬", price ? "約 " + Math.round(price * L.COST_RATIO.land) : "")}` +
    `${num("agent", "仲介費", 0.5, "%")}${num("reno", "裝潢搬家", 10, "萬")}</div><div id="cost-out">${costResult(median)}</div>` +
    `<p class="muted">總價、自備款比例沿用上面的房貸試算。稅率依現行法規（契稅 6%、印花稅與登記規費 0.1%、抵押權設定規費 0.1%）；房屋稅、地價稅依交屋日分算，不在這裡。這是估算，不是稅務建議。</p></details>`;
}

// ---- 租金行情：實價登錄租賃（近一年），加上毛租金報酬率
export function rentYield(name, cat) {
  const rc = L.rentCell(D.rent, name, cat), su = D.book.best(name, cat, "u").value;
  return rc && rc.n >= 5 ? L.grossYield(rc.unit, su) : null;
}
export function rentSection(name) {
  if (!D.tw) return "";
  const rb = D.rent;
  let h = `<h3>租金行情</h3>`;
  if (!rb) return h + `<p class="muted">這個縣市的租金資料還在準備中（每次自動更新會補上）。</p>`;
  const cell = rb.data[name];
  if (!cell) return h + `<p class="muted">近一年沒有這一區的租賃登錄。</p>`;
  const rows = L.RENT_ROOMS.map(([k, label]) => [label + (k === "s" ? "" : "（整層）"), cell.rooms && cell.rooms[k]])
    .concat([["透天（整棟）", cell.house]]).filter(([, v]) => v && v[0]);
  h += `<table class="list"><thead><tr><th>類型</th><th class="r">件</th><th class="r">月租中位</th><th class="r">每坪月租</th><th class="r">坪數</th></tr></thead><tbody>` +
    rows.map(([k, v]) => `<tr${v[0] < L.RENT_MIN_N ? ' class="low"' : ""}><td>${esc(k)}</td><td class="r">${v[0]}</td><td class="r">${L.fmtNum(v[1])}</td><td class="r">${L.fmtNum(v[2])}</td><td class="r">${v[3] == null ? "—" : v[3].toFixed(0)}</td></tr>`).join("") + `</tbody></table>`;
  const bits = [];
  for (const [cat, label] of [["apt", "大樓／華廈"], ["house", "透天"]]) {
    const y = rentYield(name, cat), rc = L.rentCell(rb, name, cat);
    if (y != null) bits.push(`${label}：每坪月租 ${L.fmtNum(rc.unit)} 元，毛租金報酬率約 <b>${y.toFixed(1)}%</b>`);
  }
  if (cell.chg != null) bits.push(`每坪月租比前一年${cell.chg >= 0 ? "漲" : "跌"} ${Math.abs(cell.chg).toFixed(1)}%`);
  if (bits.length) h += `<div class="summary">${bits.join("<br>")}</div>`;
  h += `<p class="muted">內政部實價登錄租賃資料，${esc(rb.window[0])}～${esc(rb.window[1])}，灰字不到 ${L.RENT_MIN_N} 件。租賃登錄多來自代管、包租業者，房東自己出租的登錄較少，行情可能偏高。毛租金報酬率＝每坪月租 × 12 ÷ 每坪中位房價，未扣稅費、空租期與管理維修。</p>`;
  return h;
}

// ---- 買房還是租房：同一間房子，N 年後兩邊的資產
export function rvbState() { return Object.assign({ rent: "" }, L.RVB_DEFAULT, S.settings.rvb || {}); }
export function rvbDefaultRent(name, median) {
  const price = loanPrice(median), y = rentYield(name, S.cat === "house" ? "house" : "apt") ?? rentYield(name, "apt");
  return price && y ? Math.round(price * 10000 * y / 100 / 12 / 100) * 100 : null;
}
function rvbSVG(years) {
  const W = 360, H = 150, l = 44, r = 10, t = 10, b = 22, vals = years.flatMap(p => [p.buy, p.rent]);
  let lo = Math.min(0, ...vals), hi = Math.max(...vals); if (hi <= lo) hi = lo + 1;
  const x = i => l + (W - l - r) * (i + 1) / years.length, y = v => t + (hi - v) / (hi - lo) * (H - t - b);
  let s = `<svg class="trend" viewBox="0 0 ${W} ${H}" role="img" aria-label="買房與租房的資產比較">`;
  for (const f of [0, 0.5, 1]) { const v = hi - (hi - lo) * f; s += `<line x1="${l}" x2="${W - r}" y1="${y(v)}" y2="${y(v)}" stroke="#eceff2"/><text x="${l - 5}" y="${y(v) + 4}" font-size="10" text-anchor="end" fill="#5b6168">${L.fmtNum(v)}</text>`; }
  for (const [k, c] of [["buy", "#e3542c"], ["rent", "#2a78d6"]])
    s += `<polyline fill="none" stroke="${c}" stroke-width="2.2" points="${years.map((p, i) => `${x(i)},${y(p[k])}`).join(" ")}"/>`;
  years.forEach((p, i) => { if ((i + 1) % 5 === 0 || i === 0) s += `<text x="${x(i)}" y="${H - 6}" font-size="10" text-anchor="middle" fill="#5b6168">${p.y}年</text>`; });
  return s + `</svg><p class="muted"><span style="color:#e3542c">━</span> 買房的資產　<span style="color:#2a78d6">━</span> 租房的資產（萬）</p>`;
}
export function rvbResult(name, median) {
  const st = loanState(), rv = rvbState(), price = loanPrice(median);
  const rent = +rv.rent || rvbDefaultRent(name, median);
  if (!price) return `<p class="muted">輸入總價就能比較。</p>`;
  if (!rent) return `<p class="muted">這一區沒有足夠的租金資料，請自己填同樣房子的月租。</p>`;
  const c = L.purchaseCosts(price, +st.down, costState());
  const cap = st.youth ? { cap: youthCap(st), restRate: LOAN_DEFAULT.rate, restYears: LOAN_DEFAULT.years, steps: L.youthSteps(+st.rate) } : {};
  const res = L.rentVsBuy({ price, down: +st.down, rate: +st.rate, loanYears: +st.years, grace: +st.grace, rent, cash: c.total, ...cap,
    years: +rv.years, g: +rv.g, rg: +rv.rg, inv: +rv.inv, hold: +rv.hold, sell: +rv.sell });
  if (!res) return `<p class="muted">條件不完整。</p>`;
  const e = res.end, diff = e.buy - e.rent, yuan = v => Math.round(v).toLocaleString("zh-TW");
  let h = `<div class="summary">一開始兩邊都有 ${L.fmtNum(res.cash0)} 萬現金：買方付頭期與稅費，租方拿去投資。<br>` +
    `每月：房貸 ${yuan(res.monthly)} 元＋持有成本 vs 房租 ${yuan(rent)} 元（每年調 ${rv.rg}%）<br>` +
    `<b>${rv.years} 年後：買房約 ${L.fmtNum(e.buy)} 萬、租房約 ${L.fmtNum(e.rent)} 萬</b>（${diff >= 0 ? "買房多" : "租房多"} ${L.fmtNum(Math.abs(diff))} 萬）<br>` +
    (res.breakeven != null ? `住滿約 <b>${res.breakeven} 年</b>以後，買房開始比租房划算` : `${rv.years} 年內租房都比較划算（假設條件下）`) + `</div>`;
  return h + rvbSVG(res.years);
}
export function rvbSection(name, median) {
  const st = rvbState(), def = rvbDefaultRent(name, median), num = (k, label, step, unit, ph) =>
    `<label class="loan-f"><span>${label}</span><input type="number" inputmode="decimal" step="${step}" data-rvb="${k}" value="${esc(String(st[k]))}"${ph ? ` placeholder="${esc(ph)}"` : ""}><small>${unit}</small></label>`;
  return `<details class="more" data-det="rvbOpen"${S.settings.rvbOpen ? " open" : ""}><summary>買房還是租房比較划算</summary>` +
    `<div class="loan">${num("rent", "月租", 500, "元", def ? String(def) : "")}${num("years", "比較", 1, "年")}${num("g", "房價年漲", 0.5, "%")}` +
    `${num("rg", "租金年漲", 0.5, "%")}${num("inv", "投資報酬", 0.5, "%")}</div><div id="rvb-out">${rvbResult(name, median)}</div>` +
    `<p class="muted">月租空白時用這一區的毛租金報酬率推算同總價房子的租金。房貸條件沿用上面的試算；持有成本（房屋稅、地價稅、管理費、修繕）以每年房價 ${L.RVB_DEFAULT.hold}% 估，賣屋時扣 ${L.RVB_DEFAULT.sell}% 仲介與稅費，未計房地合一稅；名下已有其他房屋者房屋稅率較高，持有成本要自己調高。結果對「房價年漲」與「投資報酬」很敏感，請多試幾組；這不是投資建議。</p></details>`;
}
// 上班地點選單：依縣市分組，目前看的縣市排最前面

// ---- 賣屋／換屋試算：賣掉現在的房子能拿回多少，接到「交屋前要準備多少現金」，算出換屋要補多少
export function sellState() { return Object.assign({}, L.SELL_DEFAULT, S.settings.sell || {}); }
export function sellResult(median) {
  const st = sellState(), r = L.sellHouse(st);
  if (!r) return `<p class="muted">填入舊房子預計賣多少，就能試算。</p>`;
  const row = (label, v, note, cls) => `<tr${cls ? ` class="${cls}"` : ""}><td>${esc(label)}${note ? `<div class="muted">${esc(note)}</div>` : ""}</td><td class="r">${v}</td></tr>`;
  const w = v => `${v < 0 ? "−" : ""}${wan(Math.abs(v))} 萬`;
  let h = `<table class="list cost"><tbody>` + row("賣價", w(r.sell), "", "strong") +
    row("還清剩餘房貸", "−" + w(r.loan), "", "") +
    row("仲介服務費（賣方）", "−" + w(r.agent), `賣價 ${+(r.agent / r.sell * 100).toFixed(2)}%（行情約 2～4%，可議價）`) +
    row("代書、塗銷抵押、雜費", "−" + w(r.fees), "") +
    row("房地合一稅（或舊制所得稅）", "−" + w(r.tax), r.rule + (r.taxable != null ? `；課稅所得約 ${wan(r.taxable)} 萬` : "")) +
    row("土地增值稅", r.missingLandTax ? "未填" : "−" + w(r.landTax), "依公告土地現值的漲幅計算；自用住宅（一生一次）稅率 10%，請代書或地方稅務局試算") +
    `<tr class="total"><td>賣掉後實際拿回</td><td class="r">${w(r.net)}</td></tr></tbody></table>`;
  // 換屋：接到交屋前現金
  const lst = loanState(), price = loanPrice(median), c = price ? L.purchaseCosts(price, +lst.down, costState()) : null;
  if (c) {
    const gap = r.net - c.total, refund = st.self ? L.rebuyRefund(r.tax, r.sell, price) : 0;
    h += `<div class="summary">換到總價 ${L.fmtNum(price)} 萬的房子（自備 ${+lst.down}%），交屋前要準備 ${L.fmtNum(c.total)} 萬：<br>` +
      (gap >= 0 ? `賣舊屋拿回的錢付完還<b>多出約 ${wan(gap)} 萬</b>` : `賣舊屋拿回的錢還<b>不夠約 ${wan(-gap)} 萬</b>，要另外準備`) +
      (refund > 0 ? `<br>如果 2 年內重購並自住，房地合一稅可申請「重購退稅」約 ${wan(refund)} 萬（新屋價格低於舊屋時按比例退）` : "") + `</div>`;
  }
  if (r.missingLandTax) h += `<p class="muted">土地增值稅沒填，上面「拿回」的金額會偏高。老房子、土地持分大的透天，土增稅可能是幾十萬以上。</p>`;
  return h;
}
export function sellSection(median) {
  const st = sellState(), num = (k, label, step, unit, ph) =>
    `<label class="loan-f"><span>${label}</span><input type="number" inputmode="decimal" step="${step}" data-sell="${k}" value="${esc(String(st[k]))}"${ph ? ` placeholder="${esc(ph)}"` : ""}><small>${unit}</small></label>`;
  return `<details class="more" data-det="sellOpen"${S.settings.sellOpen ? " open" : ""}><summary>賣屋／換屋試算</summary>` +
    `<p class="muted">要賣掉現在的房子再買這一區的房子嗎？填入舊房子的資料，算出賣掉能拿回多少、換屋要補多少。新房子的總價與自備款沿用上面的房貸試算。</p>` +
    `<div class="loan">${num("sell", "預計賣價", 10, "萬")}${num("buy", "當初買價", 10, "萬")}${num("bought", "買進年份", 1, "西元", "例 2018")}${num("years", "持有", 1, "年")}` +
    `${num("loan", "剩餘房貸", 10, "萬", "0")}${num("agent", "仲介費", 0.5, "%")}${num("landTax", "土增稅", 1, "萬", "請代書試算")}${num("landInc", "土地漲價", 10, "萬", "可空白")}</div>` +
    `<label class="row" style="gap:6px;font-size:14px"><input type="checkbox" data-sell="self"${st.self ? " checked" : ""}> 自住：本人、配偶或未成年子女設籍並住滿 6 年，期間沒有出租或營業</label>` +
    `<div class="loan" id="sell-old"${L.sellIsOld(st) ? "" : " hidden"}>${num("oldHouseVal", "房屋現值", 1, "萬", "看房屋稅單")}${num("oldStd", "所得標準", 1, "%")}${num("oldRate", "綜所稅率", 1, "%")}</div>` +
    `<div id="sell-out">${sellResult(median)}</div>` +
    `<p class="muted">房地合一稅 2.0（2021 年 7 月起）：持有 2 年內 45%、2～5 年 35%、5～10 年 20%、超過 10 年 15%；自住滿 6 年 400 萬以下免稅、超過 10%。費用沒有單據時按賣價 3%（最多 30 萬）計。2015 年底前買的適用舊制。這是粗估，實際以國稅局核定為準，不是稅務建議。</p></details>`;
}
