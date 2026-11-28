"""逐步下載全台各鄉鎮市區的道路位置（OpenStreetMap），存成網頁版用的格式。

    python tools/fetch_roads_tw.py --minutes 25     # 最多跑 25 分鐘，已下載的不重抓

輸出：web/data/tw/<縣市代碼>/roads/<鄉鎮市區>.json（和台南版 web/data/roads 相同格式）。
公開的 Overpass 伺服器是志工維運，所以一次只問一區、每區之間休息幾秒；
全台 368 區要分好幾次（GitHub Actions 每次自動續抓），沒抓到的區網頁上就只是沒有路段線條。
"""
import argparse
import datetime
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import roads  # noqa: E402
from core.taiwan import COUNTIES, load_towns, web_name, web_names  # noqa: E402

OUT = os.path.join(ROOT, "web", "data", "tw")
FAILS = os.path.join(ROOT, "data", "tw", "roads_fail.json")    # 各區抓不到的日子（存回專案，跨次累計）
GIVE_UP_DAYS = 4        # 最近 GIVE_UP_WINDOW 天內有 4 個不同的日子都抓不到（例如烏坵：OpenStreetMap 上幾乎沒有道路），就存成空的，一年後再試
GIVE_UP_WINDOW = 40     # 排程約 10 天一次：4 次都失敗大約要 30 天；更早的失敗（偶爾忙線）不算


_WEB = None


def out_path(code, town):
    """檔名用網站的寫法（實價登錄寫「台東市」、OSM 寫「臺東市」），網頁才找得到這一區的道路檔"""
    global _WEB
    if _WEB is None:
        _WEB = web_names()
    return os.path.join(OUT, code, "roads", "%s.json" % web_name(code, town, _WEB))


def stale_towns(only, towns):
    """超過一年沒更新的區，最舊的排前面（新路開通才看得到）；每次跑多少看時間預算"""
    year_ago = (datetime.date.today() - datetime.timedelta(days=365)).isoformat()
    old = []
    for c in COUNTIES:
        if c["code"] == "D" or (only and c["code"] not in only):      # 台南用自己整理的道路檔
            continue
        for t in towns.get(c["code"], []):
            path = out_path(c["code"], t["name"])
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as f:
                day = str(json.load(f).get("fetched") or "2026-10-01")[:10]      # 沒記日期的是 2026-10 抓的
            if day < year_ago:
                old.append((day, c, t["name"]))
    return [(c, name) for day, c, name in sorted(old, key=lambda x: x[0])]


def to_web(data):
    merged = {}
    for name, segs in data["roads"].items():
        chains = roads.merge_chains(segs)
        merged[name] = [[c for p in chain for c in (round(p[0], 5), round(p[1], 5))] for chain in chains]
    return {"roads": merged, "places": data.get("places", {}), "fetched": data.get("fetched", time.strftime("%Y-%m-%d"))}


def fetch_one(county, town):
    ql = roads.query(town, county, timeout=90)
    last = None
    for base in roads.ENDPOINTS:
        try:
            data = roads._ask(town, ql, base, "POST", 120, False)
            data["fetched"] = time.strftime("%Y-%m-%d")
            return data
        except Exception as e:
            last = e
            time.sleep(8)
    raise RuntimeError(str(last)[:200])


def load_fails():
    try:
        with open(FAILS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_fails(fails):
    os.makedirs(os.path.dirname(FAILS), exist_ok=True)
    with open(FAILS, "w", encoding="utf-8") as f:
        json.dump(fails, f, ensure_ascii=False, indent=1, sort_keys=True)


def write_town(code, town, data):
    os.makedirs(os.path.dirname(out_path(code, town)), exist_ok=True)
    with open(out_path(code, town), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))


def give_up(fails, c, town, today):
    """記一次失敗；累計到 GIVE_UP_DAYS 個不同日子就存空檔（網頁就不會每次叫瀏覽器自己去查、等一分多鐘再失敗）"""
    key = c["short"] + town
    since = (datetime.date.fromisoformat(today) - datetime.timedelta(days=GIVE_UP_WINDOW)).isoformat()
    days = fails[key] = [d for d in fails.get(key, []) if d > since]
    if today not in days:
        days.append(today)
    if len(days) < GIVE_UP_DAYS:
        return False
    write_town(c["code"], town, {"roads": {}, "places": {}, "fetched": today,
                                 "empty": "OpenStreetMap 連續 %d 天都抓不到這一區的道路" % len(days)})
    del fails[key]
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=25)
    ap.add_argument("--only", help="只抓某些縣市代碼，例如 A,F")
    args = ap.parse_args()
    t_end = time.time() + args.minutes * 60
    # 台南沿用已經整理好的 web/data/roads
    legacy = os.path.join(ROOT, "web", "data", "roads")
    if os.path.isdir(legacy):
        os.makedirs(os.path.join(OUT, "D", "roads"), exist_ok=True)
        for f in os.listdir(legacy):
            dst = os.path.join(OUT, "D", "roads", f)
            if f.endswith(".json") and not os.path.exists(dst):
                shutil.copyfile(os.path.join(legacy, f), dst)
    towns = load_towns()
    only = set((args.only or "").upper().split(",")) - {""}
    todo = [(c, t["name"]) for c in COUNTIES if (not only or c["code"] in only)
            for t in towns.get(c["code"], []) if not os.path.exists(out_path(c["code"], t["name"]))]
    todo += stale_towns(only, towns)
    print("待下載 %d 區" % len(todo), flush=True)
    done = fail = 0
    fails, today = load_fails(), time.strftime("%Y-%m-%d")
    for c, town in todo:
        if time.time() > t_end:
            break
        try:
            data = to_web(fetch_one(c["name"], town))
            write_town(c["code"], town, data)
            fails.pop(c["short"] + town, None)
            done += 1
            print("  %s%s：%d 條路" % (c["short"], town, len(data["roads"])), flush=True)
        except Exception as e:
            fail += 1
            n = len(fails.get(c["short"] + town, [])) + (today not in fails.get(c["short"] + town, []))
            if give_up(fails, c, town, today):
                print("  %s%s 失敗：%s（已連續 %d 天，先存成沒有道路，一年後再試）" % (c["short"], town, e, n), flush=True)
            else:
                print("  %s%s 失敗：%s（第 %d 天）" % (c["short"], town, e, n), flush=True)
        save_fails(fails)
        time.sleep(4)
    print("本次完成 %d 區、失敗 %d 區、剩 %d 區" % (done, fail, len(todo) - done))


if __name__ == "__main__":
    main()
