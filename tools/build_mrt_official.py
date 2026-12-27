"""為每週查證保留臺南市捷運工程處公布的階段、公告日期及連結。抓取日不等於逐線查證日。"""
import datetime
import html
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import plvr  # noqa: E402

SOURCE = "https://traffic.tainan.gov.tw/RTO/"
OUTPUT = ROOT / "data" / "tw" / "mrt_official.json"
PRIORITY = {"第一期藍線", "第一期藍線延伸線", "綠線", "紅線", "深綠線", "黃線"}


def parse(page):
    stages = {}
    for name, stage in re.findall(r'<div class="schedule_tit\b[^"]*">\s*([^：<]+)：([^<]+)</div>', page):
        stages[name.strip()] = stage.strip()
    if any(not stages.get(name) for name in PRIORITY):
        raise ValueError("捷運工程處優先路網不完整")
    news = []
    for path, body in re.findall(r'<a [^>]*href="(/RTO/Announcement/bulletin\?[^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        date = re.search(r'news-date[^>]*>\s*(\d{3})-(\d+)-(\d+)', body)
        title = re.search(r'news-txt[^>]*>([^<]+)', body)
        if not date or not title:
            continue
        year, month, day = map(int, date.groups())
        news.append({"date": datetime.date(year + 1911, month, day).isoformat(),
                     "title": html.unescape(title[1]).strip(), "url": urljoin(SOURCE, html.unescape(path))})
    if not news:
        raise ValueError("沒有讀到捷運工程處公告")
    return {"source": SOURCE, "stages": stages, "news": sorted(news, key=lambda n: n["date"], reverse=True)}


def update(path=OUTPUT):
    for attempt in range(3):
        try:
            data = parse(plvr.fetch(SOURCE, timeout=15).decode("utf-8"))
            break
        except (plvr.DownloadError, plvr.CertError, ValueError):
            if attempt == 2:
                raise
            time.sleep(3)
    data["fetched"] = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    print("臺南捷運工程處 %s，%d 條優先路線、%d 則公告" % (data["fetched"], len(data["stages"]), len(data["news"])))


if __name__ == "__main__":
    try:
        update()
    except (plvr.DownloadError, plvr.CertError, ValueError) as e:
        print("[提醒] 臺南捷運工程處資料抓取失敗，保留前次紀錄，未變更查證日（%s）" % e)
