"""建照開放資料與建商案件進度。

    python tools/build_permits.py                     # GitHub Actions 連得到的縣市（新竹市、新北市）
    python tools/build_permits.py --only H,B,E,G      # 其他用同一套建管系統的縣市：從 GitHub 連不到，要在台灣的電腦上試

整理結果存在 data/tw/permits/<代碼>.json（存回專案；抓不到時沿用上次的），網頁用的是 web/data/tw/<代碼>/permits.json。
再拿建照、使用執照和預售屋備查（tools/build_buildcase.py 下載的 zip）比對 data/landbank.json，
有新進展的寫到 data/tw/landprogress.json 與 web/data/tw/landprogress.json。不會改 landbank.json 本身。
"""
import argparse
import csv
import datetime
import io
import json
import os
import sys
import time
import urllib.parse
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import buildcase, geo, permits, plvr, taiwan  # noqa: E402
from core.datacheck import LAND_STATUS  # noqa: E402
from tools import build_buildcase  # noqa: E402

STATE = os.path.join(ROOT, "data", "tw", "permits")
PROGRESS = os.path.join(ROOT, "data", "tw", "landprogress.json")
WEB_TW = os.path.join(ROOT, "web", "data", "tw")
API = "https://%s/opendata/OpenDataSearchUrl.do"
HOSTS = {"O": "build.hccg.gov.tw", "H": "building.tycg.gov.tw", "B": "mcgbm.taichung.gov.tw", "E": "buildmis.kcg.gov.tw",
         "G": "building.e-land.gov.tw"}
NTPC = "https://data.ntpc.gov.tw/api/datasets/c1487d7b-fff1-43d3-a2ce-4716eab4d286/csv/file"
NTPC_PAGE = "https://data.gov.tw/dataset/123639"
CLOUD = ["O", "F"]       # GitHub Actions 連得到的（2026-12 實測：桃園、高雄、宜蘭連線逾時，台中回 HTTP 503）
KEEP_MONTHS = 24
RECHECK = 3              # 最近幾個月每次重抓（會陸續補登、變更設計）
MAX_PAGES = 30
STALE_DAYS = 45


