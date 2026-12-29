"""用本機檔案模擬部署後的兩個舊網址和正式站，不對外送出測試瀏覽。"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from tools.configure_analytics import ATLAS_HOST, GITHUB_HOME, TEMP_HOME, configure, prepare_atlas

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

WEB = Path(__file__).resolve().parents[1] / "web"
PUBLIC = f"https://{ATLAS_HOST}/"


@unittest.skipIf(sync_playwright is None, "沒有安裝 playwright")
class RedirectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.temp = tempfile.TemporaryDirectory()
        cls.gh = Path(cls.temp.name) / "github"
        cls.cf = Path(cls.temp.name) / "cloudflare"
        (cls.gh / "data").mkdir(parents=True)
        (cls.gh / "data/status.json").write_text('{"ok":true}', encoding="utf-8")
        shutil.copyfile(WEB / "manifest.webmanifest", cls.gh / "manifest.webmanifest")
        shutil.copyfile(WEB / "watch-transfer.html", cls.gh / "watch-transfer.html")
        for name in ("index.html", "trend.html"):
            html = (WEB / name).read_text(encoding="utf-8")
            (cls.gh / name).write_text(html.replace('data-release=""', 'data-release="v16-test"'), encoding="utf-8")
        configure(cls.gh, "a" * 32)
        shutil.copytree(cls.gh, cls.cf)
        prepare_atlas(cls.cf, "b" * 32)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.temp.cleanup()

    def setUp(self):
        ctx = self.browser.new_context(service_workers="block")
        self.ctx = ctx
        self.addCleanup(ctx.close)
        self.visits = []
        self.beacons = []
        self.requests = []
        ctx.route("**/*", self.serve)
        self.pg = ctx.new_page()
        self.pg.set_default_timeout(12000)
        self.pg.add_init_script("Object.defineProperty(navigator, 'webdriver', {value:false})")

    def serve(self, route):
        req = route.request
        self.requests.append(req.url)
        if req.url.startswith("https://static.cloudflareinsights.com/"):
            self.beacons.append(req.headers.get("referer"))
            return route.abort()
        for prefix, root in ((GITHUB_HOME, self.gh), (TEMP_HOME, self.cf), (PUBLIC, self.cf)):
            if not req.url.startswith(prefix):
                continue
            name = urlsplit(req.url).path.removeprefix(urlsplit(prefix).path) or "index.html"
            if req.is_navigation_request():
                self.visits.append(req.url)
            if name in ("watch-transfer", "watch-transfer.html"):
                return route.fulfill(path=root / "watch-transfer.html")
            if name in ("index.html", "trend.html", "trend"):
                return route.fulfill(path=root / ("trend.html" if name == "trend" else name))
            if name in ("js/update.js", "js/analytics.js", "js/transfer.js") or self.full_app:
                path = (WEB / name).resolve()
                if path.is_relative_to(WEB) and path.is_file():
                    return route.fulfill(path=path)
        route.abort()

    full_app = False

    def seed(self, base, items, settings):
        self.pg.goto(base + "?backup=1")
        if self.full_app:
            self.pg.wait_for_function("!!window.__app?.S.ready")
            self.pg.evaluate("items => {__app.S.watch = items}", items)
        self.pg.evaluate("v => localStorage.setItem('dth_v1', JSON.stringify(v))",
                         {"watch": items, "settings": settings})

    def test_one_click_merge_and_acknowledgement(self):
        old = [{"id": "w1", "name": "舊版"}, {"id": "w2", "name": "新物件", "note": "PRIVATE_NOTE",
              "price": 1200, "check": {"light": "2"}, "rating": 4, "extra": "不移入"}]
        current = {"id": "w1", "name": "保留新版本", "note": "仍在"}
        for src in (GITHUB_HOME, TEMP_HOME):
            with self.subTest(src=src):
                self.visits.clear()
                self.seed(PUBLIC, [current], {"budget": 1500})
                self.seed(src, old, {"work": "PRIVATE_OFFICE", "budget": 300})
                self.pg.goto(src + "?c=D&tab=rank#map")
                self.pg.wait_for_selector("#watch-move[open]")
                self.assertNotIn("PRIVATE_NOTE", self.pg.inner_text("#watch-move"))
                self.assertNotIn(PUBLIC + "watch-transfer", self.visits)
                self.pg.click("#move-yes")
                self.pg.wait_for_url(PUBLIC + "?c=D&tab=rank#map")
                state = self.pg.evaluate("JSON.parse(localStorage.dth_v1)")
                self.assertEqual(state["settings"], {"budget": 1500})
                self.assertEqual(len(state["watch"]), 2)
                self.assertEqual(state["watch"][0], current)
                for key in ("id", "name", "note", "price", "check", "rating"):
                    self.assertEqual(state["watch"][1][key], old[1][key])
                self.assertNotIn("extra", state["watch"][1])
                self.assertNotIn("PRIVATE_", " ".join(self.requests))
                self.pg.goto(src + "?backup=1")
                self.assertEqual(self.pg.evaluate("JSON.parse(localStorage.dth_v1).watch"), old)
                self.assertEqual(self.pg.evaluate("localStorage.dth_watch_moved_v1"), "1")
                self.pg.goto(src, wait_until="commit")
                self.pg.wait_for_url(PUBLIC)
                self.pg.goto(src + ("watch-transfer.html" if src == GITHUB_HOME else "watch-transfer"))
                self.pg.click("#move-yes")
                self.pg.wait_for_url(PUBLIC + "?backup=1")
                self.assertEqual(self.pg.evaluate("JSON.parse(localStorage.dth_v1)"), state)

    def test_skip_and_popup_blocked_leave_original_intact(self):
        self.seed(GITHUB_HOME, [{"id": "w1", "name": "保留"}], {})
        self.pg.goto(GITHUB_HOME)
        self.pg.wait_for_selector("#move-yes")
        self.pg.evaluate("window.open = () => null")
        self.pg.click("#move-yes")
        self.assertIn("阻擋", self.pg.inner_text("#move-status"))
        self.assertEqual(self.pg.evaluate("JSON.parse(localStorage.dth_v1).watch.length"), 1)
        self.assertIsNone(self.pg.evaluate("localStorage.getItem('dth_watch_moved_v1')"))
        self.pg.click("#move-skip")
        self.pg.wait_for_url(PUBLIC)
        self.assertIsNone(self.pg.evaluate("localStorage.getItem('dth_v1')"))
        self.assertNotIn(PUBLIC + "watch-transfer", self.visits)

    @unittest.skipUnless((WEB / "data/tw/index.json").exists(), "需要全台網頁版資料")
    def test_mobile_transfer_updates_already_open_map(self):
        self.full_app = True
        self.pg.set_viewport_size({"width": 390, "height": 820})
        self.seed(GITHUB_HOME, [{"id": "w4", "name": "手機移轉", "district": "信義區",
                                "code": "A", "price": 1300, "note": "舊站筆記"}], {})
        other = self.ctx.new_page()
        other.goto(PUBLIC + "?backup=1")
        other.wait_for_selector("[data-act=watch-export]")
        self.pg.goto(GITHUB_HOME + "watch-transfer.html")
        self.pg.wait_for_selector("#move-yes")
        self.assertTrue(self.pg.evaluate("document.querySelector('#watch-move').scrollWidth <= innerWidth"))
        self.pg.click("#move-yes")
        self.pg.wait_for_selector('#tab-body [data-watch="w4"]')
        other.wait_for_selector('#tab-body [data-watch="w4"]')
        self.assertEqual(other.evaluate("__app.S.watch[0].note"), "舊站筆記")
        other.evaluate("import('./js/main.js').then(m => m.saveStore())")
        self.assertEqual(self.pg.evaluate("JSON.parse(localStorage.dth_v1).watch[0].name"), "手機移轉")

    def test_unreadable_new_store_is_preserved(self):
        self.seed(GITHUB_HOME, [{"id": "w1", "name": "保留"}], {})
        self.pg.goto(PUBLIC)
        self.pg.evaluate("localStorage.dth_v1 = 'broken'")
        self.pg.goto(GITHUB_HOME)
        self.pg.click("#move-yes")
        self.pg.wait_for_selector("#move-status:text('未能確認')")
        self.assertIsNone(self.pg.evaluate("localStorage.getItem('dth_watch_moved_v1')"))
        self.pg.click("#move-skip")
        self.pg.wait_for_url(PUBLIC)
        self.assertEqual(self.pg.evaluate("localStorage.dth_v1"), "broken")

    def test_write_failure_does_not_mark_complete(self):
        self.seed(TEMP_HOME, [{"id": "w1", "name": "物件"}], {})
        self.ctx.add_init_script("""if (location.pathname === '/watch-transfer')
            Storage.prototype.setItem = () => {throw new Error('quota')};""")
        self.pg.goto(TEMP_HOME + "trend")
        self.pg.click("#move-yes")
        self.pg.wait_for_selector("#move-status:text('未能確認')")
        self.assertTrue(self.pg.is_enabled("#move-yes"))
        self.assertIsNone(self.pg.evaluate("localStorage.getItem('dth_watch_moved_v1')"))
        self.assertEqual(self.pg.evaluate("JSON.parse(localStorage.dth_v1).watch.length"), 1)
        self.pg.click("#move-skip")
        self.pg.wait_for_url(PUBLIC + "trend")

    def test_unlisted_origin_cannot_start_transfer(self):
        self.ctx.route("https://other.example/**", lambda r: r.fulfill(content_type="text/html", body="<p>test</p>"))
        self.pg.goto("https://other.example/")
        with self.ctx.expect_page() as opened:
            self.pg.evaluate("url => {window.child = window.open(url)}", PUBLIC + "watch-transfer")
        child = opened.value
        child.wait_for_load_state()
        self.pg.evaluate("""() => {
            const channel = 'housepricetw-watch-v1';
            child.postMessage({channel, type:'hello'}, 'https://housepricetw.pages.dev');
            window.addEventListener('message', () => {
              child.postMessage({channel, type:'items', items:[{id:'w',name:'unexpected'}]}, 'https://housepricetw.pages.dev');
            });
        }""")
        child.wait_for_timeout(250)
        self.assertIsNone(child.evaluate("localStorage.getItem('dth_v1')"))

    def test_both_hosts_map_and_trend(self):
        suffix = "?c=A&d=%E4%BF%A1%E7%BE%A9%E5%8D%80&tab=rank&next=https://example.org/#chart"
        for base, path, target in ((GITHUB_HOME, "", ""), (GITHUB_HOME, "index.html", ""),
                                   (GITHUB_HOME, "trend.html", "trend"), (TEMP_HOME, "", ""),
                                   (TEMP_HOME, "trend", "trend")):
            with self.subTest(base=base, path=path):
                self.visits.clear()
                self.beacons.clear()
                self.pg.goto(base + path + suffix, wait_until="commit")
                self.pg.wait_for_url(PUBLIC + target + suffix)
                self.assertEqual(self.pg.url, PUBLIC + target + suffix)
                self.assertEqual(len(self.visits), 2)
                self.assertEqual(self.beacons, [PUBLIC])

    def test_offline_stays_on_cached_site(self):
        self.pg.add_init_script("Object.defineProperty(navigator, 'onLine', {value:false})")
        for base in (GITHUB_HOME, TEMP_HOME):
            self.pg.goto(base)
            self.assertEqual(self.pg.url, base)
        self.assertFalse(self.beacons)

    @unittest.skipUnless((WEB / "data/tw/index.json").exists(), "需要全台網頁版資料")
    def test_backup_and_share(self):
        self.full_app = True
        for base in (GITHUB_HOME, TEMP_HOME):
            self.pg.goto(base + "?backup=1")
            self.pg.wait_for_selector('[data-act="watch-export"]')
            self.assertEqual(self.pg.url, base + "?backup=1")
            self.assertEqual(self.pg.evaluate("__app.shareUrl()"), PUBLIC)
            self.pg.reload()
            self.pg.wait_for_selector('[data-act="watch-export"]')
            self.pg.click(f'#tab-body a[href="{PUBLIC}?backup=1"]')
            self.pg.wait_for_selector('#watch-import', state="attached")
            self.assertEqual(self.pg.url, PUBLIC)
            self.assertEqual(self.pg.locator('#tab-body a[href="/old-backup"]').count(), 1)
