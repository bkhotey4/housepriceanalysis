"""Cloudflare Web Analytics 整合。只使用假站點代號與本機資源，不寫入正式統計。"""
import shutil
import json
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
BASE = "https://bkhotey4.github.io/housepriceanalysis/"
BEACON = "https://static.cloudflareinsights.com/beacon.min.js"
TOKEN = "0123456789abcdef" * 2


def entries(path):
    for name in ("index.html", "trend.html", "watch-transfer.html"):
        shutil.copyfile(WEB / name, path / name)


class AnalyticsBuildTest(unittest.TestCase):
    def test_new_site_is_separate(self):
        self.assertEqual(ATLAS_HOST, "housepricetw.pages.dev")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            entries(path)
            configure(path, TOKEN)
            shutil.copyfile(WEB / "manifest.webmanifest", path / "manifest.webmanifest")
            (path / "data").mkdir()
            (path / "data/status.json").write_text('{"ok":true,"run_url":"https://github.com/"}', encoding="utf-8")
            prepare_atlas(path, "c" * 32)
            for name in ("index.html", "trend.html"):
                html = (path / name).read_text(encoding="utf-8")
                self.assertIn(f'data-host="{ATLAS_HOST}"', html)
                self.assertIn('data-site="' + "c" * 32 + '"', html)
                self.assertNotIn(TOKEN, html)
                self.assertNotIn("bkhotey4", html)
                self.assertIn(f'data-legacy="{TEMP_HOME}"', html)
            self.assertEqual(json.loads((path / "manifest.webmanifest").read_text(encoding="utf-8"))["id"], "/")
            self.assertEqual(json.loads((path / "data/status.json").read_text(encoding="utf-8")), {"ok": True})
            self.assertIn("issues/new 302", (path / "_redirects").read_text(encoding="utf-8"))
            self.assertIn(f"/old-backup {GITHUB_HOME}?backup=1 302", (path / "_redirects").read_text(encoding="utf-8"))
            self.assertIn(f"/old-watch {GITHUB_HOME}watch-transfer.html 302", (path / "_redirects").read_text(encoding="utf-8"))

    def test_no_key_or_bad_key(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            entries(path)
            configure(path, "")
            for name in ("index.html", "trend.html"):
                self.assertEqual((path / name).read_bytes(), (WEB / name).read_bytes())
            with self.assertRaises(ValueError):
                configure(path, 'invalid"><script>')
            (path / "trend.html").write_text("no tag", encoding="utf-8")
            with self.assertRaises(ValueError):
                configure(path, TOKEN)
            self.assertNotIn(TOKEN, (path / "index.html").read_text(encoding="utf-8"))


@unittest.skipIf(sync_playwright is None, "沒有安裝 playwright")
class AnalyticsWebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.temp = tempfile.TemporaryDirectory()
        cls.web = Path(cls.temp.name)
        entries(cls.web)
        configure(cls.web, TOKEN)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.temp.cleanup()

    def setUp(self):
        self.beacons = []
        self.errors = []
        self.context = self.browser.new_context(service_workers="block")
        self.addCleanup(self.context.close)
        self.context.route("**/*", self.intercept)
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))

    def intercept(self, route):
        req = route.request
        if req.url == BEACON:
            self.beacons.append(req.all_headers().get("referer"))
            return route.abort()
        url = urlsplit(req.url)
        if url.hostname not in ("bkhotey4.github.io", "localhost") or not url.path.startswith("/housepriceanalysis/"):
            return route.abort()
        name = url.path.removeprefix("/housepriceanalysis/") or "index.html"
        if name in ("index.html", "trend.html"):
            return route.fulfill(path=self.web / name)
        if name == "js/analytics.js" or self.run_app:
            path = (WEB / name).resolve()
            if path.is_relative_to(WEB) and path.is_file():
                return route.fulfill(path=path)
        route.abort()

    run_app = False

    def test_both_pages_only_once(self):
        pg = self.page
        pg.add_init_script("Object.defineProperty(navigator,'webdriver',{value:false})")
        for path in ("", "index.html", "trend.html"):
            pg.goto(BASE + path + "?q=TEST_ADDRESS&work=OFFICE#TEST")
            self.assertEqual(pg.eval_on_selector("script[data-cf-beacon]", "s=>JSON.parse(s.dataset.cfBeacon)"),
                             {"token": TOKEN, "spa": False})
            pg.evaluate("""() => {
              history.replaceState(null,'','?find=1');
              const again = document.createElement('script');
              again.src='js/analytics.js';
              again.dataset.site = document.querySelector('[data-site]').dataset.site;
              again.dataset.host = document.querySelector('[data-site]').dataset.host;
              document.head.append(again);
              return new Promise(resolve => again.onload = () => resolve(true));
            }""")
            self.assertEqual(pg.locator("script[data-cf-beacon]").count(), 1)
        self.assertEqual(self.beacons, ["https://bkhotey4.github.io/"] * 3)

    def test_cloudflare_clean_urls(self):
        pg = self.page
        pg.add_init_script("Object.defineProperty(navigator,'webdriver',{value:false})")
        def serve(route):
            path = urlsplit(route.request.url).path
            if path == "/js/analytics.js":
                return route.fulfill(path=WEB / "js/analytics.js")
            route.fulfill(content_type="text/html", body=(
                f'<script defer src="/js/analytics.js" data-site="{TOKEN}" data-host="{ATLAS_HOST}"></script>'))
        self.context.route(f"https://{ATLAS_HOST}/**", serve)
        for path in ("/", "/trend", "/trend.html", "/other"):
            pg.goto(f"https://{ATLAS_HOST}{path}?q=test")
            self.assertEqual(pg.locator("script[data-cf-beacon]").count(), int(path != "/other"))
        self.assertEqual(self.beacons, [f"https://{ATLAS_HOST}/"] * 3)
        pg.evaluate("localStorage.setItem('housepriceanalysis.analytics','off')")
        for path in ("/", "/trend", "/trend.html"):
            pg.goto(f"https://{ATLAS_HOST}{path}")
            self.assertFalse(pg.locator("script[data-cf-beacon]").count())
        # The old site's storage is separate from the new canonical origin.
        pg.goto(BASE)
        self.assertEqual(pg.locator("script[data-cf-beacon]").count(), 1)
        pg.goto(f"https://{ATLAS_HOST}/")
        pg.evaluate("localStorage.setItem('housepriceanalysis.analytics','on')")
        pg.reload()
        self.assertEqual(pg.locator("script[data-cf-beacon]").count(), 1)

    def test_skip_preview_automation_opt_out_and_privacy_signals(self):
        pg = self.page
        pg.goto(BASE)
        pg.add_init_script("Object.defineProperty(navigator,'webdriver',{value:false})")
        pg.goto(BASE.replace("https://bkhotey4.github.io", "https://localhost"))
        pg.goto(BASE.replace("https:", "http:"))
        pg.add_init_script("""if (location.search === '?dnt') Object.defineProperty(navigator,'doNotTrack',{value:'1'});
          if (location.search === '?gpc') Object.defineProperty(navigator,'globalPrivacyControl',{value:true});
          if (location.search === '?off') localStorage.setItem('dth_v1',JSON.stringify({settings:{analytics:false}}));""")
        for suffix in ("?dnt", "?gpc", "?off", "trend.html"):
            pg.goto(BASE + suffix)
            self.assertEqual(pg.locator("script[data-cf-beacon]").count(), 0)
        self.assertFalse(self.beacons)

    @unittest.skipUnless((WEB / "data/tw/index.json").exists(), "需要全台網頁版資料")
    def test_map_finder_and_settings_when_beacon_blocked(self):
        self.run_app = True
        pg = self.page
        pg.add_init_script("Object.defineProperty(navigator,'webdriver',{value:false})")
        pg.goto(BASE)
        pg.wait_for_selector("#boot", state="hidden")
        self.assertTrue(pg.is_visible("canvas#map"))
        self.assertEqual(pg.evaluate("__app.shareUrl()"), f"https://{ATLAS_HOST}/")
        self.assertIn(ATLAS_HOST, pg.evaluate("import('./js/view3d.js').then(m => m.WATERMARK)"))
        pg.click("#btn-finder")
        pg.wait_for_selector("#finder[open]")
        pg.click("#find-close")
        pg.click("#btn-menu")
        pg.uncheck('#menu [data-set="analytics"]')
        self.assertEqual(pg.evaluate("localStorage.getItem('housepriceanalysis.analytics')"), "off")
        pg.goto(BASE + "trend.html")
        self.assertFalse(pg.locator("script[data-cf-beacon]").count())
        self.assertEqual(len(self.beacons), 1)
        self.assertFalse(self.errors)


    @unittest.skipUnless((WEB / "data/tw/index.json").exists(), "需要全台網頁版資料")
    def test_two_open_maps_keep_analytics_preference(self):
        self.run_app = True
        a = self.page
        self.context.add_init_script("Object.defineProperty(navigator,'webdriver',{value:false})")
        b = self.context.new_page()
        for pg in (a, b):
            pg.goto(BASE)
            pg.wait_for_selector("#boot", state="hidden")
            pg.click("#btn-menu")
        self.assertEqual(len(self.beacons), 2)

        a.uncheck('#menu [data-set="analytics"]')
        b.uncheck('#menu [data-set="town"]')  # B loaded settings before A opted out.
        self.assertEqual(b.evaluate("localStorage.getItem('housepriceanalysis.analytics')"), "off")
        b.click("#btn-menu")
        b.click("#btn-menu")
        self.assertFalse(b.locator('#menu [data-set="analytics"]').is_checked())
        b.reload()
        b.wait_for_selector("#boot", state="hidden")
        self.assertFalse(b.locator("script[data-cf-beacon]").count())
        a.goto(BASE + "trend.html")
        self.assertFalse(a.locator("script[data-cf-beacon]").count())
        self.assertEqual(len(self.beacons), 2)

        b.click("#btn-menu")
        b.check('#menu [data-set="analytics"]')
        self.assertEqual(b.evaluate("localStorage.getItem('housepriceanalysis.analytics')"), "on")
        a.reload()
        self.assertEqual(a.locator("script[data-cf-beacon]").count(), 1)
        self.assertEqual(len(self.beacons), 3)
        self.assertFalse(self.errors)
