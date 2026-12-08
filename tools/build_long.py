"""長期房價走勢（近 5 年）：補抓舊季檔的摘要，並產生網頁用的 long.json。

    python tools/build_long.py              # 每次最多補 4 季（GitHub Actions 用，幾次更新後就補齊 5 年）
    python tools/build_long.py --max 20     # 一次補齊
    python tools/build_long.py --no-fetch   # 只用已有的摘要重新產生 long.json

摘要格式升級（core/longterm.VERSION 變大）時，舊版的季檔會在缺的季補完後重抓，
不受 --max 限制、只受 --upgrade-minutes 時間上限（一季全國檔下載約 10 秒，一次就能全部升級）。

已經在 data/cache/plvr_tw 裡的季檔直接用，不重抓。摘要存在 data/tw/long/<季別>.json（存回專案），
原始季檔用完就丟，不佔快取空間。格式見 core/longterm.py。
"""
import argparse
import datetime
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import longterm, plvr, plvr_tw, prices  # noqa: E402
from core.taiwan import COUNTIES, NATION  # noqa: E402

LONG_DIR = os.path.join(ROOT, "data", "tw", "long")
WEB_TW = os.path.join(ROOT, "web", "data", "tw")
YEARS = 5
# 「近 5 年漲跌」比的是最近兩個「完整」季和 5 年前同樣兩季；資料只到齊到 3～5 個月前，最後一季常不完整而不算，
# 所以要往前多留約 4 季（月份從今天往回 YEARS*12+14 個月起），季檔也多抓 4 季，最早那幾個月才湊得齊
SEASONS = YEARS * 4 + 4
LEAD_MONTHS = YEARS * 12 + 14


def wanted_seasons(today):
    """最近 SEASONS 季（最新的可能還沒釋出，抓不到就跳過）。"""
    return [plvr.season_name(r, q) for r, q in plvr.season_candidates(today, SEASONS + 1)]


def fetch_season(name, insecure=False):
    """一季的全國摘要；尚未釋出回傳 None。"""
    cached = os.path.join(plvr_tw.CACHE, "season_" + name)
    if plvr_tw.is_done("season_" + name) or os.path.exists(os.path.join(cached, "_done")):
        summ, counts = longterm.season_summary_from_dir(cached)
        return summ, counts, "cache"
    url = "%s/DownloadSeason?season=%s&type=zip&fileName=lvr_landcsv.zip" % (plvr.BASE_URL, name)
    z = plvr.fetch(url, timeout=600, insecure=insecure)
    if z[:2] != b"PK":
        return None
    summ, counts = longterm.season_summary_from_zip(z)
    return summ, counts, "download"


