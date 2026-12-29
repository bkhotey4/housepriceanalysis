"""只在部署產物填入 Web Analytics 公開站點代號，無須 Cloudflare 帳號金鑰。"""
import argparse
import base64
import hashlib
import json
import os
import re
from pathlib import Path


GITHUB_HOST = "bkhotey4.github.io"
GITHUB_HOME = f"https://{GITHUB_HOST}/housepriceanalysis/"
TEMP_HOME = "https://tw-homeatlas.pages.dev/"
ATLAS_HOST = "housepricetw.pages.dev"
ISSUES = "https://github.com/bkhotey4/housepriceanalysis/issues/new"


def configure(web: Path, token: str, host: str = GITHUB_HOST) -> None:
    if host not in (GITHUB_HOST, ATLAS_HOST):
        raise ValueError("不支援的站台")
    if token and not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("CF_WEB_ANALYTICS_TOKEN 必須是 Cloudflare Web Analytics 的 32 位公開站點代號")
    marker = r'src="js/analytics\.js" data-site=""'
    if host == ATLAS_HOST:
        marker = r'src="js/analytics\.js" data-site="(?:[0-9a-f]{32})?"(?: data-host="bkhotey4\.github\.io")?'
    pages = {}
    for name in ("index.html", "trend.html"):
        path = web / name
        html = path.read_text(encoding="utf-8")
        if len(re.findall(marker, html)) != 1:
            raise ValueError(f"{name} 的統計載入標記缺漏或重複")
        pages[path] = re.sub(marker, f'src="js/analytics.js" data-site="{token}" data-host="{host}"', html)
    if not token:
        if host == ATLAS_HOST:
            raise ValueError("缺少新站專用的公開站點代號")
        print("::warning::未設定 CF_WEB_ANALYTICS_TOKEN，本次網站停用流量統計。")
        return
    for path, html in pages.items():
        path.write_text(html, encoding="utf-8")
    print("地圖與近期走勢頁已設定 Cloudflare Web Analytics。")


def prepare_atlas(site: Path, token: str) -> None:
    """處理從 github-pages 下載的副本。保留舊站及其 PWA 的識別與統計。"""
    if site.resolve() == Path(__file__).resolve().parents[1] / "web":
        raise ValueError("請使用建置產物副本")
    configure(site, token, ATLAS_HOST)
    # 兩個 Cloudflare 專案共用發布分支，只有暫用網址需要跳轉。
    for name in ("index.html", "trend.html", "watch-transfer.html"):
        page = site / name
        html = page.read_text(encoding="utf-8")
        marker = f'data-legacy="{GITHUB_HOME}"'
        if html.count(marker) != 1:
            raise ValueError(f"{name} 的舊站入口缺漏或重複")
        page.write_text(html.replace(marker, f'data-legacy="{TEMP_HOME}"'), encoding="utf-8")
    manifest = site / "manifest.webmanifest"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data.update(id="/", name="台灣房價地圖", short_name="房價地圖")
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    status = site / "data/status.json"
    record = json.loads(status.read_text(encoding="utf-8"))
    record.pop("run_url", None)
    status.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    (site / "README.md").unlink(missing_ok=True)
    page = site / "index.html"
    html = page.read_text(encoding="utf-8")
    if html.count(ISSUES) != 1:
        raise ValueError("找不到問題回報連結")
    page.write_text(html.replace(ISSUES, "/report-issue"), encoding="utf-8")
    # 接收頁只比對兩個來源的完整指紋，公開頁面不嵌入個人帳號名稱。
    origins = (f"https://{GITHUB_HOST}", TEMP_HOME.rstrip("/"))
    allow = " ".join(base64.b64encode(hashlib.sha256(x.encode()).digest()).decode() for x in origins)
    receiver = site / "watch-transfer.html"
    template = receiver.read_text(encoding="utf-8")
    marker = 'name="watch-origins" content=""'
    if template.count(marker) != 1:
        raise ValueError("找不到看屋移轉來源設定")
    receiver.write_text(template.replace(marker, f'name="watch-origins" content="{allow}"'), encoding="utf-8")
    # 只有訪客主動點擊問題回報或舊站清單入口時才離站。
    (site / "_redirects").write_text(
        f"/report-issue {ISSUES} 302\n/old-backup {GITHUB_HOME}?backup=1 302\n"
        f"/old-watch {GITHUB_HOME}watch-transfer.html 302\n", encoding="utf-8")
    (site / "404.html").write_text('<!doctype html><meta charset="utf-8"><title>找不到頁面</title><a href="/">返回台灣房價地圖</a>', encoding="utf-8")
    for path in site.rglob("*"):
        if path.is_file() and path.suffix in {".js", ".json", ".html", ".css", ".webmanifest"}:
            if b"bkhotey4" in path.read_bytes().lower():
                raise ValueError(f"公開站台仍含帳號名稱 {path.relative_to(site)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--atlas", type=Path, help="使用已建置的網站副本產生 Cloudflare Pages 版本")
    args = parser.parse_args()
    if args.atlas:
        prepare_atlas(args.atlas, os.getenv("ATLAS_WEB_ANALYTICS_TOKEN", "").strip())
    else:
        configure(Path(__file__).resolve().parents[1] / "web", os.getenv("CF_WEB_ANALYTICS_TOKEN", "").strip())
