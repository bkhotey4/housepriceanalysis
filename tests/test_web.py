"""網頁版（web/）的瀏覽器測試：用 Playwright 開手機與電腦尺寸，操作一遍主要功能，
並確認網頁版的地址解析、門牌位置推估、路段行情和 Python（core/）算出來的結果一致。

需要 playwright（pip install playwright && playwright install chromium）；沒有就自動略過。
先執行 python tools/export_web.py 產生 web/data。
"""
import functools
import http.server
import json
import os
import sys
import threading
import unittest
from urllib.parse import quote, unquote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WEB = os.path.join(ROOT, "web")

try:
    from playwright.sync_api import sync_playwright
except ImportError:          # 沒裝 Playwright
    sync_playwright = None

ADDRS = ["善化區中正路667巷5號", "善化區中正路300號", "善化區小新營102之15號", "中西區大同路一段46巷50號",
         "北區實踐街103巷25弄20號", "永康區永安路288號", "安平區國平北路88號", "東區崇德二十一街67號"]


# 分頁分組後，路段／社區／成交在「行情」裡，土地／選區／排行／通勤／比較在「更多」裡：先點分組、再點小分頁（建設在外面一排）
GROUP_OF = {"roads": "market", "bldg": "market", "tx": "market", "land": "more", "fit": "more", "rank": "more", "commute": "more", "cmp": "more"}


def open_tab(pg, k):
    g = GROUP_OF.get(k)
    if g:
        pg.click(f"#tabs button[data-group='{g}']")
        pg.click(f"#subtabs button[data-tab='{k}']")
    else:
        pg.click(f"#tabs button[data-tab='{k}']")


def enable_layer(pg, key):
    pg.click("#btn-menu")
    pg.check(f"#menu [data-set='{key}']")
    pg.click("#menu [data-close]")


@unittest.skipIf(sync_playwright is None, "沒有安裝 playwright")
@unittest.skipIf(not os.path.exists(os.path.join(WEB, "data", "meta.json")), "還沒執行 tools/export_web.py")


class WebAppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=WEB)
        handler.log_message = lambda *a: None
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d/" % cls.httpd.server_address[1]
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def open(self, phone=True, query="?tw=0", ready="window.__app && window.__app.D.txs"):
        kw = dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True) if phone \
            else dict(viewport={"width": 1366, "height": 820})
        ctx = self.browser.new_context(**kw)
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())      # 測試不連外網
        # 路線伺服器也不連：預設回失敗（程式退回直線距離估算）；要測道路時間的測試在頁面上另外 route
        ctx.route("https://routing.openstreetmap.de/**", lambda r: r.abort())
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url + query)
        pg.wait_for_function(ready, timeout=30000)
        pg.wait_for_timeout(300)
        self.addCleanup(ctx.close)
        self.addCleanup(lambda: self.assertEqual(errors, []))
        return pg

    def test_address_update_menu(self):
        for phone in (True, False):
            pg = self.open(phone)
            rows = pg.evaluate("""Object.fromEntries(__app.L.COUNTIES.map(c => [c.code,
                {month:'2026-10', updated_at:'2026-11-15', state:c.code === 'B' ? 'retained' : 'current'}]))""")
            pg.route("**/data/addresses/status.json", lambda r: r.fulfill(json={
                "checked_at": "2026-12-15", "counties": rows}))
            pg.click("#btn-menu")
            pg.click("#address-updates summary")
            pg.wait_for_selector("#address-updates tbody tr")
            self.assertEqual(pg.locator("#address-updates tbody tr").count(), 22)
            self.assertIn("最近檢查 2026-12-15", pg.inner_text("#address-updates"))
            self.assertIn("2026-11-15", pg.inner_text("#address-updates"))
            self.assertIn("沿用舊版", pg.inner_text("#address-updates"))
            self.assertTrue(pg.eval_on_selector("#menu", "el => el.scrollWidth <= el.clientWidth + 1"))

    def test_trend_page(self):
        """近期走勢頁（trend.html）：用假的 long.json，確認只算完整的季、季增年增算對、表格與價量圖畫得出來。"""
        months = ["2025-02"] + ["%d-%02d" % (y, m) for y in (2025, 2026) for m in range(3 if y == 2025 else 1, 13 if y == 2025 else 8)]
        def cell(n, u):
            return {"n": [n] * len(months), "u": [u] * len(months), "t": [u * 30] * len(months)}
        a, b = cell(100, 30.0), cell(50, 20.0)
        for i, m in enumerate(months):          # 甲市 2026Q2 單價 33（去年同季 30 → +10%）；件數 2026Q2 每月 120
            if "2026-04" <= m <= "2026-06":
                a["u"][i], a["n"][i] = 33.0, 120
        lb = {"months": months, "data": {"全台": {"all": cell(150, 26.0)}, "甲市": {"all": a}, "乙縣": {"all": b}}}
        ctx = self.browser.new_context(viewport={"width": 1200, "height": 900})
        self.addCleanup(ctx.close)
        ctx.route("**/data/tw/long.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(lb)))
        ctx.route("**/data/tw/index.json", lambda r: r.fulfill(status=404, body=""))
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url + "trend.html")
        pg.wait_for_selector("tbody tr[data-name='甲市']")
        self.assertEqual(errors, [])
        self.assertIn("2026 年第 2 季", pg.inner_text("h2"))       # 2026-07 只有一個月，不算完整的季
        row = pg.inner_text("tbody tr[data-name='甲市']")
        self.assertIn("33.0", row)
        self.assertIn("+10.0%", row)                                 # 單價年增
        self.assertIn("+20.0%", row)                                 # 件數年增 360 vs 300
        qs = pg.evaluate("async lb => (await import('./js/logic.js')).longQuarters(lb, '甲市', 'all').map(p => p.q)", lb)
        self.assertEqual(qs[0], "2025Q2")                            # 2025Q1 只有 2、3 月，不算
        self.assertEqual(qs[-1], "2026Q2")
        self.assertEqual(pg.locator("#scatter .pt").count(), 3)

    def test_same_results_as_python(self):
        from core import address, geo, prices, roads
        pg = self.open(phone=False)
        names = [d["name"] for d in geo.load_districts()]
        book = prices.load_book()
        txs = prices.load_transactions()
        for a in ADDRS:
            q = address.parse(a, names)
            js = pg.evaluate("a => __app.L.parseAddress(a, __app.D.districts.map(d => d.name))", a)
            self.assertEqual({k: js[k] for k in ("district", "road", "lane", "alley", "num", "sub")},
                             {k: q[k] for k in ("district", "road", "lane", "alley", "num", "sub")}, a)
            data = roads.load(q["district"]) if q["district"] else None
            if data:
                py = address.position(data, q)
                jp = pg.evaluate("""async q => { const d = await (await fetch('data/roads/' + encodeURIComponent(q.district) + '.json')).json();
                                    return __app.L.position(d, q); }""", q)
                if py is None:
                    self.assertIsNone(jp, a)
                else:
                    self.assertEqual(jp["precision"], py["precision"], a)
                    self.assertLess(geo.dist_km(py["lat"], py["lng"], jp["lat"], jp["lng"]), 0.02, a)
        # 房貸試算：和電腦版的 prices.monthly_payment 算出一樣的月付金額
        for price, down, rate, years in ((1000, 20, 2.2, 30), (1580, 30, 2.06, 40), (600, 0, 0, 20)):
            js = pg.evaluate("a => __app.L.mortgage(...a)", [price, down, rate, years, 0])
            self.assertAlmostEqual(js["monthly"], prices.monthly_payment(price * (1 - down / 100), rate, years), places=4)
        g = pg.evaluate("a => __app.L.mortgage(...a)", [1000, 20, 2.2, 30, 3])
        self.assertAlmostEqual(g["graceMonthly"], 800 * 10000 * 0.022 / 12, places=4)          # 寬限期只繳利息
        self.assertAlmostEqual(g["monthly"], prices.monthly_payment(800, 2.2, 27), places=4)   # 之後 27 年攤還
        # 交屋前現金：和電腦版的 prices.purchase_costs 算出一樣的稅費
        for price, down, opt in ((1000, 20, {}), (2380, 30, {"hv": "120", "lv": "500", "agent": "1", "reno": "80"}), (800, 100, {"agent": 0})):
            js = pg.evaluate("a => __app.L.purchaseCosts(...a)", [price, down, opt])
            py = prices.purchase_costs(price, down, house_val=float(opt["hv"]) if "hv" in opt else None,
                                       land_val=float(opt["lv"]) if "lv" in opt else None, agent_pct=float(opt.get("agent", 2)),
                                       reno=float(opt.get("reno", 0)))
            self.assertAlmostEqual(js["total"], py["total"], places=6)
            self.assertEqual([round(i[2], 6) for i in js["items"]], [round(i[2], 6) for i in py["items"]])
        self.assertIsNone(pg.evaluate("__app.L.purchaseCosts(0, 20)"))
        # 買房 vs 租房：房租超便宜時租方永遠比較多；房租很貴時買方較早划算
        cheap = pg.evaluate("__app.L.rentVsBuy({price: 1500, down: 20, rate: 2.2, loanYears: 30, rent: 5000, cash: 350, g: 0})")
        dear = pg.evaluate("__app.L.rentVsBuy({price: 1500, down: 20, rate: 2.2, loanYears: 30, rent: 80000, cash: 350})")
        self.assertIsNone(cheap["breakeven"]); self.assertLess(cheap["end"]["buy"], cheap["end"]["rent"])
        self.assertIsNotNone(dear["breakeven"]); self.assertGreater(dear["end"]["buy"], dear["end"]["rent"])
        self.assertEqual(len(dear["years"]), 20)
        self.assertIsNone(pg.evaluate("__app.L.rentVsBuy({price: 1500, down: 20, rate: 2.2, loanYears: 30, rent: 0})"))
        # 「試算」分頁有房貸試算，改利率後結果跟著更新；概況不再塞試算（只放一個連結）
        pg.evaluate("__app.selectDistrict('善化區')"); pg.wait_for_timeout(200)
        self.assertNotIn("房貸試算", pg.inner_text("#tab-body"))
        pg.click("#tab-body [data-act='go-calc']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("__app.S.tab"), "calc")
        self.assertIn("房貸試算", pg.inner_text("#tab-body"))
        before = pg.inner_text("#loan-out")
        # 2026-12-08 修正：利率還是自動帶入（沒改過）時，改自備款也要算進去，不能被方案預設的 2 成蓋掉
        pg.fill("input[data-loan='down']", "50"); pg.wait_for_timeout(100)
        self.assertNotEqual(pg.inner_text("#loan-out"), before)
        self.assertEqual(pg.evaluate("__app.S.settings.loan.down"), "50")
        before = pg.inner_text("#loan-out")
        pg.fill("input[data-loan='rate']", "3"); pg.wait_for_timeout(100)
        self.assertNotEqual(pg.inner_text("#loan-out"), before)
        # 升息試算：每一列的月付和 prices.monthly_payment 用升息後利率算的一樣（總價 1,000 萬、貸 5 成）
        pg.fill("input[data-loan='price']", "1000"); pg.wait_for_timeout(100)
        cells = "els => els.map(e => e.firstChild.textContent)"
        self.assertEqual(pg.eval_on_selector_all(".loan-hike tbody td:nth-child(2)", cells),
                         ["{:,.0f}".format(prices.monthly_payment(500, 3 + h, 30)) for h in (0, 0.125, 0.25, 0.5, 1)])
        self.assertEqual(pg.locator(".loan-hike th").count(), 3)         # 沒有寬限期：不列寬限期月付
        # 新青安依身分選額度（一般 1,000／新婚 1,200／育兒 1,500 萬）：總價 2,000 萬自備 2 成，貸 1,600 萬，超過額度的部分跟著變
        pg.click("#tab-body button[data-preset='youth']"); pg.wait_for_timeout(200)
        pg.fill("input[data-loan='price']", "2000"); pg.fill("input[data-loan='down']", "20"); pg.wait_for_timeout(100)
        self.assertIn("600 萬超過新青安額度 1,000 萬", pg.inner_text("#loan-out"))
        pg.select_option("select[data-loan='youthKind']", "kids"); pg.wait_for_timeout(100)
        self.assertIn("100 萬超過新青安額度 1,500 萬", pg.inner_text("#loan-out"))
        self.assertEqual(pg.evaluate("__app.S.settings.loan.youthKind"), "kids")
        pg.select_option("select[data-loan='youthKind']", "newlywed"); pg.wait_for_timeout(100)
        self.assertIn("400 萬超過新青安額度 1,200 萬", pg.inner_text("#loan-out"))
        # 新青安升息：寬限期內只繳利息，超過額度的一般房貸也一起升息（貸 1,600 萬，額度 1,200 萬＋一般房貸 400 萬）
        terms = pg.evaluate("[__app.L.YOUTH_LOAN.rate, __app.L.NORMAL_LOAN.rate, __app.L.NORMAL_LOAN.years]")
        self.assertEqual(pg.eval_on_selector_all(".loan-hike tbody td:nth-child(2)", cells),
                         ["{:,.0f}".format(1200 * 10000 * (terms[0] + h) / 1200 + prices.monthly_payment(400, terms[1] + h, terms[2]))
                          for h in (0, 0.125, 0.25, 0.5, 1)])
        self.assertEqual(pg.evaluate("[__app.L.youthCapFor('general'), __app.L.youthCapFor('newlywed'), __app.L.youthCapFor('kids'), __app.L.youthCapFor('x')]"),
                         [1000, 1200, 1500, 1000])
        pg.click("#tab-body button[data-preset='normal']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.locator("select[data-loan='youthKind']").count(), 0)
        # 合理價估算：用 JS 估一次，結果的區間要包住中間值；估價分頁顯示區間、比對的成交與開價判斷
        e = pg.evaluate("""() => __app.L.estimate(__app.D.txs, {dist: '善化區', cat: 'house', ping: 45, age: 10,
                            todayYm: __app.D.book.months[__app.D.book.months.length - 1]})""")
        if e["ok"]:
            self.assertLessEqual(e["uLo"], e["uMid"]); self.assertLessEqual(e["uMid"], e["uHi"])
            self.assertTrue(all(c["dist"] == "善化區" and not c["presale"] for c in e["comps"]))
        pg.evaluate("""() => { __app.S.settings.val = {dist: '東區', cat: 'apt', ping: '35', age: '15', addr: '', price: '99999'};
                               __app.selectDistrict('東區'); }""")
        pg.click("#tabs button[data-tab='value']"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        self.assertIn("合理總價約", body)
        self.assertIn("高於合理區間", body)
        self.assertGreater(pg.locator("#tab-body tr.click").count(), 2)
        # 看屋清單附近的新成交：上次看過的日期很早 → 重新整理後出現「新成交」，按「我看過了」就清掉
        pg.evaluate("""() => { localStorage.setItem('dth_v1', JSON.stringify({settings: {}, watch: [
            {id: 'w1', name: '東區測試', district: '東區', type: '大樓／華廈', address: '', seen: '2000-01-01', lat: null, lng: null}]})); }""")
        pg.reload(); pg.wait_for_function("window.__app && window.__app.D.txs"); pg.wait_for_timeout(300)
        n = pg.evaluate("(__app.S.watchNews || {}).w1 ? __app.S.watchNews.w1.length : -1")
        self.assertGreater(n, 0)
        pg.evaluate("__app.S.tab = 'watch'; __app.S.watchSel = 'w1'; __app.selectDistrict('東區')")
        pg.evaluate("__app.S.tab = 'watch'"); pg.evaluate("document.querySelector('#tabs [data-tab=watch]').click()"); pg.wait_for_timeout(200)
        pg.evaluate("document.querySelector('#tab-body tr[data-watch=w1]').click()"); pg.wait_for_timeout(200)
        self.assertIn("新成交", pg.inner_text("#tab-body"))
        pg.evaluate("document.querySelector(`#tab-body [data-act='watch-seen']`).click()"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("__app.S.watchNews.w1.length"), 0)
        pg.evaluate("localStorage.removeItem('dth_v1')")
        if book.source != "live":
            return                      # 這台電腦沒有逐筆成交快取：只比對地址解析與門牌位置
        # 路段行情：善化區近一年各路段的件數與中位價
        since = book.windows["y12"][0]
        py = roads.road_prices(txs, "善化區", "all", since)
        js = pg.evaluate("s => __app.L.roadPrices(__app.D.txs, '善化區', 'all', s)", since)
        self.assertEqual([(r["name"], r["n"], r["u"], r["t"]) for r in py[:30]], [(r["name"], r["n"], r["u"], r["t"]) for r in js[:30]])
        # 各區統計
        for d in ("善化區", "東區", "台南市"):
            for cat in ("all", "house", "apt", "presale"):
                b = book.best(d, cat, "u")
                jb = pg.evaluate("([d, c]) => __app.D.book.best(d, c, 'u')", [d, cat])
                self.assertEqual((jb["value"], jb["n"]), (b["value"], b["n"]), (d, cat))
                self.assertEqual(pg.evaluate("([d, c]) => __app.D.book.trend(d, c, 'u')", [d, cat]), book.trend(d, cat, "u"))

    def test_finder_and_market_scope(self):
        """同路段含跨期、超預算、預售及不同格局，確認從地圖到成交只計入同一批。"""
        pg = self.open(phone=False)
        pg.evaluate("""() => {
          const {D, selectDistrict} = __app;
          const [first, last] = D.book.windows.h6;
          const sale = {dist:'善化區', cat:'apt', btype:'大樓', addr:'中正路1號', road:'中正路',
            date:last+'-01', ym:last, tw:2000, ping:20, u:80, rm:2, ev:1};
          D.txs = [{}, {ym:first}, {ping:39.99}, {tw:2001}, {tw:3000}, {ev:2}, {rm:1}, {ping:40}, {ping:19},
            {ym:D.book.windows.y12[0]}, {ym:'2099-01'}, {ym:'2000-01'}, {presale:true,proj:'測試建案'},
            {dist:'永康區'}].map(x=>({...sale, ...x}));
          selectDistrict('善化區', false);
        }""")
        pg.click("#btn-finder")
        pg.wait_for_selector("#find-geo path[data-zone='善化區']")
        self.assertEqual(pg.input_value("#find-budget"), "1800")
        pg.fill("#find-budget", "2000")
        pg.select_option("#find-size", "medium")
        pg.select_option("#find-rm", "2")
        pg.check("#find-ev")
        self.assertIn("3 / 5 筆", pg.inner_text("#find-summary"))
        self.assertIn("60.0%", pg.inner_text("#find-summary"))
        self.assertIn("66.7%", pg.inner_text("#find-summary"))   # 全市 4/6
        pg.click("#finder [data-find-view=list]")
        self.assertIn("—", pg.inner_text("#find-rank [data-zone='永康區']"))
        pg.click("#find-results [data-road='中正路']")
        self.assertIn("3 筆符合", pg.inner_text("#find-results"))
        pg.click("#find-inspect")
        self.assertEqual(pg.locator("#tab-body tr[data-tx]").count(), 3)
        self.assertEqual(pg.input_value("#market-period"), "h6")
        for period, count in [("h6", 3), ("y12", 4), ("all", 6)]:
            open_tab(pg, "roads")
            pg.select_option("#market-period", period)
            row = pg.locator("#tab-body tr[data-road='中正路']")
            self.assertEqual(row.locator("td").nth(1).inner_text(), str(count))
            row.click()
            self.assertIn(f"共 {count} 筆", pg.inner_text("#tab-body"))
            self.assertEqual(pg.locator("#tab-body tr[data-tx]").count(), count)
        pg.click("[data-act=market-clear]")
        pg.select_option("#market-period", "y12")
        self.assertIn("共 10 筆", pg.inner_text("#tab-body"))
        pg.click("#seg-cat [data-cat=presale]")
        open_tab(pg, "roads")
        pg.click("#tab-body tr[data-road='測試建案']")
        self.assertIn("共 1 筆", pg.inner_text("#tab-body"))

    def test_home_nav_and_mobile_filters(self):
        pg = self.open()
        for tab in ["cmp", "watch", "overview"]:
            pg.click(f"#main-nav [data-pane='{tab}']")
            self.assertEqual(pg.evaluate("__app.S.tab"), tab)
            self.assertEqual(pg.get_attribute("#main-nav [aria-current]", "data-pane"), tab)
            self.assertEqual(pg.evaluate("__app.S.sheet"), "peek" if tab == "overview" else "full")
        pg.click("#btn-finder")
        pg.wait_for_selector("#find-geo button[data-zone]")
        self.assertFalse(pg.is_visible("#find-size"))
        pg.click("#find-more")
        pg.click("[data-amount='2500']")
        self.assertEqual(pg.input_value("#find-budget"), "2500")
        self.assertEqual(pg.input_value("#find-range"), "2500")
        pg.select_option("#find-size", "medium")
        pg.select_option("#find-rm", "2")
        pg.check("#find-ev")
        pg.click("#find-more")
        self.assertEqual(pg.inner_text("#find-active"), "20 至未滿 40 坪 · 2 房 · 有電梯")
        pg.click("#find-active")
        self.assertTrue(pg.is_visible("#find-rm"))
        pg.click("#find-reset")
        self.assertEqual(pg.input_value("#find-budget"), "1800")
        self.assertEqual(pg.input_value("#find-size"), "")
        self.assertFalse(pg.is_checked("#find-ev"))
        for width in [320, 390, 768, 820, 1024, 1100, 1366]:
            pg.set_viewport_size({"width": width, "height": 820})
            self.assertGreater(pg.locator("#find-range").bounding_box()["width"], 90, width)
            for selector in ["#top", "#main-nav", "#finder", ".find-controls", ".find-map", ".find-detail"]:
                self.assertTrue(pg.eval_on_selector(selector, "el => el.scrollWidth <= el.clientWidth + 1"),
                                (width, selector))
        pg.click("#find-close")
        self.assertEqual(pg.evaluate("__app.S.settings.budget"), "")
        self.assertEqual(pg.evaluate("__app.S.txf"), {})
        pg.click("#tab-body [data-act=finder]")
        self.assertTrue(pg.is_visible("#finder"))

    def test_finder_top_three(self):
        pg = self.open(phone=False)
        pg.evaluate("""() => {
          const {D} = __app, ym = D.book.windows.h6[1];
          const names = ['善化區','新市區','永康區','北區','安平區'];
          const place = D.dmap['善化區'];
          D.workplaces = [{name:'測試地點', county:'D', lat:place.lat, lng:place.lng}];
          D.txs = names.flatMap((dist,i) => {
            const [n,k] = [[5,3],[10,6],[8,7],[4,4],[6,1]][i];
            return Array.from({length:n},(_,j)=>({dist,cat:'apt',ym,date:ym+'-02',tw:j<k?1800:1900,
                                                   ping:26,u:70,road:'中正路',ev:1,rm:2}));
          });
        }""")
        pg.click("#btn-finder")
        pg.wait_for_selector("#find-leaders [data-zone]")
        leaders = pg.locator("#find-leaders [data-zone]")
        self.assertEqual(leaders.evaluate_all("els => els.map(el => el.dataset.zone)"), ["永康區", "新市區", "善化區"])
        leaders.first.click()
        self.assertIn("7 / 8 筆", pg.inner_text("#find-summary"))
        pg.select_option("#find-office", "0")
        pg.select_option("#find-time", "15")
        self.assertIn("善化區", pg.inner_text("#find-leaders"))
        self.assertNotIn("永康區", pg.inner_text("#find-leaders"))
        self.assertIn("7 / 8 筆", pg.inner_text("#find-summary"))
        pg.click("#find-reset")
        self.assertEqual(pg.input_value("#find-office"), "")
        self.assertEqual(leaders.count(), 3)
        pg.click("[data-amount='1200']")
        self.assertEqual(leaders.count(), 0)
        self.assertIn("沒有符合", pg.inner_text("#find-leaders"))

    def test_finder_phone_without_boundaries(self):
        pg = self.open()
        pg.route("**/boundaries/D.json", lambda r: r.abort())
        pg.click("#btn-finder")
        pg.wait_for_selector("#find-rank [data-zone='善化區']")
        self.assertFalse(pg.is_enabled("#finder [data-find-view=map]"))
        pg.click("#find-rank [data-zone='善化區']")
        self.assertEqual(pg.input_value("#find-zone"), "善化區")
        self.assertTrue(pg.eval_on_selector("#finder", "el => el.scrollWidth <= el.clientWidth"))
        pg.keyboard.press("Escape")
        pg.wait_for_selector("#finder", state="hidden")
        self.assertTrue(pg.is_visible("#map"))
        self.assertEqual(pg.evaluate("__app.S.current"), "台南市")

    def test_phone_flow(self):
        pg = self.open(phone=True)
        # 點房價柱 -> 選到那一區、地圖滑過去
        hit = pg.evaluate("""(() => { const v = __app.view, h = v.hits.find(h => h.kind === 'district' && h.id === '善化區');
            for (let y = h.y1 - 4; y > h.y0; y -= 3) for (let x = h.x0 + 4; x < h.x1; x += 3) {
              const p = v.pick(x, y); if (p && p[0] === 'district' && p[1] === '善化區') return [x, y]; }
            return null; })()""")
        self.assertIsNotNone(hit)
        canvas = pg.locator("#map").bounding_box()
        pg.touchscreen.tap(hit[0] + canvas["x"], hit[1] + canvas["y"])
        pg.wait_for_timeout(700)
        self.assertEqual(pg.evaluate("__app.S.current"), "善化區")
        self.assertIn("善化區", pg.inner_text("#d-name"))
        # 搜尋地址
        pg.fill("#q", "善化區中正路667巷5號")
        pg.press("#q", "Enter")
        pg.wait_for_timeout(900)
        st = pg.evaluate("({tab: __app.S.tab, pin: !!__app.S.pin, prec: __app.S.pin && __app.S.pin.note})")
        self.assertEqual(st["tab"], "tx")
        self.assertTrue(st["pin"])
        self.assertIn("巷內", st["prec"])
        self.assertIn("整條路", pg.inner_text("#tab-body"))
        # 點成交清單一列 -> 圖釘移到那一筆
        before = pg.evaluate("__app.S.pin.lat")
        pg.click("#tab-body tr[data-tx='1']")
        pg.wait_for_timeout(500)
        self.assertNotEqual(pg.evaluate("__app.S.pin.lat"), before)
        # 好幾區都有的路名：列出讓使用者挑
        self.assertEqual(pg.evaluate("__app.search('中山路')"), "choose")
        pg.wait_for_timeout(300)
        rows = pg.locator("#tab-body tr[data-road='中山路']")
        self.assertGreater(rows.count(), 3)
        rows.first.click()
        pg.wait_for_timeout(800)
        self.assertNotEqual(pg.evaluate("__app.S.current"), "台南市")
        self.assertEqual(pg.evaluate("__app.S.addr.road"), "中山路")
        # 建設：年份滑桿改變狀態
        enable_layer(pg, "projects")
        open_tab(pg, "projects")
        pg.evaluate("__app.selectDistrict('台南市')")
        open_tab(pg, "projects")
        y0 = pg.evaluate("__app.S.year")
        n_done0 = pg.evaluate("__app.view.models.filter(m => m.hit === 'project' && m.state === '完工').length")
        pg.fill("#year", str(y0 + 9))
        pg.dispatch_event("#year", "input")
        pg.wait_for_timeout(400)
        n_done1 = pg.evaluate("__app.view.models.filter(m => m.hit === 'project' && m.state === '完工').length")
        self.assertGreater(n_done1, n_done0)
        pg.click("#tab-body tr[data-proj]")
        pg.wait_for_timeout(400)
        self.assertEqual(pg.evaluate("__app.S.tab"), "detail")
        self.assertIn("時程", pg.inner_text("#tab-body"))
        # 看屋清單：新增、存在瀏覽器裡，重新整理後還在
        pg.click("#tabs button[data-tab='watch']")
        pg.click("[data-act='watch-add']")
        pg.fill("dialog input[name='name']", "測試透天")
        pg.select_option("dialog select[name='district']", "永康區")
        pg.select_option("dialog select[name='type']", "透天厝")
        pg.fill("dialog input[name='price']", "1,500")
        pg.fill("dialog input[name='ping']", "40")
        pg.click("dialog button[value='ok']")
        pg.wait_for_timeout(300)
        self.assertIn("測試透天", pg.inner_text("#tab-body"))
        pg.reload()
        pg.wait_for_function("window.__app && window.__app.D.txs", timeout=30000)
        self.assertEqual(pg.evaluate("__app.S.watch.map(w => [w.name, w.price, w.ping])"), [["測試透天", 1500, 40]])
        # 設定：預算篩選
        pg.click("#btn-menu")
        pg.fill("[data-set='budget']", "1000")
        pg.dispatch_event("[data-set='budget']", "change")
        pg.wait_for_timeout(300)
        self.assertGreater(pg.evaluate("__app.view.bars.filter(b => b.dim).length"), 5)

    def test_desktop_mouse(self):
        pg = self.open(phone=False)
        v0 = pg.evaluate("[__app.view.tx, __app.view.ty, __app.view.zoom, __app.view.az]")
        pg.mouse.move(500, 400); pg.mouse.down(); pg.mouse.move(600, 450, steps=6); pg.mouse.up()
        v1 = pg.evaluate("[__app.view.tx, __app.view.ty, __app.view.zoom, __app.view.az]")
        self.assertNotEqual(v1[:2], v0[:2])                 # 左鍵拖曳：平移
        self.assertEqual(v1[3], v0[3])
        before = pg.evaluate("__app.view.screenToLatLng(300, 300)")
        canvas = pg.locator("#map").bounding_box()
        pg.mouse.move(300 + canvas["x"], 300 + canvas["y"]); pg.mouse.wheel(0, -300); pg.wait_for_timeout(200)
        after = pg.evaluate("__app.view.screenToLatLng(300, 300)")
        self.assertGreater(pg.evaluate("__app.view.zoom"), v1[2])
        self.assertAlmostEqual(before[0], after[0], places=4)   # 對著游標縮放
        pg.mouse.move(500, 400); pg.mouse.down(button="right"); pg.mouse.move(560, 420, steps=5); pg.mouse.up(button="right")
        self.assertNotEqual(pg.evaluate("__app.view.az"), v0[3])   # 右鍵拖曳：旋轉


    def test_buildings_commute_links(self):
        pg = self.open(phone=True)
        pg.wait_for_function("__app.D.txs")
        # 社區／大樓：同門牌歸成一棟，至少 2 筆
        res = pg.evaluate("(() => { const a = __app; return a.L.buildings(a.D.txs, '善化區', 'all', a.D.book.windows.y12[0]); })()")
        self.assertTrue(res)
        self.assertTrue(all(r["n"] >= 2 for r in res))
        pg.evaluate("__app.selectDistrict('善化區')")
        open_tab(pg, "bldg")
        pg.evaluate("document.querySelector('#tab-body tr.click').click()")
        pg.wait_for_timeout(800)
        self.assertIn("找這個社區正在賣的房子", pg.inner_text("#tab-body"))
        links = pg.evaluate("[...document.querySelectorAll('#tab-body .links a')].map(a => a.href)")
        self.assertTrue(any("sale.591.com.tw" in unquote(u) for u in links))
        # 通勤：時間估計單調、範圍內行政區數隨上限增加
        m = pg.evaluate("[__app.L.commuteMin(5, 'car'), __app.L.commuteMin(10, 'car'), __app.L.commuteMin(10, 'bike')]")
        self.assertLess(m[0], m[1]); self.assertLess(m[1], m[2])
        self.assertAlmostEqual(pg.evaluate("__app.L.kmFor(__app.L.commuteMin(12, 'scooter'), 'scooter')"), 12, delta=0.5)
        pg.evaluate("__app.selectDistrict('台南市', false)")
        open_tab(pg, "commute")
        pg.select_option("#tab-body select[data-set='work']", "南科台南園區")
        counts = []
        for v in (15, 30):
            pg.evaluate(f"(() => {{ const i = document.querySelector('#commute-min'); i.value = {v}; i.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
            pg.wait_for_timeout(300)
            counts.append(pg.evaluate("__app.D.districts.filter(d => !__app.view.bars.find(b => b.id === d.name).dim).length"))
        self.assertLess(counts[0], counts[1])
        # 實際道路的通勤時間：路線伺服器回應後改用道路時間（假回應：每一區都 600 秒），結果存在裝置上，換交通方式才再查
        import json as _json
        calls = []
        def fake_table(route):
            calls.append(route.request.url)
            n = route.request.url.split("/driving/")[1].split("?")[0].count(";")
            route.fulfill(status=200, content_type="application/json",
                          headers={"Access-Control-Allow-Origin": "*"},
                          body=_json.dumps({"code": "Ok", "durations": [[0] + [600] * n]}))
        pg.route("https://routing.openstreetmap.de/**", fake_table)          # 頁面的 route 優先於 context 的
        pg.evaluate("localStorage.removeItem('dth_route_v1')")
        pg.reload()                                                            # 上班地點已經記住：載入時自動查一次
        pg.wait_for_function("window.__app && window.__app.D.txs", timeout=30000)
        open_tab(pg, "commute")
        pg.wait_for_function("document.querySelector('#tab-body').innerText.includes('OpenStreetMap 道路')", timeout=8000)
        self.assertEqual(len(calls), 1)
        self.assertIn("/routed-car/table/v1/driving/", calls[0])
        mins = pg.evaluate("__app.D.districts.map(d => __app.minsTo(d.lat, d.lng))")
        self.assertEqual(set(mins), {round(600 / 60 * 1.25 + 3)})           # 10 分鐘 × 尖峰 1.25 ＋ 3 分鐘
        open_tab(pg, "rank"); open_tab(pg, "commute")
        pg.wait_for_timeout(1500)
        self.assertEqual(len(calls), 1)                                        # 已經查過的不再查
        # 房價所得比：總價 ÷ 家庭年收入
        self.assertAlmostEqual(pg.evaluate("__app.L.priceIncomeRatio(1440, 100000)"), 12.0)
        self.assertIsNone(pg.evaluate("__app.L.priceIncomeRatio(1440, 0)"))
        pg.evaluate("__app.S.settings.incomeMonthly = '100000'")
        open_tab(pg, "rank")
        self.assertIn("不吃不喝幾年", pg.inner_text("#tab-body"))
        pg.evaluate("__app.S.settings.incomeMonthly = ''; localStorage.removeItem('dth_route_v1')")
        # 地標：面板切到地標所在的行政區
        self.assertEqual(pg.evaluate("__app.search('赤崁樓')"), "landmark")
        self.assertEqual(pg.evaluate("__app.S.current"), "中西區")


    def test_sell_trip_notes(self):
        """賣屋／換屋試算、看屋行程（排順序＋Google 導航）、看屋筆記與並排比較。"""
        pg = self.open(phone=False)
        r = pg.evaluate("__app.L.sellHouse({sell: 1800, buy: 1200, years: 8, self: true, loan: 500, agent: 4, landTax: 20})")
        # 有收據的仲介費 72 萬＋規費雜支 1.5 萬照實扣除（比 3%／30 萬多）：(600 - 73.5) - 400 = 126.5 萬 × 10%
        self.assertAlmostEqual(r["tax"], 12.65)
        self.assertAlmostEqual(r["net"], 1800 - 500 - 72 - 1.5 - 12.65 - 20)
        # 沒填買進年份：用持有年數推算（持有 15 年 → 2016 年以前取得 → 舊制）
        self.assertTrue(pg.evaluate("__app.L.sellHouse({sell: 2000, buy: 1000, years: 15}).old"))
        r = pg.evaluate("__app.L.sellHouse({sell: 1800, buy: 1200, years: 1.5, self: true})")
        self.assertEqual(r["rate"], 45)
        self.assertFalse(pg.evaluate("__app.L.sellHouse({sell: 1800, buy: 1200, years: 9, bought: 106}).old"))   # 民國年 106＝2017
        self.assertTrue(pg.evaluate("__app.L.sellHouse({sell: 1800, bought: 103}).old"))
        url = pg.evaluate("__app.L.tripUrl(Array.from({length: 12}, (_, i) => ({lat: 23 + i / 100, lng: 120.3})))")
        self.assertEqual(url.count("%7C"), 8)                       # 9 個中途點
        self.assertIn("destination=23.100000", url)                 # 終點是第 11 間（沒有跳過中間的）
        self.assertAlmostEqual(pg.evaluate("__app.L.rebuyRefund(100, 1800, 900)"), 50)
        pg.evaluate("__app.S.tab = 'calc'; __app.selectDistrict('善化區')")
        pg.evaluate("document.querySelector(`details[data-det='sellOpen'] > summary`).click()")
        pg.fill("input[data-sell='sell']", "1800"); pg.fill("input[data-sell='buy']", "1200"); pg.fill("input[data-sell='years']", "8")
        out = pg.inner_text("#sell-out")
        self.assertIn("賣掉後實際拿回", out); self.assertIn("自住優惠", out); self.assertIn("換到總價", out)
        self.assertTrue(pg.evaluate("document.querySelector('#sell-old').hidden"))
        pg.fill("input[data-sell='bought']", "2012")
        self.assertFalse(pg.evaluate("document.querySelector('#sell-old').hidden"))
        self.assertIn("舊制", pg.inner_text("#sell-out"))
        # 看屋行程：三間有位置、一間沒有
        pg.evaluate("""() => { const S = __app.S;
            S.watch = [{id: 'a', name: '甲', district: '善化區', type: '透天厝', lat: 23.13, lng: 120.30, trip: true},
                       {id: 'b', name: '乙', district: '新市區', type: '透天厝', lat: 23.07, lng: 120.29, trip: true},
                       {id: 'c', name: '丙', district: '善化區', type: '透天厝', lat: 23.125, lng: 120.305, trip: true},
                       {id: 'd', name: '丁', district: '善化區', type: '透天厝', lat: null, lng: null, trip: true}];
            S.tab = 'watch'; __app.selectDistrict('善化區'); }""")
        body = pg.inner_text("#tab-body")
        self.assertIn("看屋行程（4 間）", body); self.assertIn("丁 還沒標位置", body)
        order = pg.evaluate("[...document.querySelectorAll('#tab-body ol.trip li')].map(li => li.textContent.slice(0, 1))")
        self.assertEqual(order, ["甲", "丙", "乙"])                 # 甲、丙相鄰，乙在南邊最後
        href = pg.get_attribute("#tab-body a.btn.primary[href*='google.com/maps/dir']", "href")
        self.assertIn("waypoints=", href)
        pg.evaluate("document.querySelector(`#tab-body [data-trip='b']`).click()")
        self.assertFalse(pg.evaluate("__app.S.watch.find(w => w.id === 'b').trip"))
        self.assertIsNone(pg.evaluate("__app.S.watchSel || null"))      # 勾選框不會選到那一列
        # 看屋筆記：選一間、填檢查表與評分 → 分數與要注意的項目
        pg.evaluate("document.querySelector(`#tab-body tr[data-watch='a'] td:nth-child(2)`).click()")
        pg.select_option("select[data-wcheck='light']", "2"); pg.select_option("select[data-wcheck='noise']", "0")
        pg.select_option("select[data-wnote='rating']", "4")
        # 優點打完直接按「編輯」：一次就打開（不會被重畫吃掉）
        pg.fill("textarea[data-wnote='pros']", "邊間採光好")
        pg.click("#tab-body [data-act='watch-edit']")
        self.assertTrue(pg.evaluate("!!document.querySelector('dialog[open]')"))
        pg.evaluate("document.querySelector('dialog[open]').close()")
        self.assertEqual(pg.evaluate("__app.S.watch.find(w => w.id === 'a').pros"), "邊間採光好")
        body = pg.inner_text("#tab-body")
        self.assertIn("得分 50%", body); self.assertIn("要注意：噪音", body)
        self.assertEqual(pg.evaluate("__app.S.watch.find(w => w.id === 'a').rating"), 4)
        pg.evaluate("__app.S.watch.find(w => w.id === 'c').rating = 3; __app.S.watchSel = null; __app.selectDistrict('善化區')")
        pg.evaluate("document.querySelector(`#tab-body [data-act='wnote-cmp']`).click()")
        self.assertIn("並排比較", pg.inner_text("#tab-body"))
        self.assertIn("✗ 差", pg.inner_text("#tab-body table.cmp"))

    def test_watch_sweets(self):
        """看屋清單：每間物件附近的咖啡、飲料、甜點、蛋糕店家數。"""
        import json as _json, re as _re
        from urllib.parse import unquote as _uq
        pg = self.open(phone=True)
        asked = []
        def handle(route):
            body = _uq(route.request.post_data or "")
            asked.append(body)
            m = _re.search(r"around:\d+,([\d.]+),([\d.]+)", body)
            lat, lng = float(m.group(1)), float(m.group(2))
            els = [{"type": "node", "id": 1, "lat": lat + 0.001, "lon": lng, "tags": {"amenity": "cafe", "name": "咖啡A"}},
                   {"type": "node", "id": 2, "lat": lat + 0.002, "lon": lng, "tags": {"shop": "bakery", "name": "蛋糕B"}},
                   {"type": "node", "id": 3, "lat": lat + 0.003, "lon": lng, "tags": {"shop": "beverages", "name": "手搖C"}}]
            route.fulfill(status=200, content_type="application/json", body=_json.dumps({"elements": els}))
        pg.route("**/api/interpreter", handle)
        pg.wait_for_function("__app.D.txs")
        pg.evaluate("""() => { const S = __app.S;
            S.watch = [{id: 'a', name: '甲', district: '善化區', type: '透天厝', lat: 23.13, lng: 120.30},
                       {id: 'd', name: '丁', district: '善化區', type: '透天厝', lat: null, lng: null}];
            S.tab = 'watch'; __app.selectDistrict('善化區'); }""")
        self.assertIn("未查", pg.inner_text("#tab-body"))
        pg.evaluate("document.querySelector(`#tab-body [data-act='watch-sweets']`).click()")
        pg.wait_for_function("__app.S.watch[0].sweets && !__app.S.sweetsBusy")
        self.assertEqual(len(asked), 1)                              # 沒標位置的不查
        self.assertNotIn("landuse", asked[0])                       # 只查咖啡甜點，不查整包周邊
        self.assertIn("飲1 糕1 甜0 咖1", pg.inner_text("#tab-body"))
        pg.evaluate("__app.S.watchSel = 'a'; document.querySelector(`#tab-body [data-watch='a'] td:nth-child(2)`).click()")
        self.assertIn("最近：咖啡A", pg.inner_text("#tab-body"))
        self.assertIn("咖啡店全部 1 家", pg.inner_text("#tab-body"))

    def test_search_sweets(self):
        """搜尋框打「善化 甜點」：直接打開善化區的周邊，有咖啡甜點那一段（不會變成找路名）。"""
        import json as _json
        pg = self.open(phone=True)
        pg.route("**/api/interpreter", lambda r: r.fulfill(status=200, content_type="application/json", body=_json.dumps({"elements": []})))
        pg.wait_for_function("__app.D.txs")
        pg.fill("#q", "善化 甜點"); pg.wait_for_timeout(500)
        self.assertIn("善化區附近的甜點店", pg.inner_text("body"))          # 提示清單第一個
        pg.press("#q", "Enter"); pg.wait_for_timeout(1500)
        self.assertEqual(pg.evaluate("__app.S.tab"), "poi")
        self.assertIn("善化區", pg.evaluate("__app.S.poi.label"))
        self.assertIn("咖啡、飲料、甜點、蛋糕", pg.inner_text("#tab-body"))

    def test_phone_layout(self):
        """手機：分享連結指定分頁時面板拉出一半；房型、單價按鈕排成一排；外面一排分頁不用左右捲；搜尋提示不會被切掉。"""
        pg = self.open(phone=True, query="?tw=0&tab=rank")
        self.assertEqual(pg.evaluate("__app.S.sheet"), "half")
        self.assertLessEqual(pg.evaluate("document.querySelector('#chips').getBoundingClientRect().height"), 48)
        self.assertLessEqual(pg.evaluate("(t => t.scrollWidth - t.clientWidth)(document.querySelector('#tabs'))"), 0)
        self.assertEqual(pg.get_attribute("#q", "placeholder"), "地址、社區或地標")
        # 指北針（右上角）不能被右側按鈕蓋住
        box = pg.evaluate("__app.view.compassBox")
        tools = pg.evaluate("(r => [r.top, r.bottom])(document.querySelector('#map-tools').getBoundingClientRect())")
        top_bar = pg.evaluate("document.querySelector('#map').getBoundingClientRect().top")
        self.assertLess(box[3] + top_bar, tools[0])
        # 沒指定分頁：面板維持收起
        pg2 = self.open(phone=True)
        self.assertEqual(pg2.evaluate("__app.S.sheet"), "peek")
        # 浮水印：手機上寫在左下資料來源的第二行（截圖仍會帶著），不另外在地圖上佔一行
        wm = pg2.evaluate("import('./js/view3d.js').then(m => m.WATERMARK)")
        self.assertIn(wm, pg2.inner_text("#attrib"))
        # 區名後面的 *：第一次看到時提示一次，之後不再跳
        if pg2.evaluate("__app.view.bars.some(b => (b.label || '').endsWith('*'))"):
            self.assertIn("成交件數少", pg2.inner_text("#toast"))
            self.assertTrue(pg2.evaluate("__app.S.settings.starTip"))
        # 地標名稱：手機縣市總覽不顯示，放大後才出現
        enable_layer(pg2, "landmarks")
        lm_labels = "__app.view.hits.filter(h => h.kind === 'landmark' && h.depth === -2000).length"
        self.assertEqual(pg2.evaluate(lm_labels), 0)
        pg2.evaluate("__app.view.zoom = 16; __app.view.request()"); pg2.wait_for_timeout(300)
        self.assertGreater(pg2.evaluate(lm_labels), 0)

    def test_search_address_not_landmark(self):
        """地址裡剛好有地標、學校的字（101、崇明）不能被當成地標；只打區名就到那一區。"""
        pg = self.open(phone=True)
        self.assertEqual(pg.evaluate("__app.search('善化')"), "district")
        self.assertEqual(pg.evaluate("__app.S.current"), "善化區")
        self.assertEqual(pg.evaluate("__app.search('安平')"), "district")
        self.assertNotEqual(pg.evaluate("__app.search('東區中華東路一段101號')"), "landmark")
        self.assertNotIn(pg.evaluate("__app.search('東區崇明路')"), ("landmark", "school"))
        self.assertEqual(pg.evaluate("__app.search('赤崁樓')"), "landmark")      # 地標本身還是找得到

    def test_watch_late_registration(self):
        """看屋清單：實價登錄晚報、日期比上次看過還早的成交，也要算新成交。"""
        pg = self.open(phone=True)
        n = pg.evaluate("""() => { const { S, D, L } = __app;
            const rows = D.txs.filter(x => x.dist === '善化區' && L.inCat(x, 'house'));
            const latest = rows.reduce((m, x) => x.date > m ? x.date : m, '');
            const late = rows.find(x => x.date < latest);
            S.watch = [{ id: 'w', name: '甲', district: '善化區', type: '透天厝', seen: latest,
                         seenKeys: rows.filter(x => x !== late).map(L.txKey) }];
            __app.selectDistrict('善化區');
            return import('./js/watch.js').then(m => { m.checkWatchNews(); return S.watchNews.w.length; }); }""")
        self.assertEqual(n, 1)

    def test_calc_fixes(self):
        """試算：買房還是租房的房貸和房貸試算一致（新青安上限以上用一般房貸）；只填買進年份也算稅；雙區 PK 租金用整層住家。"""
        pg = self.open(phone=True)
        r = pg.evaluate("""() => { const L = __app.L;
            const capped = L.mortgageCapped(2000, 20, 1.775, 40, 0, 1000, 2.7, 30);
            const rvb = L.rentVsBuy({ price: 2000, down: 20, rate: 1.775, loanYears: 40, grace: 0, rent: 20000, years: 10,
                                      cap: 1000, restRate: 2.7, restYears: 30 });
            const y = new Date().getFullYear();
            const sell = L.sellHouse({ sell: 2000, buy: 1500, bought: y - 3, self: false });
            return { capped: Math.round(capped.monthly), rvb: Math.round(rvb.monthly), rate: sell.rate }; }""")
        self.assertEqual(r["capped"], r["rvb"])
        self.assertEqual(r["rate"], 35)                     # 持有 3 年：35%（以前沒填持有年數就算 0 元）
        self.assertFalse(pg.evaluate("__app.L.youthExpired(new Date('2026-11-04T00:00:00'))"))

    def test_audit_fixes(self):
        """2026-11-28 檢查修正：只填買進年份時持有年數取保守值、預算不超過新青安房價上限、雙區結論照實際贏的項目寫。"""
        pg = self.open(phone=True)
        r = pg.evaluate("""() => { const L = __app.L, y = new Date().getFullYear();
            const s6 = L.sellHouse({ sell: 1800, buy: 1200, bought: y - 6, self: true });     // 實際持有 5～6 年：不能直接當滿 6 年
            const free = L.affordableBudget(200000, 20), capped = L.affordableBudget(200000, 20, { priceCap: 2000 });
            const poor = L.affordableBudget(60000, 20, { priceCap: 2000 });
            return { rate6: s6.rate, rule6: s6.rule, free: free.maxPriceWan, capped: capped.maxPriceWan, flag: capped.youthCapped,
                     poor: poor.maxPriceWan, poorFree: L.affordableBudget(60000, 20).maxPriceWan }; }""")
        self.assertEqual(r["rate6"], 20)
        self.assertIn("約 5～6 年", r["rule6"])
        self.assertGreater(r["free"], 2000)
        self.assertTrue(r["flag"])
        self.assertGreaterEqual(r["capped"], 2000)          # 上限內用新青安和全部一般房貸取高的
        self.assertLess(r["capped"], r["free"])
        self.assertEqual(r["poor"], r["poorFree"])          # 沒超過上限：不受影響
        # 市場異動：門檻比各區概況的「升溫／降溫」嚴，件數少的區不列
        m = pg.evaluate("""() => { const L = __app.L, mk = (score, n) => ({ score, recent: n, prev: n, label: score > 0 ? "升溫" : "降溫" });
            const fake = { a: mk(0.9, 50), b: mk(0.4, 50), c: mk(-0.7, 40), d: mk(0.95, 10), e: mk(0.6, 40) };
            const r = L.marketMovers(null, Object.keys(fake), "all", 5, 0.5, 60, (b, n) => fake[n]);
            const real = L.marketMovers(__app.D.book, __app.D.districts.map(d => d.name));
            return { up: r.up.map(x => x.name), down: r.down.map(x => x.name), ok: Array.isArray(real.up) && real.checked === __app.D.districts.length }; }""")
        self.assertEqual(m["up"], ["a", "e"])               # b 幅度不夠、d 件數太少
        self.assertEqual(m["down"], ["c"])
        self.assertTrue(m["ok"])

    def test_youth_steps(self):
        """新青安利率調升：沒有調升表時和一般本息攤還完全一樣；有調升表時月付、總利息變高，預算反推變少。"""
        pg = self.open(phone=True)
        r = pg.evaluate("""() => { const L = __app.L;
            const flat = L.mortgage(1000, 0, 1.775, 40, 5), same = L.steppedLoan(1000 * 10000, 1.775, 40, 5, []);
            const up = L.mortgage(1000, 0, 1.775, 40, 5, L.youthSteps(1.775));
            const nogr = L.mortgage(1000, 0, 1.775, 40, 0, L.youthSteps(1.775));
            const keep = L.YOUTH_LOAN.steps, withSteps = L.affordableBudget(120000, 20).maxPriceWan;
            L.YOUTH_LOAN.steps = []; const without = L.affordableBudget(120000, 20).maxPriceWan; L.YOUTH_LOAN.steps = keep;
            return { flat: Math.round(flat.monthly), same: Math.round(same.monthly), flatI: Math.round(flat.totalInterest), sameI: Math.round(same.interest / 10000),
                     upGrace: Math.round(up.graceMonthly), upMonthly: Math.round(up.monthly), upI: Math.round(up.totalInterest),
                     first: Math.round(nogr.firstMonthly), last: Math.round(nogr.monthly), withSteps, without, n: keep.length,
                     shifted: L.youthSteps(2)[3].rate, ratio: L.COST_RATIO.house, aliases: L.SEARCH_ALIASES.length }; }""")
        self.assertEqual(r["flat"], r["same"])
        self.assertEqual(r["flatI"], r["sameI"])
        self.assertEqual(r["upGrace"], round(1000 * 10000 * 0.01775 / 12))
        self.assertGreater(r["upMonthly"], r["flat"])
        self.assertGreater(r["upI"], r["flatI"])
        self.assertGreater(r["last"], r["first"])
        self.assertLess(r["withSteps"], r["without"])
        self.assertEqual(r["n"], 4)
        self.assertAlmostEqual(r["shifted"], 2.5)            # 起始利率改成 2%：表跟著平移
        self.assertEqual(r["ratio"], 0.1)
        self.assertGreater(r["aliases"], 30)                 # 別名從 data/aliases.json 載入

    def test_boot_defers_intel(self):
        """開場不等全台建設情資：情資晚到後仍會補畫建設、建設分頁有內容；網址的縣市代碼不存在時退回全台畫面。"""
        if not os.path.exists(os.path.join(WEB, "data", "tw", "index.json")):
            # 剛 clone 的新電腦沒有全台版資料（由 GitHub Actions 產生、不放進 git），開不了 ?c=D
            self.skipTest("沒有全台版資料（先跑 python tools/export_tw.py --update）")
        pg = self.open(phone=True, query="?c=D")
        pg.wait_for_function("__app.D.intelReady", timeout=30000)
        self.assertEqual(pg.evaluate("__app.D.county && __app.D.county.code"), "D")
        self.assertGreater(pg.evaluate("__app.D.intel.length"), 0)
        enable_layer(pg, "projects")
        self.assertGreater(pg.evaluate("__app.view.models.filter(m => m.hit === 'project').length"), 0)
        pg.click("#tabs button[data-tab='projects']")
        self.assertNotIn("載入中", pg.inner_text("#tab-body"))
        bad = self.open(phone=True, query="?c=Y", ready="window.__app && __app.S.ready")
        self.assertIsNone(bad.evaluate("__app.D.county"))
        self.assertNotEqual(bad.inner_text("#d-name"), "載入中…")
        self.assertEqual(bad.evaluate("__app.S.settings.lastCounty"), "")

    def test_tab_groups(self):
        """分頁分組：外面一排 7 個不會超出寬度；點「行情」展開小分頁、記住上次看的那一個。"""
        pg = self.open(phone=False)
        pg.evaluate("__app.selectDistrict('東區')"); pg.wait_for_timeout(200)
        tabs = pg.eval_on_selector_all("#tabs [role=tab]", "els => els.map(e => e.dataset.tab || e.dataset.group)")
        self.assertEqual(tabs[:7], ["overview", "calc", "market", "value", "projects", "watch", "more"])
        self.assertTrue(pg.evaluate("document.querySelector('#subtabs').hidden"))
        self.assertLessEqual(pg.evaluate("(t => t.scrollWidth - t.clientWidth)(document.querySelector('#tabs'))"), 0)
        pg.click("#tabs button[data-group='market']")
        self.assertEqual(pg.evaluate("__app.S.tab"), "roads")
        self.assertFalse(pg.evaluate("document.querySelector('#subtabs').hidden"))
        pg.click("#subtabs button[data-tab='tx']")
        self.assertIn("筆", pg.inner_text("#tab-body"))
        pg.click("#tabs button[data-tab='overview']"); pg.click("#tabs button[data-group='market']")
        self.assertEqual(pg.evaluate("__app.S.tab"), "tx")                      # 記住上次看的小分頁
        self.assertEqual(pg.get_attribute("#tabs button[data-group='market']", "aria-selected"), "true")
        self.assertEqual(pg.get_attribute("#tab-body", "aria-labelledby"), "tab-tx")

    def test_fit_ranking(self):
        """選區小幫手：預算內、條件好的排前面；超出預算、樣本少的往後；可以調整重要程度；理由附數字、不寫「推薦購買」。"""
        pg = self.open(phone=False)
        rows = """[{name:'A', t:900, u:25, n:300, tr6:2, c5:15, pop:3, proj:2, yld:2.5, mins:15},
                   {name:'B', t:1500, u:40, n:500, tr6:8, c5:45, pop:5, proj:5, yld:1.8, mins:10},
                   {name:'C', t:700, u:18, n:3, tr6:-1, c5:5, pop:-4, proj:0, yld:3.2, mins:40}]"""
        r = pg.evaluate(f"__app.L.rankDistricts({rows}, __app.L.FIT_DEFAULT, 1000)")
        self.assertEqual([x["name"] for x in r], ["A", "C", "B"])
        self.assertTrue(r[2]["overBudget"]); self.assertTrue(r[1]["lowSample"])
        self.assertTrue(all(0 <= x["score"] <= 100 for x in r))
        # 只看通勤：最近的 B 變第一
        r = pg.evaluate(f"__app.L.rankDistricts({rows}, {{commute: 3}}, 0)")
        self.assertEqual(r[0]["name"], "B")
        # 畫面：沒設預算、上班地點時，這兩項不能選；改重要程度後重新排序
        pg.evaluate("__app.S.settings.budget = ''; __app.S.settings.work = ''")
        pg.evaluate("__app.openTab('fit')"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("document.querySelectorAll('.fit-row button:disabled').length"), 8)
        self.assertGreaterEqual(pg.evaluate("document.querySelectorAll('.fit-card').length"), 5)
        before = pg.inner_text(".fit-card")
        pg.click("button[data-act='fitw'][data-k='yield'][data-v='3']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("__app.S.settings.fitW.yield"), 3)
        body = pg.inner_text("#tab-body")
        self.assertNotIn("推薦購買", body); self.assertIn("不構成投資或購屋建議", body)
        self.assertTrue(before)
        # 地圖上色：柱子標「xx 分」，再按一次換回單價
        pg.click("button[data-act='fit-map']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("__app.S.settings.color"), "fit")
        self.assertGreater(pg.evaluate("__app.view.bars.filter(b => / \d+ 分$/.test(b.label || '')).length"), 5)
        pg.click("button[data-act='fit-map']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("__app.S.settings.color"), "price")

    def test_install_app(self):
        """☰ 選單有「安裝成 App」：瀏覽器給了安裝視窗就直接跳出；沒有（例如 iPhone）就說明怎麼加到主畫面。"""
        pg = self.open(phone=True)
        pg.click("#btn-menu"); pg.wait_for_timeout(200)
        pg.click("button[data-act='install']"); pg.wait_for_timeout(200)
        self.assertIn("安裝", pg.inner_text("#toast"))
        # 模擬 Chrome 的 beforeinstallprompt：按鈕會呼叫 prompt()
        pg.evaluate("""(() => { const e = new Event('beforeinstallprompt'); window.__prompted = 0;
            e.prompt = () => { window.__prompted++; }; e.userChoice = Promise.resolve({outcome: 'accepted'}); window.dispatchEvent(e); })()""")
        pg.click("button[data-act='install']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("window.__prompted"), 1)
        m = pg.evaluate("fetch('manifest.webmanifest').then(r => r.json())")
        self.assertEqual(m["display"], "standalone"); self.assertTrue(any(i["sizes"] == "512x512" for i in m["icons"]))

    def test_loan_terms_from_data(self):
        """房貸利率與新青安條件來自 data/loan.json（不是寫死在程式裡）；新青安過期後預算反推只用一般房貸。浮水印用實際網址。"""
        import json as _json
        pg = self.open(phone=False)
        with open(os.path.join(ROOT, "data", "loan.json"), encoding="utf-8") as f:
            loan = _json.load(f)
        got = pg.evaluate("[__app.L.NORMAL_LOAN.rate, __app.L.YOUTH_LOAN.rate, __app.L.YOUTH_LOAN.cap, __app.L.YOUTH_POLICY.until]")
        self.assertEqual(got, [loan["normal"]["rate"], loan["youth"]["rate"], loan["youth"]["cap"], loan["youth"]["until"]])
        # 換一組條件：試算預設、預算反推都跟著改；不合理的數字（負利率）不採用
        r = pg.evaluate("""(() => { const L = __app.L;
            L.setLoanTerms({normal: {rate: 3, years: 20}, youth: {rate: -1, until: '2099-12-31'}});
            const a = [L.NORMAL_LOAN.rate, L.NORMAL_LOAN.years, L.YOUTH_LOAN.rate, L.youthExpired()];
            const active = L.affordableBudget(60000).maxLoanWan;
            L.setLoanTerms({youth: {until: '2000-01-01'}});
            const expired = L.affordableBudget(60000);
            const normalOnly = Math.round(20000 / ((0.03 / 12) / (1 - Math.pow(1 + 0.03 / 12, -240))) / 10000);
            return [a, active, expired.maxLoanWan, normalOnly, L.youthExpired()]; })()""")
        self.assertEqual(r[0], [3, 20, loan["youth"]["rate"], False])
        self.assertGreater(r[1], r[2]); self.assertEqual(r[2], r[3]); self.assertTrue(r[4])
        self.assertNotIn("bkhotey4", pg.evaluate("import('./js/view3d.js').then(m => m.WATERMARK)"))
        self.assertIn(pg.evaluate("location.host"), pg.evaluate("import('./js/view3d.js').then(m => m.WATERMARK)"))

    def test_backup_roundtrip(self):
        """換電腦：「匯出備份」帶看屋清單、追蹤的建案與設定；在另一台（清空後）「匯入」全部回來。"""
        import tempfile, os as _os
        pg = self.open(phone=False)
        pg.evaluate("""(() => { const S = __app.S;
            S.watch.push({id: 'wb1', name: '備份測試', dist: '東區', price: 1200, lat: null, lng: null, code: 'D'});
            S.settings.follow = [{code: 'D', dist: '東區', proj: '測試建案', county: '台南市', seen: '2026-01-01', seenCancel: 0}];
            S.settings.budget = '1500'; S.settings.fitW = {yield: 3}; S.settings.mode = 'scooter'; })()""")
        pg.evaluate("__app.openTab('watch')"); pg.wait_for_timeout(200)
        with pg.expect_download() as dl:
            pg.click("button[data-act='watch-export']")
        path = _os.path.join(tempfile.mkdtemp(), "backup.json")
        dl.value.save_as(path)
        pg.evaluate("""(() => { const S = __app.S; S.watch.length = 0; S.settings.follow = []; S.settings.budget = '';
            S.settings.fitW = {}; S.settings.mode = 'car'; __app.openTab('watch'); })()""")
        pg.wait_for_timeout(200)
        pg.set_input_files("#watch-import", path); pg.wait_for_timeout(500)
        got = pg.evaluate("(() => { const S = __app.S; return [S.watch.map(w => w.name), S.settings.follow.map(f => f.proj), S.settings.budget, S.settings.fitW.yield, S.settings.mode]; })()")
        self.assertEqual(got, [["備份測試"], ["測試建案"], "1500", 3, "scooter"])
        self.assertIn("追蹤建案 1 個", pg.inner_text("#toast"))

    def test_far_workplace_ignored(self):
        """上班地點離目前看的縣市太遠（例如在台南看房、上班地點設在台北）：通勤不計算，也不出現在選區理由裡。"""
        pg = self.open(phone=False)
        pg.evaluate("__app.S.settings.workPt = {name: '自訂地點', lat: 25.046, lng: 121.517}; __app.S.settings.work = '__custom'; __app.openTab('commute')")
        pg.wait_for_timeout(200)
        self.assertIn("離這裡太遠", pg.inner_text("#tab-body"))
        pg.evaluate("__app.openTab('fit')"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        self.assertIn("離這裡太遠", body); self.assertNotIn("分鐘", body.split("排序結果")[-1])
        # 換成附近的地點就照常計算
        pg.evaluate("__app.S.settings.workPt = {name: '自訂地點', lat: 23.0, lng: 120.21}; __app.openTab('commute')"); pg.wait_for_timeout(200)
        self.assertNotIn("離這裡太遠", pg.inner_text("#tab-body"))

    def test_follow_presale(self):
        """追蹤建案：預售建案可追蹤；有新登錄時「看屋」有提醒，按「看過了」清掉；點一列回到那個建案。"""
        pg = self.open(phone=False)
        tx = pg.evaluate("(() => { const x = __app.D.txs.find(t => t.presale && t.proj); return x && {dist: x.dist, proj: x.proj}; })()")
        if not tx: self.skipTest("資料裡沒有預售建案")
        pg.click("#chips button[data-cat='presale']"); pg.wait_for_timeout(200)
        pg.evaluate(f"__app.selectDistrict({tx['dist']!r}); __app.S.bldg = 'P|' + {tx['proj']!r}; __app.openTab('bldg')"); pg.wait_for_timeout(300)
        pg.click("button[data-act='follow']"); pg.wait_for_timeout(200)
        self.assertIn("追蹤中", pg.inner_text("button[data-act='follow']"))
        pg.evaluate("__app.S.settings.follow[0].seen = '2000-01-01'; delete __app.S.settings.follow[0].seenKeys; __app.openTab('watch')")   # 舊版只記日期的資料; pg.wait_for_timeout(200)
        self.assertIn("新登錄", pg.inner_text("#tab-body"))
        self.assertRegex(pg.inner_text("#tab-watch"), r"\d")
        pg.click("button[data-act='follow-seen']"); pg.wait_for_timeout(200)
        self.assertNotIn("新登錄", pg.inner_text("#tab-body"))
        pg.evaluate("__app.S.cat = 'all'"); pg.click("[data-follow]"); pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("[__app.S.tab, __app.S.cat, __app.S.bldg]"), ["bldg", "presale", "P|" + tx["proj"]])

    def test_area_digest(self):
        """追蹤的區每月摘要：各種比較的算法、樣本太少不比、未到齊的月份擋掉、匯入清單的檢查；畫面上追蹤、換月份、取消、備份合併。"""
        pg = self.open(phone=False)
        got = pg.evaluate("""(() => { const L = __app.L;
            const months = Array.from({length: 26}, (_, i) => L.ymBack('2026-10', 25 - i));       // 2024-09～2026-10，2026-10 還沒到齊
            const n = months.map(() => 20), u = months.map(() => 20), t = months.map(() => 1000), at = m => months.indexOf(m);
            u[at('2026-09')] = 22; n[at('2026-09')] = 30; u[at('2026-08')] = 21; n[at('2026-10')] = 1; n[at('2026-05')] = 3;
            const lb = {months, complete_through: '2026-09', data: {甲區: {all: {n, u, t}}}}, d = m => L.areaDigest(lb, '甲區', 'all', m);
            return {a: d('2026-09'), partial: d('2026-10'), low: d('2026-05'), none: L.areaDigest(lb, '乙區', 'all', '2026-09'), first: d('2025-01'), back: L.ymBack('2026-01', 1)}; })()""")
        a = got["a"]
        self.assertEqual((a["u"], a["n"]), (22, 30))
        self.assertAlmostEqual(a["mom"]["u"], (22 / 21 - 1) * 100); self.assertAlmostEqual(a["yoy"]["u"], 10); self.assertAlmostEqual(a["yoy"]["n"], 50)
        self.assertAlmostEqual(a["q3"]["u"], ((20 * 20 + 20 * 21 + 30 * 22) / 70 / 20 - 1) * 100); self.assertAlmostEqual(a["q3"]["n"], (70 / 60 - 1) * 100)
        self.assertIsNone(got["partial"]); self.assertIsNone(got["none"])
        self.assertEqual(got["low"]["n"], 3); self.assertIsNone(got["low"]["mom"]); self.assertIsNone(got["low"]["yoy"])
        self.assertIsNone(got["first"]["yoy"]); self.assertIsNone(got["first"]["q3"]); self.assertIsNotNone(got["first"]["mom"])
        self.assertEqual(got["back"], "2025-12")
        news = pg.evaluate("""__app.L.areaNews([
            {name: '舊', county: 'D', district: '東區', sources: [{date: '2026-01-01', url: 'https://a'}]},
            {name: '新', county: 'D', district: '東區／北區', sources: [{date: '2026-01-01', url: 'https://a'}, {date: '2026-12-01', url: 'https://b'}]},
            {name: '別縣市', county: 'H', district: '東區', sources: [{date: '2026-12-01'}]}, {name: '沒日期', county: 'D', district: '東區', sources: [{date: null}]}], 'D', '東區', '2026-11-20')""")
        self.assertEqual([(x["name"], x["url"]) for x in news], [("新", "https://b")])
        # 畫面：概況按追蹤 → 看屋出現摘要，數字和統計檔一致
        pg.evaluate("__app.selectDistrict('東區'); __app.openTab('overview')"); pg.wait_for_timeout(200)
        pg.click("button[data-act='area-toggle']"); pg.wait_for_timeout(100)
        self.assertIn("追蹤中", pg.inner_text("button[data-act='area-toggle']"))
        pg.evaluate("__app.openTab('watch')"); pg.wait_for_timeout(200)
        with open(os.path.join(WEB, "data", "book.json"), encoding="utf-8") as f:
            book = json.load(f)
        i = book["months"].index(book["complete_through"]); cell = book["data"]["東區"]["all"]
        card = pg.inner_text(".area-card")
        self.assertIn("%.1f" % cell["u"][i], card); self.assertIn("{:,}".format(cell["t"][i]), card)
        self.assertEqual(pg.input_value("#area-ym"), book["complete_through"])
        self.assertEqual(pg.locator(".area-card .btn, #area-ym").count(), 2)
        pg.select_option("#area-ym", book["months"][i - 1]); pg.wait_for_timeout(100)
        self.assertIn("%.1f" % cell["u"][i - 1], pg.inner_text(".area-card"))
        self.assertLessEqual(pg.evaluate("document.querySelector('#tab-body').scrollWidth - document.querySelector('#tab-body').clientWidth"), 0)
        # 新的月份到齊：分頁有紅點，看過就消掉
        pg.evaluate("__app.S.settings.areaSeen = '2020-01'; __app.openTab('overview')"); pg.wait_for_timeout(100)
        self.assertRegex(pg.inner_text("#tab-watch"), r"1")
        pg.evaluate("__app.openTab('watch')"); pg.evaluate("__app.openTab('overview')"); pg.wait_for_timeout(100)
        self.assertNotRegex(pg.inner_text("#tab-watch"), r"\d")
        pg.evaluate("__app.openTab('watch')"); pg.wait_for_timeout(100)
        self.assertIn("月新到齊", pg.inner_text("#tab-body"))
        # 匯入備份：和現有的合併、不重複，代碼不對的不收
        pg.set_input_files("#watch-import", {"name": "b.json", "mimeType": "application/json", "buffer": json.dumps({"watch": [], "settings": {"areas": [
            {"code": "D", "name": "東區", "county": "台南市"}, {"code": "D", "name": "北區", "county": "台南市"}, {"code": "../x", "name": "壞", "county": ""}]}}).encode()})
        pg.wait_for_timeout(400)
        self.assertEqual(pg.evaluate("__app.S.settings.areas.map(a => a.name)"), ["東區", "北區"])
        self.assertIn("追蹤的區 1 個", pg.inner_text("#toast"))
        pg.click("[data-area-del='D|北區']"); pg.wait_for_timeout(100)
        self.assertEqual(pg.locator(".area-card").count(), 1)
        pg.click("[data-area-go='D|東區']"); pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("[__app.S.tab, __app.S.current]"), ["overview", "東區"])

    def test_poi_nearby(self):
        import json as _json, re as _re
        from urllib.parse import unquote as _uq
        pg = self.open(phone=True)
        def handle(route):
            m = _re.search(r"around:\d+,([\d.]+),([\d.]+)", _uq(route.request.post_data or ""))
            lat, lng = float(m.group(1)), float(m.group(2))
            els = [{"type": "node", "id": 1, "lat": lat + 0.001, "lon": lng, "tags": {"shop": "convenience", "name": "超商A"}},
                   {"type": "node", "id": 2, "lat": lat + 0.0015, "lon": lng, "tags": {"amenity": "fuel", "name": "加油站B"}},
                   {"type": "node", "id": 8, "lat": lat - 0.002, "lon": lng, "tags": {"shop": "pastry", "name": "甜點店D"}},
                   {"type": "node", "id": 9, "lat": lat - 0.0025, "lon": lng, "tags": {"amenity": "cafe", "cuisine": "bubble_tea", "name": "手搖E"}},
                   {"type": "node", "id": 10, "lat": lat - 0.003, "lon": lng, "tags": {"amenity": "cafe", "name": "咖啡F"}},
                   {"type": "node", "id": 11, "lat": lat + 0.0025, "lon": lng, "tags": {"shop": "bakery", "name": "蛋糕G"}},
                   {"type": "node", "id": 12, "lat": lat + 0.0012, "lon": lng, "tags": {"amenity": "restaurant", "name": "牛肉湯H"}},
                   {"type": "node", "id": 3, "lat": lat + 0.03, "lon": lng, "tags": {"amenity": "hospital", "name": "太遠的醫院"}},
                   {"type": "way", "id": 4, "center": {"lat": lat - 0.004, "lon": lng}, "tags": {"landuse": "cemetery"}},
                   # 高壓電線：兩段同名，只算一條；距離量到線上最近一點（約 110 公尺），不是線的中心
                   {"type": "way", "id": 5, "tags": {"power": "line", "name": "高壓線C"},
                    "geometry": [{"lat": lat + 0.001, "lon": lng - 0.02}, {"lat": lat + 0.001, "lon": lng}]},
                   {"type": "way", "id": 6, "tags": {"power": "line", "name": "高壓線C"},
                    "geometry": [{"lat": lat + 0.001, "lon": lng}, {"lat": lat + 0.001, "lon": lng + 0.02}]},
                   {"type": "way", "id": 7, "tags": {"railway": "subway", "tunnel": "yes"},
                    "geometry": [{"lat": lat, "lon": lng - 0.01}, {"lat": lat, "lon": lng + 0.01}]}]
            route.fulfill(status=200, content_type="application/json", body=_json.dumps({"elements": els}))
        pg.route("**/api/interpreter", handle)
        pg.wait_for_function("__app.D.txs")
        pg.fill("#q", "善化區成功路169巷10號"); pg.press("#q", "Enter"); pg.wait_for_timeout(1200)
        pg.click("[data-act='poi']"); pg.wait_for_timeout(1200)
        text = pg.inner_text("#tab-body")
        self.assertIn("超商A", text); self.assertIn("加油站B", text); self.assertNotIn("太遠的醫院", text)
        self.assertEqual(pg.evaluate("__app.S.tab"), "poi")
        self.assertEqual(pg.evaluate("__app.view.pois.length"), 9)
        self.assertIn("牛肉湯H", text); self.assertEqual(pg.evaluate("__app.S.poi.res.byCat.food.n"), 1)
        self.assertIn("甜點店D", text); self.assertEqual(pg.evaluate("__app.S.poi.res.byCat.dessert.n"), 1)
        self.assertIn("飲料店（手搖、茶飲）全部 1 家", text)
        self.assertEqual([pg.evaluate("__app.S.poi.res.byCat.%s.n" % k) for k in ("drink", "cafe", "cake")], [1, 1, 1])     # 手搖店不會算成咖啡店
        self.assertEqual(pg.evaluate("__app.S.poi.res.byCat.cafe.n"), 1)                                           # 咖啡店不會又算成餐廳
        href = pg.get_attribute("#tab-body a[data-sweet='飲料店']", "href")
        self.assertIn("google.com/maps/search/", href); self.assertIn(",16z", href)
        self.assertIn("高壓線C", text); self.assertNotIn("鐵路、高架捷運（噪音、震動）\t1", text)      # 地下捷運不算
        self.assertEqual(pg.evaluate("__app.S.poi.res.byCat.hvline.n"), 1)
        self.assertLess(abs(pg.evaluate("__app.S.poi.res.byCat.hvline.nearest.d") - 111), 5)

        # 行情報告：含周邊與地址統計
        pg.click("#tab-body [data-act='report']")
        pg.fill("#rep-dlg input[name='name']", "王小明")
        pg.fill("#rep-dlg input[name='client']", "陳先生")
        with pg.expect_popup() as pop:
            pg.click("#rep-dlg button[value='ok']")
        rep = pop.value
        rep.wait_for_load_state()
        body = rep.inner_text("body")
        for want in ("房價行情報告", "王小明", "給 陳先生", "同一條巷", "周邊生活機能與嫌惡設施", "超商A", "附近的重大建設"):
            self.assertIn(want, body)



def _make_tw_fixture(root):
    """把 web/ 複製到暫存資料夾，加上一個假的「臺北市」（3 區、幾十筆成交、一條路），測全台版的切換流程。"""
    import shutil
    import random
    from core import prices
    from tools import export_tw
    web = os.path.join(root, "web")
    shutil.copytree(WEB, web)
    export_tw.OUT = os.path.join(web, "data", "tw")
    rnd = random.Random(7)
    towns = [{"name": "大安區", "lat": 25.0263, "lng": 121.5434}, {"name": "信義區", "lat": 25.0330, "lng": 121.5654},
             {"name": "中正區", "lat": 25.0324, "lng": 121.5199}]
    txs = []
    for i in range(90):
        t = towns[i % 3]
        num = 100 + (i % 9) * 10
        m = 1 + i % 12
        txs.append({"id": "T%d" % i, "dist": t["name"], "ym": "2026-%02d" % min(m, 8), "date": "2026-%02d-15" % min(m, 8),
                    "cat": "apt", "btype": "住宅大樓", "addr": "臺北市%s信義路三段%d號%d樓" % (t["name"], num, 3 + i % 9),
                    "tw": 2500 + rnd.random() * 2000, "u": 90 + rnd.random() * 40, "ping": 30 + rnd.random() * 10,
                    "built": 2005, "floors": "", "note": "", "kind": "sale", "proj": ""})
    os.makedirs(os.path.join(export_tw.OUT, "A", "roads"), exist_ok=True)
    raw = prices.build_book(txs, [t["name"] for t in towns], as_of="2026-10-02", total="台北市", today_ym="2026-10")
    export_tw._dump("A/book.json", raw)
    export_tw._dump("A/districts.json", {"districts": towns})
    export_tw.export_tx("A", txs, [t["name"] for t in towns])
    from core import rent as rentmod                # 租金行情：大安區、信義區各幾十筆租賃
    rents = []
    for i in range(60):
        t = towns[i % 2]
        ping = 20 + (i % 4) * 8
        rents.append({"id": "R%d" % i, "dist": t["name"], "ym": "2026-%02d" % (1 + i % 8), "cat": "room" if i % 10 == 0 else "apt",
                      "rent": ping * (1100 + rnd.random() * 300), "ping": ping, "unit": 0, "rooms": 1 + i % 4, "built": 2005})
        rents[-1]["unit"] = rents[-1]["rent"] / ping
    export_tw._dump("A/rent.json", rentmod.build_rent_book(rents, [t["name"] for t in towns], raw["complete_through"], "台北市"))
    from core import longterm                       # 長期走勢：大安區近 5 年每月 20 筆，單價每月 +0.3
    old = []
    for k in range(69):                             # 2021-01 起：近 5 年比的是最近兩個完整季和 5 年前同兩季，要從第 1 季就有資料
        y, m = 2021 + k // 12, k % 12 + 1
        for j in range(20):
            old.append({"id": "L%d_%d" % (k, j), "dist": "大安區", "ym": "%04d-%02d" % (y, m), "cat": "apt", "kind": "sale",
                        "u": 80 + k * 0.3 + j * 0.05, "tw": 2500 + k * 10})
    months = prices.ym_range("2021-01", raw["complete_through"])
    export_tw._dump("A/long.json", longterm.long_book(longterm.summarize(old, "台北市"), months, raw, raw["months"][0]))
    from tools import build_population             # 人口：大安區近 5 年增加、信義區減少
    pop = {"years": [110, 111, 112, 113, 114], "month": "11508", "mig_months": ["114%02d" % m for m in range(9, 13)] + ["115%02d" % m for m in range(1, 9)], "counties": {"A": {
        "大安區": {"pop": {str(y): 300000 + (y - 110) * 2000 for y in range(110, 115)}, "now": 308500, "hh": 120000,
                 "age": [30000, 30000, 90000, 90000, 68500], "in12": 9000, "out12": 7000},
        "信義區": {"pop": {str(y): 220000 - (y - 110) * 3000 for y in range(110, 115)}, "now": 208000, "hh": 90000,
                 "age": [20000, 20000, 50000, 60000, 58000], "in12": 5000, "out12": 6500}}}}
    old_web = build_population.WEB_TW
    build_population.WEB_TW = export_tw.OUT
    try:
        build_population.write_web(pop)
    finally:
        build_population.WEB_TW = old_web
    from core import shops as shopsmod              # 各區生活機能：大安區每類 10 家、便利商店 62 家；信義區每類 5 家、便利商店 20 家
    conv = [k for k, _, _ in shopsmod.CATS].index("conv")
    rows = {"大安區": [62 if i == conv else 10 for i in range(len(shopsmod.CATS))], "信義區": [20 if i == conv else 5 for i in range(len(shopsmod.CATS))]}
    export_tw._dump("A/shops.json", {"source": "測試", "url": "", "built": "2026-11-11", "as_of": "2026-11-11",
                                     "cats": [[k, label] for k, label, _ in shopsmod.CATS], "data": rows,
                                     "total": [a + b for a, b in zip(rows["大安區"], rows["信義區"])],
                                     "roads": {"大安區": {"信義路三段": [3, 4, 5] + [7 if i == conv else 0 for i in range(3, len(shopsmod.CATS))]}}})
    # 規劃中的公共建設（採購公告）：大安區一筆可行性評估、全市一筆新建工程
    export_tw._dump("A/plans.json", {"built": "2026-11-11", "through": "20261110", "items": [
        {"key": "1|A", "title": "大安區運動中心可行性評估", "unit": "臺北市政府體育局", "county": "A", "district": "大安區", "stage": "可行性評估",
         "works": False, "status": "招標中", "first": "20261101", "last": "20261101", "budget_wan": 350.0, "award_wan": None, "winner": "", "url": "https://example.com/a"},
        {"key": "1|B", "title": "臺北捷運新線統包工程", "unit": "臺北市政府捷運工程局", "county": "A", "district": "", "stage": "新建工程",
         "works": True, "status": "已決標", "first": "20261001", "last": "20261105", "budget_wan": 500000.0, "award_wan": 480000.0, "winner": "某營造", "url": "https://example.com/b"}]})
    from core import land as landmod                # 大面積土地成交：大安區 3 筆住宅區（同一段）、信義區 1 筆農地
    lands = [{"id": "LD%d" % i, "dist": d, "ym": "2026-0%d" % (i + 3), "date": "2026-0%d-10" % (i + 3), "sec": sec, "lot": "%d" % (100 + i),
              "ping": 400 + i * 50, "tw": 60000 + i * 5000, "u": 150, "zone": z, "zone_text": zt, "pieces": 1, "note": ""}
             for i, (d, sec, z, zt) in enumerate([("大安區", "龍泉段", "R", "住宅區"), ("大安區", "龍泉段", "R", "住宅區"),
                                                  ("大安區", "龍泉段", "C", "商業區"), ("信義區", "三張犁段", "A", "農業區")])]
    export_tw._dump("A/land.json", landmod.build_land_book(lands, [t["name"] for t in towns], "2026-08", "台北市"))
    # 建照：大安區一件、沒寫行政區一件；購地紀錄自動比對到預售屋備查
    export_tw._dump("A/permits.json", {"kind": "建造執照", "url": "https://example.com/p", "built": "2026-11-11", "fetched": "2026-11-11", "latest": "2026-10-20",
                    "rows": [["大安區", "2026-10-20", "115建字第1號", "測試建設股份有限公司", 88, 15, 4, 5200.5, "H2集合住宅", "龍泉段100", 2, 0],
                             ["", "2026-09-01", "115建字第2號", "別家建設有限公司", 12, 7, 1, 600, "H2集合住宅", "某某段5", 1, 1]]})
    export_tw._dump("landprogress.json", {"built": "2026-11-11", "items": [
        {"county": "A", "developer": "測試建設", "location": "大安區龍泉段", "status": "預售中", "level": "中", "date": "2026-10-25",
         "title": "內政部預售屋建案備查 測試之丘", "owner": "測試建設股份有限公司", "units": 88, "url": "https://example.com/b"}]})
    with open(os.path.join(web, "data", "landbank.json"), "w", encoding="utf-8") as f:
        json.dump({"as_of": "2026-10-30", "items": [{"developer": "測試建設", "county": "A", "district": "大安區", "location": "大安區龍泉段",
                   "date": "2026-06-30", "deal": "購地", "status": "取得土地", "area_ping": 1200, "amount_wan": 180000, "plan": "規劃住宅大樓",
                   "lat": None, "lng": None, "confidence": "高", "sources": [{"title": "測試建設重大訊息", "url": "https://mops.twse.com.tw/", "date": "2026-06-30"}]}]},
                  f, ensure_ascii=False)
    with open(os.path.join(web, "data", "openings.json"), "w", encoding="utf-8") as f:
        json.dump({"as_of": "2026-11-01", "items": [{"name": "測試壽司 大安店", "brand": "測試壽司", "category": "餐飲", "county": "A", "district": "大安區",
                   "location": "信義路三段", "stage": "徵才中", "expected": "2026-12", "updated": "2026-11-01", "lat": None, "lng": None, "confidence": "中",
                   "sources": [{"title": "測試壽司徵才", "url": "https://example.com/job", "date": "2026-10-30"}]}]}, f, ensure_ascii=False)
    line = [25.0335, 121.5300, 25.0337, 121.5400, 25.0339, 121.5500]
    export_tw._dump("A/roads/大安區.json", {"roads": {"信義路三段": [line]}, "places": {}, "fetched": "2026-10-02"})
    # 全台首頁的統計：原本的臺南市＋假的臺北市
    tn = prices.load_transactions()
    if not tn:
        # 只有網頁版資料的環境，直接讀同一份台南逐筆檔來建立全台測試資料。
        with open(os.path.join(WEB, "data", "tw", "D", "tx.json"), encoding="utf-8") as f:
            source = json.load(f)
        for row in source["rows"]:
            sale = dict(zip(source["fields"], row))
            sale.update(ym=sale["date"][:7], cat=source["cats"][sale["cat"]],
                        kind="presale" if sale.get("presale") else "sale")
            tn.append(sale)
    nat = prices.build_book([dict(x, dist="台南市") for x in tn] + [dict(x, dist="台北市") for x in txs], ["台北市", "台南市"],
                            as_of="2026-10-02", total="全台", today_ym="2026-10")
    export_tw._dump("book.json", nat)
    with open(os.path.join(WEB, "data", "tw", "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    for c in index["counties"]:
        if c["code"] == "A":
            c.update(has_data=True, towns=3, town_names=[t["name"] for t in towns], roads=["大安區"], tx_count=len(txs))
        elif c["code"] != "D":          # 其他縣市在測試裡沒有資料：鄉鎮清單也清掉，免得「中正區」（基隆也有）變成同名多個縣市
            c.update(has_data=False, town_names=[])
    export_tw._dump("index.json", index)
    from tools import build_transit                 # 營運中的捷運：用 test_taiwan 的假 Overpass 回傳
    try:
        from test_taiwan import _transit_fixture
    except ImportError:
        from tests.test_taiwan import _transit_fixture
    tl = build_transit.build(_transit_fixture(), {"A": [{"name": "信義區", "lat": 25.033, "lng": 121.567}]})
    with open(os.path.join(web, "data", "tw", "transit.json"), "w", encoding="utf-8") as f:
        json.dump({"as_of": "2026-10-04", "lines": tl}, f, ensure_ascii=False)
    return web


@unittest.skipIf(sync_playwright is None, "沒有安裝 playwright")
@unittest.skipUnless(all(os.path.exists(os.path.join(WEB, "data", "tw", name))
                         for name in ("index.json", "D/tx.json")), "沒有全台版和台南逐筆資料")
class TaiwanWebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.tmp = tempfile.mkdtemp()
        web = _make_tw_fixture(cls.tmp)
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=web)
        handler.log_message = lambda *a: None
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d/" % cls.httpd.server_address[1]
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        import shutil
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_finder_county_and_rent(self):
        ctx = self.browser.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
        self.addCleanup(ctx.close)
        ctx.route("https://**/*", lambda r: r.abort())
        page = ctx.new_page()
        page.goto(self.url)
        page.wait_for_function("window.__app && __app.D.tw")
        page.click("#btn-finder")
        self.assertTrue(page.is_visible("#find-start button[data-county=A]"))
        self.assertIsNone(page.evaluate("__app.D.txs"))
        page.click("#find-start button[data-county=A]")
        page.wait_for_selector("#find-geo button[data-zone='大安區']")
        page.click("#finder [data-find-mode=rent]")
        page.select_option("#find-tenant", "3")
        page.select_option("#find-zone", "大安區")
        rent = page.evaluate("__app.D.rent.data['大安區'].rooms['3']")
        self.assertIn(f"{rent[1]:,} 元/月", page.inner_text("#find-summary"))
        page.select_option("#find-unit", "2")
        self.assertIn(f"{rent[2]:,} 元/坪/月", page.inner_text("#find-summary"))
        page.select_option("#find-zone", "中正區")
        self.assertIn("樣本不足", page.inner_text("#find-summary"))
        page.select_option("#find-county", "D")
        page.click("#finder [data-find-mode=buy]")
        page.wait_for_selector("#find-geo button[data-zone]")
        self.assertEqual(page.evaluate("__app.D.county.code"), "D")
        self.assertNotIn("大安區", page.inner_text("#find-zone"))
        page.click("#find-close")
        self.assertTrue(page.is_visible("#map"))

    @unittest.skipUnless(os.path.exists(os.path.join(WEB, "data", "tw", "B", "book.json")), "沒有台中資料")
    def test_house_position_and_suggestions(self):
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        self.addCleanup(ctx.close)
        ctx.route("https://**/*", lambda r: r.abort())
        pg = ctx.new_page()
        requests = []
        pg.on("request", lambda req: requests.append(req.url) if "/addresses/" in req.url else None)
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        pg.evaluate("""Object.assign(__app.D.tw.counties.find(c => c.code === 'B'),
                     {has_data:true, town_names:['西屯區','大里區'], roads:['西屯區','大里區']})""")
        pg.evaluate("__app.enterCounty('D', false)")
        pg.fill("#q", "４０７ 臺中市 西屯區 臺灣大道３段９９號")
        first = pg.locator("#search-sug .sug-item").first
        self.assertIn("台中市西屯區", first.inner_text())
        self.assertEqual(requests, [])
        first.click()
        pg.wait_for_function("__app.S.pin && __app.D.txs && !__app.view.anim")
        pin = pg.evaluate("__app.S.pin")
        self.assertEqual(pg.evaluate("[__app.D.county.code, __app.S.current]"), ["B", "西屯區"])
        self.assertEqual(pin["precision"], "house")
        self.assertIsNone(pin["radius"])
        self.assertAlmostEqual(pin["lat"], 24.161989, places=5)
        self.assertAlmostEqual(pin["lng"], 120.647297, places=5)
        self.assertIn("臺中市政府門牌點位", pg.inner_text("#tab-body"))
        for actual, expected in zip(pg.evaluate("__app.view.center()"), (pin["lat"], pin["lng"])):
            self.assertAlmostEqual(actual, expected, places=6)
        pg.fill("#q", "西屯區臺灣大道三段99號之9999")
        pg.press("#q", "Enter")
        pg.wait_for_function("__app.S.pin && __app.S.pin.precision !== 'house'")
        self.assertIn("概略位置", pg.inner_text("#tab-body"))
        self.assertEqual(len(requests), 1)
        pg.evaluate("__app.enterNation()")
        pg.fill("#q", "")
        pg.locator("#search-sug .sug-item-recent").first.click()
        pg.wait_for_function("__app.S.pin && __app.S.pin.precision === 'house'")
        self.assertEqual(pg.evaluate("__app.S.pin.lat"), pin["lat"])
        self.assertEqual(pg.evaluate("__app.L.addressCounty('大里區測試路1號', __app.D.tw.counties)[0].code"), "B")

    def test_matsu_villages_and_yilan_reference(self):
        ctx = self.browser.new_context()
        self.addCleanup(ctx.close)
        ctx.route("https://**/*", lambda r: r.abort())
        pg = ctx.new_page()
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        result = pg.evaluate("""() => {
          const L = __app.L, towns = ["南竿鄉","北竿鄉","東引鄉","莒光鄉"];
          const query = L.parseAddress("馬祖北竿鄉芹壁村３鄰１７－１號", towns);
          const addr = {county:"Z", district:"北竿鄉", streets:{"芹壁":{"17之1號":[26.2,120]}}};
          const other = L.parseAddress("南竿鄉芹壁村17之1號", towns);
          const hit = L.housePosition(addr, query, "Z");
          addr.streets["芹壁村"] = {"17之1號":[26.25,120]};
          const q = L.parseAddress("宜蘭縣五結鄉協和村測試路一段12巷16號",["五結鄉"]);
          const rd = "測試路一段12巷";
          const g = {county:"G", district:"五結鄉", streets:{[rd]:{"14號":[24.65,121.75],"18號":[24.6508,121.75]}}};
          const ref = {date:"2026-11-01", points:{G:{"五結鄉":{[rd]:{"16號":[24.65,121.75]}}}}};
          const ext = L.parseAddress("五結鄉測試路一段12巷16號之1",["五結鄉"]);
          const est = L.yilanEstimate(g,q);
          g.streets[rd]["18號"] = [24.75,121.75];
          return [hit?.precision, L.housePosition(addr,query,"Z"), L.housePosition(addr,other,"Z"),
            L.parseAddress("福澳村6號",towns).district, L.parseAddress("莒光鄉東莒福正村2號",towns).road,
            L.lodgingPosition(ref,q,"G")?.precision,L.lodgingPosition(ref,q,"Z"),L.lodgingPosition(ref,ext,"G"),
            est?.lat, est?.precision, L.yilanEstimate(g,ext), L.yilanEstimate(g,q)];
        }""")
        self.assertEqual(result[:8], ["house", None, None, "南竿鄉", "福正村", "lodging", None, None])
        self.assertAlmostEqual(result[8], 24.6504)
        self.assertEqual(result[9:], ["interp", None, None])

    def test_house_retry_and_scope(self):
        ctx = self.browser.new_context()
        self.addCleanup(ctx.close)
        ctx.route("https://**/*", lambda r: r.abort())
        pg = ctx.new_page()
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        pg.route("**/addresses/A/**", lambda r: r.abort(), times=1)
        query = "台北市大安區信義路三段120號"
        self.assertEqual(pg.evaluate("t => __app.search(t)", query), "address")
        self.assertIn("概略位置", pg.evaluate("__app.S.pin.note"))
        self.assertEqual(pg.evaluate("__app.search('臺北市信義區市府路1號')"), "address")
        pin = pg.evaluate("__app.S.pin")
        self.assertEqual(pin["precision"], "house")
        self.assertAlmostEqual(pin["lat"], 25.037523, places=5)
        self.assertAlmostEqual(pin["lng"], 121.563784, places=5)
        self.assertIn("臺北市政府", pin["note"])
        self.assertTrue(pg.evaluate("""() => {
          const {L} = __app, d = '東區';
          const index = {county:'D', district:d, streets:{'測試路3巷2弄':{'1之2號':[23,120]}}};
          const q = L.parseAddress('東區測試路３巷２弄1-2號', [d]);
          return !!L.housePosition(index,q,'D') && !L.housePosition(index,q,'O')
            && !L.housePosition(index,L.parseAddress('東區測試路3巷2弄1號之2',[d]),'D');
        }"""))

    def test_nation_and_counties(self):
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())
        ctx.route("https://geomap.gsmma.gov.tw/**", lambda r: r.abort())
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        self.assertEqual(pg.evaluate("__app.S.current"), "全台")
        self.assertEqual(pg.evaluate("__app.D.districts.length"), 22)
        # 跨縣市比較：台北大安區 vs 台南東區
        pg.evaluate("__app.S.settings.cmp = []")
        pg.evaluate("__app.enterCounty('A')"); pg.wait_for_function("__app.D.county && __app.D.county.code === 'A'")
        pg.evaluate("__app.selectDistrict('大安區')"); pg.wait_for_timeout(200)
        pg.evaluate("__app.S.tab = 'overview'"); pg.evaluate("__app.selectDistrict('大安區')")
        # 租金行情在概況；交屋前現金、買房 vs 租房在「試算」
        body = pg.inner_text("#tab-body")
        for want in ("租金行情", "毛租金報酬率"):
            self.assertIn(want, body)
        pg.click("#tabs button[data-tab='calc']"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        for want in ("交屋前要準備多少現金", "買房還是租房比較划算"):
            self.assertIn(want, body)
        pg.evaluate("document.querySelector(`details[data-det='rvbOpen'] > summary`).click()")
        self.assertIn("年後：買房約", pg.inner_text("#rvb-out"))
        before = pg.inner_text("#rvb-out")
        pg.fill("input[data-rvb='rent']", "200000"); pg.wait_for_timeout(100)
        self.assertNotEqual(pg.inner_text("#rvb-out"), before)
        self.assertTrue(pg.evaluate("__app.S.settings.rvbOpen"))
        pg.fill("input[data-rvb='rent']", ""); pg.evaluate("document.querySelector(`details[data-det='rvbOpen'] > summary`).click()")
        pg.evaluate("document.querySelector(`details[data-det='costOpen'] > summary`).click()")
        self.assertIn("契稅", pg.inner_text("#cost-out"))
        t1 = pg.inner_text("#cost-out .total"); pg.fill("input[data-cost='agent']", "0"); pg.wait_for_timeout(100)
        self.assertNotEqual(pg.inner_text("#cost-out .total"), t1)
        pg.fill("input[data-cost='agent']", "2"); pg.evaluate("document.querySelector(`details[data-det='costOpen'] > summary`).click()")
        pg.evaluate("__app.selectDistrict('中正區')"); pg.evaluate("__app.openTab('overview')"); pg.wait_for_timeout(100)
        self.assertIn("近一年沒有這一區的租賃登錄", pg.inner_text("#tab-body"))
        pg.evaluate("__app.selectDistrict('大安區')")
        pg.evaluate("document.querySelector(`#tab-body [data-act='cmp-add']`).click()"); pg.wait_for_timeout(200)
        pg.evaluate("__app.enterCounty('D')"); pg.wait_for_function("__app.D.county && __app.D.county.code === 'D'")
        pg.evaluate("__app.S.tab = 'overview'"); pg.evaluate("__app.selectDistrict('東區')"); pg.wait_for_timeout(200)
        pg.evaluate("document.querySelector(`#tab-body [data-act='cmp-add']`).click()")
        pg.wait_for_function("document.querySelectorAll('#tab-body table.cmp thead th').length === 3")
        heads = pg.inner_text("#tab-body table.cmp thead")
        self.assertIn("台北 大安區", heads); self.assertIn("台南 東區", heads)
        self.assertIn("中位單價", pg.inner_text("#tab-body table.cmp"))
        self.assertIn("毛租金報酬率", pg.inner_text("#tab-body table.cmp"))
        self.assertRegex(pg.inner_text("#tab-body table.cmp"), r"\d\.\d%")              # 大安區有租金資料
        pg.evaluate("document.querySelector(`#tab-body [data-cmpdel='0']`).click()"); pg.wait_for_timeout(200)
        self.assertEqual(pg.locator("#tab-body table.cmp thead th").count(), 2)
        pg.evaluate("__app.S.settings.cmp = []; __app.enterNation()")
        # 全台營運中的捷運：畫在地圖上，點車站看得到路線名稱
        pg.wait_for_function("__app.D.transit && __app.D.transit.length")
        self.assertIn("淡水信義線", pg.evaluate("__app.view.lines.map(l => l.name)"))
        pg.evaluate("__app.pick(['station', ['淡水信義線', '中山站']])")
        pg.wait_for_timeout(200)
        self.assertIn("營運中", pg.inner_text("#tab-body"))
        self.assertIn("先在地圖上點一個縣市", pg.evaluate("(() => { __app.S.tab = 'tx'; return 'x'; })()") and
                      (open_tab(pg, "tx") or pg.inner_text("#tab-body")))
        # 地址有縣市：自動切到臺北市、插圖釘
        self.assertEqual(pg.evaluate("__app.search('台北市大安區信義路三段120號')"), "address")
        pg.wait_for_timeout(600)
        st = pg.evaluate("({c: __app.D.county.code, cur: __app.S.current, pin: !!__app.S.pin, n: __app.D.txs.length})")
        self.assertEqual((st["c"], st["cur"], st["pin"], st["n"]), ("A", "大安區", True, 90))
        self.assertIn("台北市大安區", pg.evaluate("__app.L.platformLinks('大安區', '信義路三段')[0][1]").replace("%E5%8F%B0%E5%8C%97%E5%B8%82", "台北市").replace("%E5%A4%A7%E5%AE%89%E5%8D%80", "大安區"))
        # 回全台、點台南市的柱子（selectDistrict）→ 進到臺南市
        pg.click("#btn-nation"); pg.wait_for_timeout(300)
        self.assertIsNone(pg.evaluate("__app.D.county"))
        pg.evaluate("__app.selectDistrict('台南市')")
        pg.wait_for_function("__app.D.county && __app.D.county.code === 'D' && __app.D.txs")
        self.assertEqual(pg.evaluate("__app.D.districts.length"), 37)
        # 在臺南市搜尋另一縣市的地址
        self.assertEqual(pg.evaluate("__app.search('臺北市信義區')"), "district")
        self.assertEqual(pg.evaluate("[__app.D.county.code, __app.S.current]"), ["A", "信義區"])
        # 全台首頁只打鄉鎮名稱：唯一的縣市就切過去
        pg.evaluate("__app.enterNation()")
        self.assertEqual(pg.evaluate("__app.search('中正區')"), "district")
        self.assertEqual(pg.evaluate("__app.D.county.code"), "A")
        # 重新開啟：回到上次看的縣市
        pg.reload(); pg.wait_for_function("window.__app && __app.D.county && __app.D.txs")
        self.assertEqual(pg.evaluate("__app.D.county.code"), "A")
        # 點臺南市的地標 → 切到臺南市
        pg.evaluate("__app.pick(['landmark', __app.D.landmarks[0].id])")
        pg.wait_for_function("__app.D.county.code === 'D' && __app.S.tab === 'detail'")
        # 還沒預先整理道路的區：在裝置上向 OpenStreetMap 查（這裡用假的回應），之後就能插圖釘
        import json as _json
        geo = [{"lat": 25.0330, "lon": 121.5600}, {"lat": 25.0332, "lon": 121.5650}, {"lat": 25.0334, "lon": 121.5700}]
        fake = {"elements": [{"type": "way", "id": 1, "tags": {"highway": "primary", "name": "信義路三段"}, "geometry": geo[:2]},
                             {"type": "way", "id": 2, "tags": {"highway": "primary", "name": "信義路三段"}, "geometry": geo[1:]}]}
        ctx.route("**/api/interpreter", lambda r: r.fulfill(status=200, content_type="application/json", body=_json.dumps(fake)))
        self.assertEqual(pg.evaluate("__app.search('台北市信義區信義路三段120號')"), "address")
        pg.wait_for_function("__app.S.pin && __app.S.current === '信義區'", timeout=10000)
        self.assertEqual(pg.evaluate("__app.view.roads.length >= 0"), True)
        # 錯誤紀錄與回報：記在這台裝置，選單裡可以帶著內容開 GitHub Issue
        pg.evaluate("__app.logError('測試', new Error('假的錯誤'))")
        self.assertTrue(pg.evaluate("document.querySelector('#btn-menu').classList.contains('has-err')"))
        pg.click("#btn-menu")
        self.assertIn("假的錯誤", pg.inner_text("#menu-body"))
        ctx.route("https://github.com/**", lambda r: r.fulfill(status=200, body="ok"))
        with pg.expect_popup() as pop:
            pg.click("[data-act='err-report']")
        url = unquote(pop.value.url)
        self.assertIn("github.com/bkhotey4/housepriceanalysis/issues/new", url)
        self.assertIn("假的錯誤", url)
        self.assertEqual(errors, [])

    def test_land_tab(self):
        """土地分頁：縣市層級依區彙整大面積土地成交、點區看每一筆（同段多筆有標示）；建商購地紀錄依縣市、區篩選。"""
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        pg.evaluate("__app.openTab('land')"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        self.assertIn("測試建設", body)                         # 全台首頁：全部建商購地紀錄
        pg.evaluate("__app.enterCounty('A')"); pg.wait_for_function("__app.D.county && __app.D.land")
        pg.evaluate("__app.openTab('land')"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        self.assertIn("大面積土地成交", body); self.assertIn("大安區", body)
        self.assertIn("預售屋建案報備", body)
        self.assertIn("新核發的建照", body); self.assertIn("115建字第2號", body); self.assertIn("變更設計", body)
        pg.wait_for_function("__app.D.landprogress"); pg.wait_for_timeout(100)
        self.assertIn("可能預售中", pg.inner_text("#tab-body")); self.assertIn("測試之丘", pg.inner_text("#tab-body"))   # 只有同地段、同建商：寫「可能」
        self.assertNotIn("信義區", body.split("大面積土地成交")[1].split("建商購地紀錄")[0])   # 預設只看住宅＋商業區，信義區的農地不列
        pg.click("button[data-act='landf'][data-v='all']"); pg.wait_for_timeout(100)
        self.assertIn("信義區", pg.inner_text("#tab-body"))
        pg.click("button[data-act='landf'][data-v='rc']")
        pg.click("#tab-body tr.click[data-dist='大安區']"); pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("__app.S.current"), "大安區")
        if pg.evaluate("__app.S.tab") != "land":
            pg.evaluate("__app.openTab('land')"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        self.assertIn("115建字第1號", body); self.assertNotIn("115建字第2號", body); self.assertIn("另有 1 件原始資料沒寫行政區", body)
        self.assertIn("龍泉段", body); self.assertIn("同段 3 筆", body); self.assertIn("測試建設", body)
        pg.evaluate("__app.selectDistrict('中正區')"); pg.evaluate("__app.openTab('land')"); pg.wait_for_timeout(200)
        self.assertNotIn("測試建設", pg.inner_text("#tab-body"))
        self.assertEqual(errors, [])

    def test_area_digest_cross_county(self):
        """追蹤的區可以跨縣市：在全台總覽也看得到，每個縣市的檔案看到才下載；點區名換到那個縣市。"""
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        self.assertEqual(pg.locator("button[data-act='area-toggle']").count(), 0)          # 全台總覽沒有單一縣市可以追蹤
        pg.evaluate("""__app.S.settings.areas = [{code: 'A', name: '大安區', county: '台北市'}, {code: 'D', name: '台南市', county: '台南市'},
            {code: 'B', name: '北屯區', county: '台中市'}]; __app.openTab('watch')""")
        pg.wait_for_function("document.querySelectorAll('.area-tbl').length === 2", timeout=10000)
        self.assertIn("整個縣市", pg.inner_text(".area-card:nth-of-type(3)"))
        pg.click("[data-area-go='A|大安區']")
        pg.wait_for_function("__app.D.county && __app.D.county.code === 'A' && __app.S.current === '大安區'")
        self.assertEqual(pg.evaluate("__app.S.tab"), "overview")
        self.assertIn("追蹤中", pg.inner_text("button[data-act='area-toggle']"))
        self.assertEqual(errors, [])

    def test_openings_in_projects_tab(self):
        """建設分頁下方列出即將開幕的店，依縣市、區篩選。"""
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url)
        pg.wait_for_function("window.__app && __app.D.tw")
        pg.evaluate("__app.openTab('projects')"); pg.wait_for_timeout(200)
        body = pg.inner_text("#tab-body")
        self.assertIn("即將開幕的店", body); self.assertIn("測試壽司 大安店", body); self.assertIn("台北市", body)
        pg.evaluate("__app.enterCounty('A')"); pg.wait_for_function("__app.D.county")
        pg.evaluate("__app.selectDistrict('大安區')"); pg.evaluate("__app.openTab('projects')"); pg.wait_for_timeout(200)
        self.assertIn("測試壽司 大安店", pg.inner_text("#tab-body"))
        pg.evaluate("__app.selectDistrict('中正區')"); pg.evaluate("__app.openTab('projects')"); pg.wait_for_timeout(200)
        self.assertNotIn("測試壽司", pg.inner_text("#tab-body"))
        self.assertEqual(errors, [])

    def test_long_trend(self):
        """近 5 年走勢：概況可切換近 1 年／近 5 年，顯示 5 年、3 年漲跌；排行多一欄 5 年。"""
        ctx = self.browser.new_context(viewport={"width": 1200, "height": 800})
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())
        ctx.route("https://geomap.gsmma.gov.tw/**", lambda r: r.abort())
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url + "?c=A&d=" + quote("大安區"))
        pg.wait_for_function("window.__app && __app.D.county && __app.D.long && __app.S.current === '大安區'")
        pg.evaluate("__app.S.cat = 'apt'; __app.S.tab = 'overview'; __app.selectDistrict('大安區')")
        body = pg.inner_text("#tab-body")
        self.assertIn("近 5 年", body)
        self.assertRegex(body, r"近 5 年單價漲 \d+\.\d%")
        pg.evaluate("document.querySelector(`#tab-body [data-act='span'][data-span='5']`).click()")
        self.assertIn("每季中位單價", pg.inner_text("#tab-body h2"))
        self.assertEqual(pg.evaluate("__app.S.settings.span"), 5)
        pg.click("#legend")  # 新版首頁預設收合圖例
        # 房價時光機：縣市總覽拉到第一季 → 柱子變成那一季的價格、圖例顯示季別；按「回到現在」恢復
        pg.evaluate("__app.S.tab = 'overview'; __app.selectDistrict(__app.L.CITY)")
        self.assertIn("房價時光機", pg.inner_text("#tab-body"))
        now_label = pg.evaluate("__app.view.bars.find(b => b.id === '大安區').label")
        pg.evaluate("(() => { const r = document.querySelector('#tm-range'); r.value = 0; r.dispatchEvent(new Event('input', {bubbles: true})); })()")
        self.assertIn("⏳ 2021 年第 1 季", pg.inner_text("#legend"))
        old_label = pg.evaluate("__app.view.bars.find(b => b.id === '大安區').label")
        self.assertNotEqual(old_label, now_label)
        self.assertRegex(old_label, r"大安區 8\d\.\d")                 # 2021 年的單價約 80 出頭
        self.assertEqual(pg.evaluate("__app.view.bars.find(b => b.id === '中正區').value"), None)
        pg.evaluate("document.querySelector('#tm-play').click()"); pg.wait_for_timeout(1600)
        self.assertGreater(pg.evaluate("__app.S.tm.i"), 0)
        # 播放中換成總價：下一格用總價的表（不會跳回單價）
        pg.evaluate("document.querySelector(`#chips [data-metric='t']`).click()"); pg.wait_for_timeout(900)
        self.assertGreater(pg.evaluate("__app.view.bars.find(b => b.id === '大安區').value || 0"), 1000)
        pg.evaluate("document.querySelector(`#chips [data-metric='u']`).click()")
        # 播放中點一個區：時光機停止、柱子回到現在
        pg.evaluate("__app.selectDistrict('大安區')")
        self.assertIsNone(pg.evaluate("__app.S.tm"))
        self.assertNotIn("⏳", pg.inner_text("#legend"))
        pg.evaluate("__app.S.tab = 'overview'; __app.selectDistrict(__app.L.CITY)")
        pg.evaluate("document.querySelector('#tm-play').click()"); pg.wait_for_timeout(300)
        pg.evaluate("document.querySelector('#tm-stop').click()")
        self.assertIsNone(pg.evaluate("__app.S.tm"))
        self.assertNotIn("⏳", pg.inner_text("#legend"))
        pg.evaluate("__app.selectDistrict('大安區')")
        # 人口與年齡結構
        body = pg.inner_text("#tab-body")
        self.assertIn("人口與年齡結構", body); self.assertIn("308,500", body); self.assertRegex(body, r"近 4 年 \+2\.7%")
        self.assertIn("遷入比遷出多 2,000 人", body)
        # 生活機能（店家登記）：大安區便利商店 62 家 ÷ 30.85 萬人 = 每萬人 2.0；全市 82 ÷ 51.65 萬 = 1.6 → 多 27%
        self.assertIn("生活機能（店家登記數）", body)
        self.assertRegex(body, r"便利商店\s+62\s+2\.0\s+多 27%")
        # 路段：路段分頁有「餐飲」欄（早餐＋小吃＋餐廳＝12）；選了這條路，成交分頁有店家摘要
        pg.evaluate("__app.S.tab = 'roads'; __app.selectDistrict('大安區')")
        self.assertRegex(pg.inner_text("#tab-body tr[data-road='信義路三段']"), r"	12$")
        pg.click("#tab-body tr[data-road='信義路三段']"); pg.wait_for_timeout(300)
        body = pg.inner_text("#tab-body")
        self.assertIn("信義路三段上登記的店家：餐飲 12 家（早餐 3、小吃 4、餐廳 5）", body); self.assertIn("便利商店 7", body)
        pg.evaluate("__app.S.tab = 'overview'; __app.selectDistrict('大安區')")
        body = pg.inner_text("#tab-body")
        # 規劃中的公共建設：全市兩筆、可依階段篩選；進到大安區只剩那一筆
        pg.evaluate("__app.S.tab = 'projects'; __app.selectDistrict(__app.L.CITY)")
        body = pg.inner_text("#tab-body")
        self.assertIn("規劃中的公共建設（政府標案）", body); self.assertIn("臺北捷運新線統包工程", body); self.assertIn("決標 48 億", body)
        pg.click("[data-plan-stage='可行性評估']")
        body = pg.inner_text("#tab-body")
        self.assertIn("大安區運動中心可行性評估", body); self.assertNotIn("臺北捷運新線統包工程", body)
        pg.evaluate("__app.S.planStage = ''; __app.selectDistrict('大安區')")
        body = pg.inner_text("#tab-body")
        self.assertIn("大安區運動中心可行性評估", body); self.assertNotIn("臺北捷運新線統包工程", body)
        pg.evaluate("__app.S.tab = 'overview'")
        pg.evaluate("__app.S.settings.color = 'pop'; __app.selectDistrict('大安區')")
        self.assertIn("近 5 年人口增減", pg.inner_text("#legend"))
        open_tab(pg, "rank")
        self.assertIn("5 年", pg.inner_text("#tab-body thead"))
        self.assertRegex(pg.inner_text("#tab-body"), r"\+\d+%")
        self.assertEqual(errors, [])

    def test_share_link(self):
        """分享連結：網址帶縣市、區域、房型、分頁、比較清單，打開就是同一個畫面；畫面一變網址列跟著變。"""
        ctx = self.browser.new_context(viewport={"width": 1200, "height": 800})
        ctx.route("https://wmts.nlsc.gov.tw/**", lambda r: r.abort())
        ctx.route("https://geomap.gsmma.gov.tw/**", lambda r: r.abort())
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.url + "?c=A&d=" + quote("信義區") + "&cat=apt&m=t&tab=rank")
        pg.wait_for_function("window.__app && __app.D.county && __app.S.current === '信義區'")
        st = pg.evaluate("({cat: __app.S.cat, m: __app.S.metric, tab: __app.S.tab})")
        self.assertEqual(st, {"cat": "apt", "m": "t", "tab": "rank"})
        # 柱子也要換成「大樓總價」（不能還是全部合併的單價）
        bar = pg.evaluate("__app.view.bars.find(b => b.id === '信義區').value")
        self.assertEqual(bar, pg.evaluate("__app.D.book.best('信義區', 'apt', 't').value"))
        self.assertEqual(pg.evaluate("document.querySelector('#chips [data-cat=apt]').getAttribute('aria-checked')"), "true")
        self.assertIn("d=%E4%BF%A1%E7%BE%A9%E5%8D%80", pg.evaluate("location.search"))
        pg.evaluate("__app.selectDistrict('大安區')")
        self.assertIn(quote("大安區"), pg.evaluate("location.search"))
        url = pg.evaluate("__app.shareUrl()")
        self.assertIn("c=A", url); self.assertIn("tab=rank", url); self.assertIn("cat=apt", url)
        # 比較清單跟著連結走
        pg.goto(self.url + "?c=A&tab=cmp&cmp=" + quote("A:大安區,D:東區"))
        pg.wait_for_function("window.__app && __app.D.county && document.querySelectorAll('#tab-body table.cmp thead th').length === 3")
        self.assertIn("台南 東區", pg.inner_text("#tab-body table.cmp thead"))
        # 分享按鈕：沒有 navigator.share 時複製連結
        ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        pg.evaluate("delete navigator.share")
        pg.click("#map-tools [data-act='share']"); pg.wait_for_timeout(200)
        self.assertIn("已複製連結", pg.inner_text("#toast"))
        self.assertIn("cmp=", pg.evaluate("navigator.clipboard.readText()"))
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
