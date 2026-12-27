// 依條件找房：用既有縣市資料做俯視比較。只有按「在 3D 看成交」才把條件帶到行情分頁。
import * as L from "./logic.js";
import { $, D, S, enterCounty, esc, isNation, minsTo, modeName } from "./main.js";

const fmt = L.fmtNum;
const options = pairs => pairs.map(([k, name]) => `<option value="${esc(k)}">${esc(name)}</option>`).join("");
const pressed = (el, yes) => el.setAttribute("aria-pressed", String(yes));
const cells = values => values.map(v => `<span>${v}</span>`).join("");
const bar = share => `<i class="find-track"><i style="width:${100 * share}%"></i></i>`;
const groupName = name => name === "其他" ? "未辨識路段" : name;

function rentStats(names, tenant, unit) {
  function cell(name) {
    const data = D.rent?.data[name]?.rooms?.[tenant];
    const n = data?.[0] || 0;
    return { n, value: n >= L.RENT_MIN_N ? data[unit] : null };
  }
  return { zones: new Map(names.map(name => [name, cell(name)])), total: cell(L.CITY) };
}

export function bindFinder({ load, retry, inspect }) {
  const dialog = $("#finder"), field = $("#find-geo"), picker = $("#find-zone");
  const county = $("#find-county"), price = $("#find-budget"), slider = $("#find-range");
  const start = $("#find-start"), work = $("#find-work"), status = $("#find-status");
  const results = $("#find-results"), list = $("#find-rank");
  const office = $("#find-office"), limit = $("#find-time"), picks = $("#find-picks");
  const controls = $(".find-controls"), more = $("#find-more");
  const defaultBudget = +price.defaultValue;
  const boundaries = new Map();
  let places = [];
  let code, names, map, stats, selected, road, generation = 0, page = 0, roadPage = 0;
  let renting = false, listing = false, floor = 0, ceiling = 1, budget = defaultBudget;
  const cat = () => $("#find-cat").value;
  const filters = () => ({ budget, size: $("#find-size").value, rm: $("#find-rm").value,
    ev: $("#find-ev").checked, period: $("#find-period").value });
  const rentUnit = () => +$("#find-unit").value;
  const label = v => v == null ? "—" : renting ? fmt(v) : (100 * v).toFixed(1) + "%";
  const measure = v => v == null ? "樣本不足" : label(v) + (renting ? (rentUnit() === 1 ? " 元/月" : " 元/坪/月") : "");
  const color = v => v == null ? "var(--find-missing)" :
    `color-mix(in srgb, var(--find-high) ${100 * (v - floor) / (ceiling - floor)}%, var(--find-low))`;

  $("#find-cat").innerHTML = options(L.CATS.map(([k, v]) => [k, k === "all" ? "全部成屋" : v]));
  $("#find-size").innerHTML = options(L.SALE_SIZES);
  $("#find-tenant").innerHTML = options(L.RENT_ROOMS);
  $("#find-tenant").value = "2";

  // 全台首頁只讀彙總，使用者挑了縣市才載入該縣市逐筆檔和區界。
  function chooseCounty() {
    work.hidden = true;
    start.hidden = false;
    county.hidden = true;
    start.innerHTML = '<h3>想在哪裡找房？</h3>' +
      [...new Set(D.tw.counties.map(c => c.region))].map(region => {
        const buttons = D.tw.counties.filter(c => c.region === region).map(c =>
          `<button data-county="${esc(c.code)}" ${c.has_data ? "" : "disabled"}>${esc(c.short)}</button>`).join("");
        return `<div class="find-region"><b>${esc(region)}</b><div>${buttons}</div></div>`;
      }).join("");
  }

  async function showCounty(next) {
    const seq = ++generation;
    start.hidden = false; work.hidden = true; county.hidden = !D.tw;
    county.value = next;
    county.disabled = true;
    start.innerHTML = '<p class="empty" role="status">載入縣市行情…</p>';
    if (D.tw && next !== D.county?.code) {
      const ok = await enterCounty(next);
      if (!dialog.open || seq !== generation) return;
      if (!ok) {
        county.disabled = false;
        start.innerHTML = `<p class="empty">縣市資料載入失敗。<button data-county="${esc(next)}">重試</button></p>`;
        return;
      }
    }
    if (seq !== generation || !dialog.open) return;
    county.disabled = false;
    const changed = code !== next;
    code = next;
    names = D.districts.map(d => d.name);
    if (changed) {
      places = (Array.isArray(D.workplaces) ? D.workplaces : []).filter(w => (w.county || "D") === next);
      office.innerHTML = options([["", "依通勤時間篩選前三名"], ...places.map((w, i) => [i, w.name])]);
      $(".find-commute").hidden = !places.length;
      limit.hidden = true;
    }
    selected = names.includes(S.current) ? S.current : changed ? null : selected;
    picker.innerHTML = options(names.map(n => [n, n]));
    map = boundaries.get(code);
    start.hidden = true; work.hidden = false;
    $("#find-work [data-find-mode=rent]").hidden = !D.tw;
    render();
    if (!map) {
      load(`data/boundaries/${code}.json`, 12000).then(data => {
        boundaries.set(next, data);
        if (seq !== generation || !dialog.open) return;
        // 使用成交檔的區名（例：霧臺鄉）對照圖資，保留沒有成交的區域。
        map = data;
        if (stats) { showPicks(); drawMap(); }
      }).catch(() => {
        if (seq !== generation || !dialog.open) return;
        map = null;
        if (stats) { showPicks(); drawMap(); }
      });
    }
    if (!D.txs) {
      await D.txPromise;
      if (dialog.open && seq === generation && !renting) render();
    }
  }

  function toggleFilters() {
    const expanded = controls.classList.toggle("expanded");
    more.setAttribute("aria-expanded", String(expanded));
    more.textContent = expanded ? "收合條件" : "更多條件";
  }

  function summarizeFilters() {
    more.hidden = renting;
    if (renting) return;
    const labels = [...$("#find-filters").querySelectorAll("select")]
      .filter(el => el.selectedIndex > 0).map(el => el.selectedOptions[0].text);
    if ($("#find-ev").checked) labels.push("有電梯");
    $("#find-active").hidden = !labels.length;
    $("#find-active").textContent = labels.join(" · ");
  }

  // 直接用地圖的統計結果。通勤只影響前三名，不改變行政區分母或帶入 3D 的篩選。
  function showPicks() {
    picks.hidden = renting || listing || !map || !stats;
    if (picks.hidden) return;
    const target = places[office.value];
    limit.hidden = !target;
    const winners = [...stats.zones].filter(([, g]) => g.value > 0)
      .sort(([, a], [, b]) => b.value - a.value || b.n - a.n)
      .map(([name, g]) => {
        const d = D.dmap[name];
        const minutes = target && d?.lat != null && d.lng != null ? minsTo(d.lat, d.lng, target) : null;
        return { name, g, minutes };
      })
      .filter(x => !target || (x.minutes != null && x.minutes <= +limit.value)).slice(0, 3);
    $("#find-leaders").innerHTML = winners.map(({ name, g, minutes }) =>
      `<button data-zone="${esc(name)}" aria-pressed="${name === selected}"><span>${esc(name)}</span><b>${label(g.value)}</b>` +
      `<small>${fmt(g.hits.length)} / ${fmt(g.n)} 筆${target ? " · 約 " + minutes + " 分" : ""}</small></button>`
    ).join("") || "<small>目前沒有符合條件的行政區</small>";
    $("#find-commute-note").textContent = target ? `以各區中心估算${modeName()}時間，只篩選前三名。` : "同條件至少 5 筆，且有預算內成交。";
  }

  function render() {
    summarizeFilters();
    dialog.querySelectorAll("[data-find-mode]").forEach(b => pressed(b, (b.dataset.findMode === "rent") === renting));
    $("#find-buy").hidden = renting;
    $("#find-rent").hidden = !renting;
    status.hidden = true;
    $("#find-layout").hidden = false;
    $("#find-inspect").hidden = renting;
    const period = renting ? D.rent?.window : D.book.windows[filters().period];
    $("#find-note").textContent = renting
      ? "內政部租賃實價登錄，依房型比較中位數。未滿 5 筆不列行情。"
      : "內政部實價登錄，登錄坪數含車位面積。同條件未滿 5 筆不列占比。";
    if (renting ? !period : !D.txs) {
      stats = null;
      $("#find-layout").hidden = true;
      status.hidden = false;
      status.innerHTML = renting ? "這個縣市尚無租賃統計。" : D.txErr
        ? '成交資料載入失敗。<button data-retry>重試</button>' : "成交資料載入中…";
      return;
    }
    const tenant = $("#find-tenant").value, unit = rentUnit();
    stats = renting ? rentStats(names, tenant, unit) : L.budgetStats(D.txs, names, cat(), period, filters());
    if (!renting && stats.total.n > [...stats.zones.values()].reduce((s, g) => s + g.n, 0)) {
      $("#find-note").textContent += " 僅登記到市的成交只列入全市。";
    }
    const valid = [...stats.zones.values()].map(g => g.value).filter(v => v != null);
    const step = unit === 1 ? 1000 : 100;
    floor = renting && valid.length ? Math.floor(Math.min(...valid) / step) * step : 0;
    ceiling = renting ? Math.max(floor + step, Math.ceil(Math.max(0, ...valid) / step) * step) : 1;
    if (!stats.zones.has(selected)) {
      const score = g => renting ? g.n : g.hits.length;
      selected = names.slice().sort((a, b) => score(stats.zones.get(b)) - score(stats.zones.get(a)))[0];
    }
    $("#find-window").textContent = period.join(" – ");
    $("#find-measure").textContent = renting
      ? $("#find-tenant").selectedOptions[0].text + " · " + $("#find-unit").selectedOptions[0].text
      : "預算內成交占比";
    selectZone(selected);
  }

  function selectZone(name) {
    selected = name;
    picker.value = name;
    road = null; page = roadPage = 0;
    showPicks();
    drawMap();
    const g = stats.zones.get(name), { total } = stats;
    const detail = renting ? `${fmt(g.n)} 筆登錄` : `${fmt(g.hits.length)} / ${fmt(g.n)} 筆符合預算`;
    const comparison = [[name, g], [L.CITY, total]].map(([n, d]) =>
      `<div class="find-compare"><span>${esc(n)}</span>${bar((d.value || 0) / Math.max(ceiling, total.value || 0))}<b>${label(d.value)}</b></div>`).join("");
    $("#find-summary").innerHTML = `<div class="find-stat"><strong>${measure(g.value)}</strong><span>${detail}</span></div>${comparison}`;
    showRows();
  }

  // 小區域也有對應的文字按鈕；區數多時可切換完整列表。區界未快取時仍可離線比較。
  function drawMap() {
    if (!stats || work.hidden || !dialog.open) return;
    const useList = listing || !map;
    field.hidden = $("#find-scale").hidden = useList;
    list.hidden = !useList;
    dialog.querySelectorAll("[data-find-view]").forEach(b => {
      pressed(b, (b.dataset.findView === "list") === useList);
      b.disabled = !map && b.dataset.findView === "map";
    });
    if (useList) {
      const sorted = [...stats.zones].sort(([, a], [, b]) => (b.value ?? -1) - (a.value ?? -1) || b.n - a.n);
      list.innerHTML = (map === null ? '<p class="muted">區界暫時無法載入，仍可用列表選區。</p>' : "") +
        `<div class="find-row find-cols find-dists">${cells(["行政區", renting ? "登錄筆數" : "預算內 / 同條件", renting ? "中位數" : "占比"])}</div>` +
        sorted.map(([n, g]) => `<button class="find-row find-dists" data-zone="${esc(n)}" aria-pressed="${n === selected}">${
          cells([esc(n), renting ? fmt(g.n) : fmt(g.hits.length) + " / " + fmt(g.n), label(g.value)])}</button>`).join("");
      return;
    }
    const w = field.clientWidth, h = field.clientHeight;
    if (!w || !h) return;
    const [mw, mh] = map.size, margin = w < 410 ? 58 : 78;
    const scale = Math.min((w - margin * 2 - 12) / mw, (h - 8) / mh);
    const dx = (w - scale * mw) / 2, dy = (h - scale * mh) / 2;
    const lookup = new Map(names.map(n => [L.normTw(n), n]));
    const points = [], paths = [];
    let outline = "";
    for (const [key, [x, y, path]] of Object.entries(map.zones)) {
      const name = lookup.get(L.normTw(key)), g = stats.zones.get(name);
      const attr = g ? `data-zone="${esc(name)}"` : "";
      paths.push(`<path ${attr} d="${esc(path)}" fill="${color(g?.value)}"><title>${esc(key)} · ${measure(g?.value)}</title></path>`);
      if (!g) continue;
      if (name === selected) outline = `<path class="find-outline" d="${esc(path)}"/>`;
      points.push({ x: dx + scale * x, y: dy + scale * y, name, g });
    }
    const count = Math.min(9, Math.floor(h / 47));
    // 保留目前選區，其餘依樣本數挑標籤，左右各半，按南北位置排列。
    const pins = points.sort((a, b) => Number(b.name === selected) - Number(a.name === selected) || b.g.n - a.g.n)
      .slice(0, count * 2).sort((a, b) => a.x - b.x);
    const mid = Math.ceil(pins.length / 2), leaders = [], buttons = [];
    [pins.slice(0, mid), pins.slice(mid)].forEach((side, right) => {
      side.sort((a, b) => a.y - b.y).forEach(({ x, y, name, g }, i) => {
        const sx = right ? w - margin : margin, sy = (i + 0.5) * h / side.length;
        const active = name === selected;
        leaders.push(`<g class="find-leader${active ? " active" : ""}"><path d="M${sx} ${sy}H${sx + (x - sx) * .19}L${x} ${y}"/><circle cx="${x}" cy="${y}" r="${active ? 4.5 : 3}"/></g>`);
        buttons.push(`<button data-zone="${esc(name)}" aria-pressed="${active}" style="${right ? "right" : "left"}:0;top:${sy}px;width:${margin}px">${esc(name)}<b>${label(g.value)}</b></button>`);
      });
    });
    field.innerHTML = `<svg width="100%" height="100%" aria-hidden="true"><g class="find-paths" transform="translate(${dx} ${dy}) scale(${scale})">${paths.join("")}${outline}</g>${leaders.join("")}</svg>${buttons.join("")}`;
    $("#find-scale").innerHTML = `<span>${label(floor)}</span><i></i><span>${measure(ceiling)}</span><span class="find-key">樣本不足</span>`;
  }

  function showRows() {
    const g = stats.zones.get(selected);
    if (renting) {
      const rooms = D.rent.data[selected]?.rooms || {};
      results.innerHTML = `<h3>房型比較</h3><div class="find-row find-cols find-rents">${
        cells(["房型", "筆數", "月租（元）", "元／坪"])}</div>` +
        L.RENT_ROOMS.map(([k, text]) => {
          const [n, price, unit] = rooms[k] || [0];
          const values = n >= L.RENT_MIN_N ? [fmt(price), fmt(unit)] : ["—", "—"];
          return `<button class="find-row find-rents" data-tenant="${k}" aria-pressed="${k === $("#find-tenant").value}">${cells([text, fmt(n), ...values])}</button>`;
        }).join("");
      return;
    }
    const kind = cat() === "presale" ? "建案" : "路段";
    const rows = road ? g.hits.filter(x => L.tradeGroup(x, cat()) === road) : L.groupTrades(g.hits, cat(), true);
    const pages = Math.ceil(rows.length / 6);
    page = Math.max(0, Math.min(page, pages - 1));
    const title = road ? `<button data-back>‹ ${kind}</button><h3>${esc(groupName(road))}</h3><span>${rows.length} 筆符合</span>` :
      `<h3>預算內成交${kind}</h3><span>${rows.length} 個${kind}</span>`;
    const cols = road ? ["成交日", "登錄坪數", "房數", "總價 (萬)"] : [kind, "筆數", "中位總價 (萬)", ""];
    const data = rows.slice(page * 6, page * 6 + 6).map(r => {
      if (road) {
        const where = [r.addr, r.fl != null && r.fl + " 樓", r.ev === 1 && "有電梯", r.pk && r.pk + " 車位"].filter(Boolean);
        return `<div class="find-row find-sales">${cells([r.date.slice(2).replaceAll("-", "/"), r.ping.toFixed(2), r.rm || "—", fmt(r.tw)])}<small>${esc(where.join(" · "))}</small></div>`;
      }
      return `<button class="find-row find-roads" data-road="${esc(r.name)}">${cells([esc(groupName(r.name)),
        `<span class="find-count">${bar(r.n / rows[0].n)}${r.n}</span>`, r.low ? "樣本少" : fmt(r.t), "›"])}</button>`;
    }).join("");
    const pager = pages > 1 ? `<div class="find-pages"><button data-step="-1" aria-label="上一頁" ${!page ? "disabled" : ""}>‹</button>
      <span aria-live="polite">${page + 1} / ${pages}</span><button data-step="1" aria-label="下一頁" ${page === pages - 1 ? "disabled" : ""}>›</button></div>` : "";
    results.innerHTML = `<div class="find-line">${title}</div>` + (rows.length
      ? `<div class="find-row find-cols ${road ? "find-sales" : "find-roads"}">${cells(cols)}</div>${data}${pager}`
      : '<p class="empty">本區沒有符合條件的成交。</p>');
  }

  function setBudget(value) {
    budget = value;
    for (const b of controls.querySelectorAll("[data-amount]")) pressed(b, +b.dataset.amount === budget);
    if (price.valueAsNumber !== value) price.value = value;
    slider.max = Math.max(6000, Math.ceil(value / 1000) * 1000);
    slider.min = Math.min(100, value);
    slider.step = value % 50 ? 1 : 50;
    slider.value = value;
    slider.setAttribute("aria-valuetext", fmt(value) + " 萬");
  }
  function resetFilters() {
    if (renting) {
      $("#find-tenant").value = "2";
      $("#find-unit").value = "1";
    } else {
      for (const el of $("#find-filters").querySelectorAll("select")) el.selectedIndex = 0;
      $("#find-ev").checked = false;
      office.value = "";
      limit.value = "30";
      setBudget(defaultBudget);
    }
    render();
  }
  office.addEventListener("change", showPicks);
  limit.addEventListener("change", showPicks);
  slider.addEventListener("input", () => { setBudget(+slider.value); render(); });
  price.addEventListener("input", () => {
    if (price.validity.valid && price.valueAsNumber > 0) { setBudget(price.valueAsNumber); render(); }
  });
  price.addEventListener("change", () => setBudget(budget));
  county.addEventListener("change", () => showCounty(county.value));
  picker.addEventListener("change", () => selectZone(picker.value));
  controls.addEventListener("change", e => {
    if (e.target.matches("select, input[type=checkbox]")) render();
  });
  dialog.addEventListener("click", e => {
    const el = e.target.closest("button,[data-zone]");
    if (!el || el.disabled) return;
    const d = el.dataset;
    if (el.id === "find-close") { dialog.close(); return; }
    if (d.county) { showCounty(d.county); return; }
    if ("retry" in d) { retry(); showCounty(code); return; }
    if (el === more || el.id === "find-active") { toggleFilters(); return; }
    if (el.id === "find-reset") { resetFilters(); return; }
    if (d.amount) { setBudget(+d.amount); render(); return; }
    if (d.findMode) { renting = d.findMode === "rent"; render(); return; }
    if (!stats) return;
    if (d.findView) { listing = d.findView === "list"; showPicks(); drawMap(); return; }
    if (el.id === "find-inspect") {
      dialog.close();
      inspect(selected, cat(), filters(), road);
      return;
    }
    if (d.zone) {
      const container = el.closest("#find-leaders") || (listing || !map ? list : field);
      selectZone(d.zone);
      if (el.tagName === "BUTTON") {
        container.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
      }
      if (matchMedia("(max-width: 799px)").matches) $(".find-detail").scrollIntoView({ block: "nearest" });
    } else if (d.tenant) {
      $("#find-tenant").value = d.tenant; render();
      results.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
    } else if (d.road) {
      road = d.road; roadPage = page; page = 0; showRows();
      results.querySelector("[data-back]").focus({ preventScroll: true });
    } else if ("back" in d) {
      const old = road;
      road = null; page = roadPage; showRows();
      [...results.querySelectorAll("[data-road]")].find(b => b.dataset.road === old)?.focus({ preventScroll: true });
    } else if (d.step) {
      page += +d.step; showRows();
      (results.querySelector(`[data-step="${d.step}"]:enabled`) || results.querySelector("[data-step]:enabled"))?.focus({ preventScroll: true });
    }
  });
  const entry = $("#btn-finder");
  entry.addEventListener("click", () => {
    dialog.showModal();
    dialog.scrollTop = 0;
    if (D.tw) county.innerHTML = options(D.tw.counties.filter(c => c.has_data).map(c => [c.code, c.short]));
    if (!code || S.txf.budget) {
      setBudget(S.txf.budget || Math.min(999999, Math.max(1, Math.round(+S.settings.budget || defaultBudget))));
      $("#find-period").value = S.txf.period === "y12" ? "y12" : "h6";
      $("#find-size").value = S.txf.size || "";
      $("#find-rm").value = S.txf.rm || "";
      $("#find-ev").checked = !!S.txf.ev;
      $("#find-cat").value = S.cat;
    }
    if (isNation()) chooseCounty();
    else showCounty(D.county?.code || "D");
  });
  dialog.addEventListener("close", () => { generation++; stats = null; });
  new ResizeObserver(() => { if (!field.hidden) drawMap(); }).observe(field);
}
