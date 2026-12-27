"""用瀏覽器真正的 Service Worker 模擬 GitHub Pages 子目錄連續發布。"""
import http.server
import threading
import unittest
from pathlib import Path
from urllib.parse import urlsplit

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

WEB = Path(__file__).resolve().parents[1] / "web"
BASE = "/housepriceanalysis/"


class Site(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if not path.startswith(BASE):
            return self.send_error(404)
        name = path[len(BASE):] or "index.html"
        # 未列入離線清單的別名，模擬舊 HTML 搭配已啟用的新版 worker。
        restored = name == "restored.html"
        if restored:
            name = "trend.html"
            self.server.restores += 1
        if name not in ("index.html", "trend.html", "sw.js"):
            self.path = "/" + name
            return super().do_GET()
        version = self.server.release
        data = (WEB / name).read_text(encoding="utf-8")
        if name == "sw.js":
            data = data.replace('const VERSION = "local";', f'const VERSION = "{version}";')
        else:
            if restored and self.server.restores == 1:
                version = "v16-older"
            if name == "trend.html" and self.server.stale:
                version = "v16-old"
            data = data.replace('data-release=""', f'data-release="{version}"')
        body = data.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript" if name == "sw.js" else "text/html")
        self.send_header("Cache-Control", "no-store" if restored else "max-age=600")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipIf(sync_playwright is None, "沒有安裝 playwright")
class WebUpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}{BASE}"
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.release = "v16-old"
        self.server.stale = False
        self.ctx = self.browser.new_context()
        self.addCleanup(self.ctx.close)
        self.ctx.route("https://**/*", lambda r: r.abort())
        self.ctx.add_init_script("""if (location.protocol === 'http:') {
          sessionStorage.loads = Number(sessionStorage.loads || 0) + 1;
        }""")
        self.pg = self.ctx.new_page()
        self.pg.set_default_timeout(12000)
        self.pg.goto(self.url + "trend.html")
        self.pg.wait_for_function("!!navigator.serviceWorker.controller")
        self.assertEqual(self.pg.evaluate("sessionStorage.loads"), "1")

    def wait_version(self, page, version):
        page.wait_for_selector(f'script[data-release="{version}"]', state="attached", timeout=12000)
        page.wait_for_function("!!navigator.serviceWorker.controller")

    def test_open_updates_once_and_offline_still_works(self):
        self.pg.goto("about:blank")
        self.server.release = "v16-new"
        self.pg.goto(self.url + "trend.html?from=home#chart", wait_until="commit")
        self.wait_version(self.pg, "v16-new")
        self.assertEqual(self.pg.url, self.url + "trend.html?from=home#chart")
        self.assertEqual(self.pg.evaluate("sessionStorage.loads"), "3")
        self.pg.goto(self.url + "trend.html")
        self.assertEqual(self.pg.evaluate("sessionStorage.loads"), "4")
        self.ctx.set_offline(True)
        self.pg.goto(self.url + "?c=D")
        self.wait_version(self.pg, "v16-new")
        self.assertTrue(self.pg.is_visible("#main-nav"))
        self.assertEqual(self.pg.evaluate("sessionStorage.loads"), "5")

    @unittest.skipUnless((WEB / "data/meta.json").exists(), "需要台南網頁版資料")
    def test_deep_link_and_unsaved_watch_entry(self):
        self.pg.goto("about:blank")
        self.server.release = "v16-new"
        self.pg.goto(self.url + "?tw=0&d=北區&find=1", wait_until="commit")
        self.wait_version(self.pg, "v16-new")
        self.pg.wait_for_selector("#finder[open]")
        self.assertEqual(self.pg.input_value("#find-zone"), "北區")
        self.pg.click("#find-close")
        self.pg.click("#main-nav [data-pane=watch]")
        self.pg.click("[data-act=watch-add]")
        self.pg.fill("dialog input[name=name]", "尚未儲存的看屋筆記")
        self.server.release = "v16-next"
        other = self.ctx.new_page()
        other.goto(self.url + "trend.html", wait_until="commit")
        self.wait_version(other, "v16-next")
        self.assertEqual(self.pg.input_value("dialog input[name=name]"), "尚未儲存的看屋筆記")
        self.assertEqual(self.pg.evaluate("sessionStorage.loads"), "3")
        self.pg.goto(self.url + "index.html?tw=0")
        self.wait_version(self.pg, "v16-next")

    def test_incomplete_release_keeps_old_cache(self):
        self.server.release = "v16-incomplete"
        self.server.stale = True
        state = self.pg.evaluate("""async () => {
          const reg = await navigator.serviceWorker.ready;
          const result = new Promise(resolve => reg.addEventListener("updatefound", () => {
            const worker = reg.installing;
            worker.addEventListener("statechange", () => {
              if (["activated", "redundant"].includes(worker.state)) resolve(worker.state);
            });
          }, {once:true}));
          await reg.update();
          return Promise.race([result, new Promise(resolve => setTimeout(() => resolve("timeout"), 10000))]);
        }""")
        self.assertEqual(state, "redundant")
        self.assertIn("shell-v16-old", self.pg.evaluate("caches.keys()"))
        self.ctx.set_offline(True)
        self.pg.goto(self.url + "index.html")
        self.wait_version(self.pg, "v16-old")
        self.server.stale = False
        self.server.release = "v16-recovered"
        self.ctx.set_offline(False)
        self.wait_version(self.pg, "v16-recovered")

    def test_already_updated_worker_with_stale_page(self):
        # 模擬瀏覽器還原舊頁時，控制這頁的 worker 已經完成更新，沒有新的 controllerchange。
        self.pg.goto("about:blank")
        self.server.restores = 0
        self.pg.goto(self.url + "restored.html", wait_until="commit")
        self.wait_version(self.pg, "v16-old")
        self.assertEqual(self.server.restores, 2)
        self.assertEqual(self.pg.evaluate("sessionStorage.loads"), "3")
