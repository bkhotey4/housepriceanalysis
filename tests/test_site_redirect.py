"""用本機檔案模擬部署後的兩個舊網址和正式站，不對外送出測試瀏覽。"""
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
        self.addCleanup(ctx.close)
        self.visits = []
        self.beacons = []
        ctx.route("**/*", self.serve)
        self.pg = ctx.new_page()
        self.pg.set_default_timeout(12000)
        self.pg.add_init_script("Object.defineProperty(navigator, 'webdriver', {value:false})")

    def serve(self, route):
        req = route.request
        if req.url.startswith("https://static.cloudflareinsights.com/"):
            self.beacons.append(req.headers.get("referer"))
            return route.abort()
        for prefix, root in ((GITHUB_HOME, self.gh), (TEMP_HOME, self.cf), (PUBLIC, self.cf)):
            if not req.url.startswith(prefix):
                continue
            name = urlsplit(req.url).path.removeprefix(urlsplit(prefix).path) or "index.html"
            if req.is_navigation_request():
                self.visits.append(req.url)
            if name in ("index.html", "trend.html", "trend"):
                return route.fulfill(path=root / ("trend.html" if name == "trend" else name))
            if name in ("js/update.js", "js/analytics.js") or self.full_app:
                path = (WEB / name).resolve()
                if path.is_relative_to(WEB) and path.is_file():
                    return route.fulfill(path=path)
        route.abort()

    full_app = False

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