def months_back(today, n):
    """[(西元年, 月)…]，從本月往回 n 個月。"""
    k = today.year * 12 + today.month - 1
    return [((k - i) // 12, (k - i) % 12 + 1) for i in range(n)]


def load(code):
    try:
        with open(os.path.join(STATE, "%s.json" % code), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"fetched": "", "months": [], "items": []}


def save(code, st):
    """每案一行：存回專案時 git 差異才看得懂，也比較小。"""
    os.makedirs(STATE, exist_ok=True)
    head = json.dumps({k: v for k, v in st.items() if k != "items"}, ensure_ascii=False)
    body = ",\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in st["items"])
    with open(os.path.join(STATE, "%s.json" % code), "w", encoding="utf-8") as f:
        f.write('%s, "items": [\n%s\n]}\n' % (head[:-1], body))


def fetch_api(code, st, today, dists, sleep=time.sleep):
    months, got, done, fails = months_back(today, KEEP_MONTHS), [], set(st.get("months", [])), 0
    for i, (y, m) in enumerate(months):
        key = "%04d-%02d" % (y, m)
        if i >= RECHECK and key in done:
            continue
        try:
            for page in range(MAX_PAGES):
                q = {"d": "OPENDATA", "c": "BUILDLIC", "Start": page * 100 + 1, "執照類別": "建造執照",
                     "發照日期": "%d年%02d月" % (y - 1911, m)}               # 月份要補零，不然會查回空的
                rows = permits.parse_api(plvr.fetch(API % HOSTS[code] + "?" + urllib.parse.urlencode(q), timeout=40).decode("utf-8", "replace"))
                got += [p for p in (permits.from_api(r, dists) for r in rows) if p]
                sleep(0.5)
                if len(rows) < 100:
                    break
            done.add(key)
        except (plvr.DownloadError, plvr.CertError, ValueError) as e:
            fails += 1
            print("  %s %s 抓不到：%s" % (code, key, e), flush=True)
            if fails >= 2:                                                  # 連不上就不要每個月都等逾時
                break
    if fails >= 2 and not got:
        return None
    keep = ["%04d-%02d" % x for x in months]
    return got, sorted(k for k in done if k in keep)


def fetch_ntpc(dists):
    text = plvr.fetch(NTPC, timeout=120).decode("utf-8-sig", "replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "license_number" not in rows[0]:
        raise plvr.DownloadError("新北市建築執照存查的欄位改了")
    return permits.from_ntpc(rows, dists)


def update(code, today, dists, sleep=time.sleep):
    st = load(code)
    y, m = months_back(today, KEEP_MONTHS)[-1]
    try:
        r = (fetch_ntpc(dists), []) if code == "F" else fetch_api(code, st, today, dists, sleep)
    except (plvr.DownloadError, plvr.CertError, ValueError) as e:
        print("  %s 抓不到：%s" % (code, e), flush=True)
        r = None
    if r is None:
        last = st["fetched"]
        if not last or (today - datetime.date.fromisoformat(last)).days > STALE_DAYS:
            print("[提醒] %s的建照資料抓不到（上次成功：%s）" % (taiwan.BY_CODE[code]["short"], last or "還沒有"))
        return st
    new, months = r
    items = permits.merge(st["items"], [p for p in new if permits.big_enough(p)], "%04d-%02d-01" % (y, m))
    st = {"fetched": today.isoformat(), "months": months, "items": items}
    save(code, st)
    return st


def write_web(code, st, today):
    """列：[行政區, 發照日期, 執照號碼, 起造人, 戶數, 地上層, 地下層, 總樓地板坪數, 用途, 第一筆地號, 地號筆數, 是否變更設計]"""
    kind = "使用執照" if code == "F" else "建造執照"
    rows = []
    for p in st["items"]:
        s = p["sites"][0] if p["sites"] else None
        lot = "%s%s%s" % (s[0], s[1], "-" + s[2] if s[2] else "") if s else ""
        rows.append([p["dist"], p["date"], p["no"], p["owner"], p["units"], p["up"], p["down"], p["area_ping"], p["use"], lot,
                     len(p["sites"]), 1 if p["changed"] else 0])
    out = {"kind": kind, "url": NTPC_PAGE if code == "F" else "https://%s/" % HOSTS[code], "built": today.isoformat(),
           "fetched": st["fetched"], "latest": max((p["date"] for p in st["items"]), default=""), "rows": rows}
    os.makedirs(os.path.join(WEB_TW, code), exist_ok=True)
    with open(os.path.join(WEB_TW, code, "permits.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))


def buildcase_cases():
    """預售屋備查 zip（build_buildcase 剛下載的那份）→ {縣市代碼: [case…]}；沒有檔案就是空的。"""
    out = {}
    try:
        with zipfile.ZipFile(build_buildcase.cached_path()) as z:
            names = {n.split("/")[-1].lower(): n for n in z.namelist()}
            for c in taiwan.COUNTIES:
                a, b = (names.get("%s_lvr_%s.csv" % (c["code"].lower(), k)) for k in ("buildcase", "buildingland"))
                if not a:
                    continue
                lands = buildcase.parse_lands(z.read(b).decode("utf-8-sig", "replace")) if b else {}
                for x in buildcase.parse_cases(z.read(a).decode("utf-8-sig", "replace"))[0]:
                    # 約四成建案沒有地號清單，有些把地號寫在坐落街道（「湖前段11地號」）
                    sites = [s for t in lands.get(x["id"]) or [x["street"]] for s in permits.sites_of(t)]
                    dist = "" if x["dist"] in (c["name"], c["short"]) else x["dist"]      # 新竹市、嘉義市只寫市名：當成不知道哪一區
                    out.setdefault(c["code"], []).append({
                        "kind": "預售備查", "date": x["date"], "owner": x["owner"], "dist": dist, "sites": sites, "units": x["units"],
                        "title": "內政部預售屋建案備查 %s" % x["name"], "url": build_buildcase.URL})
    except (OSError, zipfile.BadZipFile) as e:
        print("沒有預售屋備查的檔案可以比對：%s" % e)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(CLOUD), help="縣市代碼，逗號分隔")
    codes = [c for c in ap.parse_args(argv).only.split(",") if c]
    if any(c != "F" and c not in HOSTS for c in codes):
        ap.error("只支援 %s" % "、".join(["F", *HOSTS]))
    today = datetime.date.today()
    towns = taiwan.load_web_towns()
    for code in codes:
        update(code, today, towns.get(code, []))
    # 網頁與比對用「專案裡有的每一個縣市」（別台電腦抓好存回來的也算）
    cases = buildcase_cases()
    for code in ["F", *HOSTS]:
        st = load(code)
        if not st["fetched"]:
            continue
        write_web(code, st, today)
        url = NTPC_PAGE if code == "F" else API % HOSTS[code]
        cases.setdefault(code, []).extend({**p, "title": "%s %s" % (p["kind"], p["no"]), "url": url} for p in st["items"])
        print("%s：%d 案（%s 取得，最新 %s，%d 案有行政區）" % (taiwan.BY_CODE[code]["short"], len(st["items"]), st["fetched"],
              max((p["date"] for p in st["items"]), default="—"), sum(1 for p in st["items"] if p["dist"])))
    items = geo.load_json("landbank.json")["items"]
    found = permits.link(items, cases, LAND_STATUS)
    out = {"built": today.isoformat(), "items": found}
    for path in (PROGRESS, os.path.join(WEB_TW, "landprogress.json")):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    n = sum(len(v) for v in cases.values())
    print("建商案件進度：%d 筆購地紀錄對 %d 件建照與備查（%d 件看得出地段），%d 筆有新進展" % (
        len(items), n, sum(1 for v in cases.values() for c in v if c["sites"]), len(found)))
    for p in found:
        print("  [%s] %s %s → %s（%s %s）" % (p["level"], p["developer"], p["location"][:24], p["status"], p["date"], p["title"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
