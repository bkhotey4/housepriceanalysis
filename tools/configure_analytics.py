"""只在部署產物填入 Web Analytics 公開站點代號，無須 Cloudflare 帳號金鑰。"""
import os
import re
from pathlib import Path


def configure(web: Path, token: str) -> None:
    if token and not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("CF_WEB_ANALYTICS_TOKEN 必須是 Cloudflare Web Analytics 的 32 位公開站點代號")
    marker = 'src="js/analytics.js" data-site=""'
    pages = {}
    for name in ("index.html", "trend.html"):
        path = web / name
        html = path.read_text(encoding="utf-8")
        if html.count(marker) != 1:
            raise ValueError(f"{name} 的統計載入標記缺漏或重複")
        pages[path] = html.replace(marker, f'src="js/analytics.js" data-site="{token}"')
    if not token:
        print("::warning::未設定 CF_WEB_ANALYTICS_TOKEN，本次網站停用流量統計。")
        return
    for path, html in pages.items():
        path.write_text(html, encoding="utf-8")
    print("地圖與近期走勢頁已設定 Cloudflare Web Analytics。")


if __name__ == "__main__":
    configure(Path(__file__).resolve().parents[1] / "web", os.getenv("CF_WEB_ANALYTICS_TOKEN", "").strip())