def write_web(today):
    files = longterm.load_season_files(LONG_DIR)
    if not files:
        print("還沒有任何季檔摘要，略過 long.json")
        return 0
    end = today.strftime("%Y-%m")
    start = prices.ym_add(end, -LEAD_MONTHS)
    n = 0
    nation_merged, county_final = {}, {}
    for c in COUNTIES:
        code = c["code"]
        merged = longterm.merge(files, code)
        if not merged:
            continue
        recent = None
        bp = os.path.join(WEB_TW, code, "book.json")
        if os.path.exists(bp):
            with open(bp, encoding="utf-8") as f:
                recent = json.load(f)
        last = max((m for cats in merged.values() for ms in cats.values() for m in ms), default=start)
        months_end = (recent or {}).get("complete_through") or last     # 只畫到資料到齊的月份，最後一季才不會偏低
        months = prices.ym_range(start, months_end)
        recent_from = (recent or {}).get("months", [None])[0]
        book = longterm.long_book(merged, months, recent, recent_from)
        os.makedirs(os.path.join(WEB_TW, code), exist_ok=True)
        with open(os.path.join(WEB_TW, code, "long.json"), "w", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False, separators=(",", ":"))
        n += 1
        if c["short"] in merged:
            nation_merged[c["short"]] = merged[c["short"]]
        if c["short"] in book["data"]:              # 全縣市那一條（已接上近一年的統計），全台要用它來合計
            county_final[c["short"]] = {cat: {m: [cell["n"][i], cell["u"][i], cell["t"][i]] for i, m in enumerate(book["months"]) if cell["n"][i]}
                                        for cat, cell in book["data"][c["short"]].items()}
    if nation_merged:
        nat = None
        bp = os.path.join(WEB_TW, "book.json")
        if os.path.exists(bp):
            with open(bp, encoding="utf-8") as f:
                nat = json.load(f)
        months = prices.ym_range(start, (nat or {}).get("complete_through") or
                                 max(m for cats in nation_merged.values() for ms in cats.values() for m in ms))
        book = longterm.long_book(nation_merged, months, nat, (nat or {}).get("months", [None])[0])
        # 全台：整段都用「各縣市中位數依成交量加權」。不要在最近一年換成全台合併的中位數，
        # 兩種算法差一成多（台北把平均拉高），線會在一年前跳一階、近 5 年漲幅也會失真
        nat_cells = longterm.combine(list(county_final.values()))
        nat_line = longterm.long_book({NATION: nat_cells}, months)["data"].get(NATION)
        if nat_line:
            book["data"][NATION] = nat_line
        book["nation_method"] = "weighted_county_median"
        with open(os.path.join(WEB_TW, "long.json"), "w", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False, separators=(",", ":"))
    print("long.json：%d 縣市" % n)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=4, help="這次最多下載幾季")
    ap.add_argument("--upgrade-minutes", type=float, default=10, help="重抓舊格式摘要最多花幾分鐘")
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--insecure", action="store_true")
    args = ap.parse_args()
    today = datetime.date.today()
    os.makedirs(LONG_DIR, exist_ok=True)
    want = wanted_seasons(today)
    files = [f for f in longterm.load_season_files(LONG_DIR) if f.get("season")]
    have = {f["season"] for f in files}     # 壞掉的檔案不算，會重抓
    missing = [s for s in want if s not in have]
    # 舊格式的摘要（例如新竹市、嘉義市還沒分區）：先照用，缺的補完後再重抓升級
    old = [f["season"] for f in files if f["season"] in want and f.get("version", 1) < longterm.VERSION]
    fetched, upgraded, failed, broken = 0, 0, [], []
    t0 = time.time()
    if not args.no_fetch:
        for name in missing + sorted(old, reverse=True):          # 新的先補：近 3 年的漲跌會先出來
            is_upgrade = name in old
            if not is_upgrade and fetched >= args.max:
                continue
            if is_upgrade and time.time() - t0 > args.upgrade_minutes * 60:
                print("升級舊格式摘要的時間到了，其餘下次再做", flush=True)
                break
            try:
                r = fetch_season(name, args.insecure)
            except Exception as e:                  # 下載失敗、憑證錯誤、壞掉的 zip：這季先跳過，下次再補
                print("%s：下載失敗（%s）" % (name, e), flush=True)
                failed.append(name)
                if not isinstance(e, plvr.DownloadError):   # 連線問題下次會好；解析錯誤每次都會一樣，要有人看
                    broken.append("%s（%s）" % (name, e))
                continue
            if r is None:
                print("%s：尚未釋出或沒有檔案" % name, flush=True)
                continue
            summ, counts, how = r
            tmp = os.path.join(LONG_DIR, name + ".json.tmp")      # 先寫暫存檔再改名：中途中斷也不會留下壞檔
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"season": name, "version": longterm.VERSION, "built": today.isoformat(), "counts": counts,
                           "counties": summ},
                          f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, os.path.join(LONG_DIR, name + ".json"))
            if is_upgrade:
                upgraded += 1
            else:
                fetched += how == "download"
            print("%s：%s%s，%d 筆" % (name, "快取" if how == "cache" else "下載", "（升級格式）" if is_upgrade else "",
                                     sum(counts.values())), flush=True)
    # 超過 5 年的舊摘要刪掉，專案不會越來越大
    for name in sorted(have - set(want)):
        os.remove(os.path.join(LONG_DIR, name + ".json"))
        print("刪除過舊的摘要 %s" % name)
    # want[0] 是本季：季檔要等這一季結束才發布，沒有是正常的，不算「缺」
    cur, past = want[:1], want[1:]
    left = [s for s in past if not os.path.exists(os.path.join(LONG_DIR, s + ".json"))]
    cur_note = "，本季 %s 還沒發布" % cur[0] if cur and not os.path.exists(os.path.join(LONG_DIR, cur[0] + ".json")) else ""
    print("季檔摘要：%d / %d 季%s%s" % (len(past) - len(left), len(past), "（還缺 %s）" % "、".join(left) if left else "", cur_note))
    still_old = len(old) - upgraded
    if old:
        print("舊格式摘要升級：%d 季%s" % (upgraded, "，還有 %d 季下次再做" % still_old if still_old > 0 else "（全部完成）"))
    write_web(today)
    if failed:
        print("有 %d 季下載失敗：%s（下次更新再補）" % (len(failed), "、".join(failed)))
    for b in broken:
        print("[提醒] 長期走勢的季檔 %s 不是連線問題，重抓也不會好，要修解析程式" % b)


if __name__ == "__main__":
    main()
