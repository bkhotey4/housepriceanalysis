"""全台門牌更新。執行 python -m tools.update_house_numbers [--dry-run]。"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import http.client
import io
import json
import re
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

from tools import build_house_numbers as index
from tools import lodging_points


OA = "https://raw.githubusercontent.com/openaddresses/openaddresses/master/sources/tw/"
TAICHUNG = "https://opendata.taichung.gov.tw/swagger/api-docs/" + quote("臺中市政府數位發展局") + ".yaml"
TC_DOWNLOAD = "https://newdatacenter.taichung.gov.tw/api/v1/no-auth/resource.download?rid="
TC_PREVIEW = "https://opendata.taichung.gov.tw/api/v1/data_store.view?rid="
PBF = "https://download.geofabrik.de/asia/taiwan-latest.osm.pbf"
OSM = ("G", "Z")
TZ = dt.timezone(dt.timedelta(hours=8))
BASELINE = "2026-12-28"  # 首次匯入 22 縣市門牌的日期
MIB = 1024 * 1024


def fetch(url, dest=None, limit=2 * MIB):
    """清單回傳文字，大檔串流到暫存目錄並計算校驗值。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": "housepriceanalysis/1.0 (https://github.com/bkhotey4/housepriceanalysis)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90 if dest else 20) as res:
                if urlsplit(res.geturl()).scheme != "https":
                    raise ValueError("下載連結需使用 HTTPS")
                if not dest:
                    body = res.read(limit + 1)
                    if len(body) > limit:
                        raise ValueError("來源清單過大")
                    return body.decode("utf-8-sig").lstrip("\ufeff")
                sha = hashlib.sha256()
                md5 = hashlib.md5(usedforsecurity=False)  # Geofabrik 的公開檔案識別值
                with dest.open("wb") as f:
                    while chunk := res.read(MIB):
                        if f.tell() + len(chunk) > limit:
                            raise ValueError("原始檔超過容量限制")
                        sha.update(chunk)
                        md5.update(chunk)
                        f.write(chunk)
                size = dest.stat().st_size
                if not size or size != int(res.headers.get("Content-Length", size)):
                    raise OSError("下載不完整")
                return sha.hexdigest(), md5.hexdigest()
        except (OSError, http.client.IncompleteRead):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def oa_source(old):
    """依 OpenAddresses 的縣市定義找新版 ZIP，資料期別優先取檔名，避免誤用整理時間。"""
    slug = Path(old["file"]).stem
    suffix = "regionwide-zh.json" if slug == "mia" else "regionwide.json"
    item = json.loads(fetch(OA + slug + "/" + suffix))
    if item["coverage"]["ISO 3166"]["alpha2"] != "TW-" + slug.upper():
        raise ValueError("縣市代碼不符")
    layer, = item["layers"]["addresses"]
    if layer["license"]["text"] not in ("Open Government Data License, version 1.0", "CC BY 4.0"):
        raise ValueError("來源授權有變更，需人工核對")
    url = layer["data"]
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != "data.openaddresses.io"
            or not parts.path.lower().endswith(".zip") or layer["conform"]["format"] != "csv"):
        raise ValueError("OpenAddresses 來源網址或檔案格式有變更")
    if url == old["data"]:
        return old
    period = re.search(r"(20\d\d)(?:[-_](\d{1,2})(?!\d))?", parts.path.split("/")[-1])
    if not period:
        # 新竹市舊格式只有上架時間，沒有另外標示資料月份。
        period = re.search(r"/(20\d\d)-(\d\d)-\d\d-", parts.path)
    if not period:
        raise ValueError("無法判斷資料期別")
    year, month = period.groups()
    return dict(old, data=url, month=f"{year}-{int(month):02d}" if month else year)


def taichung_catalog():
    # 依市府公開目錄找年度清單，資源識別碼可能隨年度變更。
    catalog = fetch(TAICHUNG)
    files = []
    for entry in re.split(r"(?m)^  (?=['\"]?/api/)", catalog):
        rid = re.match(r"['\"]?/api/v1/no-auth/resource\.download\?rid=([a-f0-9-]{36})", entry)
        title = re.search(r"[臺台]中市(\d{3})年[^\n]*GIS門牌資料", entry)
        if rid and title and "CSV" in entry.upper():
            files.append((int(title[1]), rid[1]))
    if not files:
        raise ValueError("臺中市目錄找不到年度門牌清單")
    return max(files)


def taichung_month(rows, year):
    options = []
    for row in rows:
        name = re.search(r"(\d{3})年(0?[1-9]|1[0-2])月GIS門牌", row["檔案名稱"])
        key = re.match(r"https://drive\.google\.com/file/d/([A-Za-z0-9_-]+)/", row["地圖網址"])
        if name and int(name[1]) == year and key:
            options.append((f"{year + 1911}-{int(name[2]):02d}", key[1]))
    if not options:
        raise ValueError("臺中市找不到可用的月檔")
    return max(options)


def taichung_preview(year, rid):
    # 與市府開放資料平臺「預覽」使用相同的資料。整年最多 12 份，檢查回傳筆數以免截斷。
    result = json.loads(fetch(TC_PREVIEW + rid + "&limit=20"))
    data = result["payload"]
    if result["success"] is not True or len(data["records"]) != data["total"]:
        raise ValueError("市府月檔清單不完整")
    columns = {f["title"].lstrip("\ufeff"): f["field"] for f in data["fields"]}
    rows = [{k: rec[columns[k]] for k in ("檔案名稱", "地圖網址")} for rec in data["records"]]
    return taichung_month(rows, year)


def taichung_source(old):
    try:
        year, rid = taichung_catalog()
    except (OSError, http.client.HTTPException, ValueError) as exc:
        # 目錄站和下載站分開運作。目錄站暫時無法連線時，用上次確認的年度清單。
        print(f"臺中市目錄無法讀取，重查上次的市府月檔清單：{exc}")
        year, rid = old["catalog_year"], old["catalog_id"]
    try:
        month, key = taichung_preview(year, rid)
        if month < old["month"]:
            raise ValueError("預覽清單期別早於本站")
        print(f"臺中市開放資料平臺 API 已確認市府月檔 {month}")
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"臺中市預覽無法確認月檔，改查市府 CSV：{exc}")
        text = fetch(TC_DOWNLOAD + rid)
        month, key = taichung_month(csv.DictReader(io.StringIO(text, newline="")), year)
        print(f"臺中市 CSV 已確認市府月檔 {month}")
    return dict(old, month=month, catalog_year=year, catalog_id=rid,
                file="hpa-tc-" + month.replace("-", "") + ".csv",
                data=f"https://drive.google.com/file/d/{key}/view")


def osm_source(old, work):
    """兩縣共用一份臺灣摘錄。相同版本只下載公開校驗檔。"""
    md5 = fetch(PBF + ".md5").split()[0]
    if not re.fullmatch(r"[a-f0-9]{32}", md5):
        raise ValueError("OpenStreetMap 校驗檔格式錯誤")
    if all(old[c].get("md5") == md5 for c in OSM):
        return None
    path = work / "taiwan.osm.pbf"
    sha, actual = fetch(PBF, path, 640 * MIB)
    if actual != md5:
        raise ValueError("臺灣摘錄與校驗檔不一致")
    import osmium
    with osmium.io.Reader(str(path), osmium.osm.NOTHING) as reader:
        stamp = reader.header().get("osmosis_replication_timestamp")
    day = dt.date.fromisoformat(stamp[:10])
    return ({"month": stamp[:7], "sha256": sha, "md5": md5,
             "data": PBF.replace("taiwan-latest", day.strftime("taiwan/taiwan-%y%m%d"))},
            index.osm_rows(path))


def validate(points, old_dir, towns):
    """逐區檢查完整性，防止漏檔、大量掉點或整批投影偏移。"""
    for town in towns:
        streets = points.get(town)
        if not streets:
            raise ValueError(f"{town} 缺少門牌")
        with gzip.open(old_dir / (town + ".json.gz")) as f:
            old = json.load(f)["streets"]
        total = sum(map(len, old.values()))
        count = sum(map(len, streets.values()))
        if count < total * 0.9:
            raise ValueError(f"{town} 門牌數從 {total} 降至 {count}")
        stable = 0
        for street, houses in old.items():
            new = streets.get(street, {})
            for number, (lat, lng) in houses.items():
                pos = new.get(number)
                if pos and abs(pos[0] - lat) < 0.003 and abs(pos[1] - lng) < 0.003:
                    stable += 1
        if stable < total * 0.8:
            raise ValueError(f"{town} 超過兩成既有門牌消失或座標大幅移動")


def update_one(code, old, towns, work, dest, today, osm, alternate=False):
    if code in OSM:
        if osm is None or old.get("md5") == osm[0]["md5"]:
            return old
        source = dict(old, **osm[0])
        rows = osm[1][code]
    else:
        if alternate:
            source = oa_source(dict(old, file="txg.zip"))
            # 市府月檔常比備援版本新，避免倒退或以較舊的 ZIP 取代同月份市府原檔。
            if source["month"] <= old["month"] and old["file"].endswith(".csv"):
                print(f"臺中市 OpenAddresses 期別 {source['month']}，保留市府 {old['month']} 門牌")
                return old
        elif code == "B":
            source = taichung_source(old)
            if source.get("catalog_year", 0) + 1911 < int(today[:4]) and source["month"] <= old["month"]:
                raise OSError("尚未取得新年度清單，另查備援版本")
        else:
            source = oa_source(old)
        if source["data"] == old["data"] and source["month"] == old["month"]:
            return source
    month = source["month"]
    if not re.fullmatch(r"20\d\d(?:-(?:0[1-9]|1[0-2]))?", month) or not old["month"] <= month <= today[:7]:
        raise ValueError(f"無法採用來源期別 {month}，現有 {old['month']}")
    if code not in OSM:
        url = source["data"]
        if code == "B" and source["file"].endswith(".csv"):
            key = url.split("/")[-2]
            url = f"https://drive.usercontent.google.com/download?id={key}&export=download&confirm=t"
        path = work / source["file"]
        source["sha256"], _ = fetch(url, path, 384 * MIB if code == "B" else 128 * MIB)
        rows = index.csv_rows(path, code)
    if source["sha256"] == old["sha256"] and month == old["month"]:
        return source
    points = index.build(rows, towns)
    validate(points, dest / code, towns)
    index.write_points(code, points, towns, source, work)
    return source


def refresh_lodging(dest, work, towns, today, previous):
    archive = work / "Hotel-json.zip"
    try:
        fetch(lodging_points.URL, archive, 32 * MIB)
        info = lodging_points.install(archive, dest, towns, today)
        print(f"交通部觀光署旅宿參考點 {info['date']} {info['counts']}")
        return info
    except Exception as exc:
        print(f"[提醒] 旅宿參考點保留舊版：{type(exc).__name__} {str(exc)[:180]}")
        return dict(previous, retained=True)


def refresh(dest, towns, work, today):
    sources = json.loads((dest / "sources.json").read_text(encoding="utf-8"))
    if sources.keys() != towns.keys() or len(sources) != 22:
        raise ValueError("門牌來源與全台行政區清單不符")
    status_path = dest / "status.json"
    last = json.loads(status_path.read_text(encoding="utf-8")) if status_path.exists() else {}
    previous = last.get("counties", {})
    status = {"checked_at": today, "counties": {}}
    osm, osm_error = None, None
    try:
        osm = osm_source(sources, work)
    except Exception as exc:
        osm_error = exc
    for code, old in sources.items():
        name = old["name"]
        updated = previous.get(code, {}).get("updated_at", BASELINE)
        fallback = False
        try:
            if code in OSM and osm_error:
                raise ValueError(f"OpenStreetMap 來源失敗：{osm_error}")
            try:
                county = update_one(code, old, towns[code], work, dest, today, osm)
            except (OSError, http.client.HTTPException) as exc:
                if code != "B" or (work / code).exists():
                    raise
                print(f"臺中市來源連線失敗，改查 OpenAddresses 整理的市府門牌：{exc}")
                fallback = True
                county = update_one(code, old, towns[code], work, dest, today, osm, alternate=True)
        except Exception as exc:
            # 個別來源異常不影響其他縣市。目標目錄是舊版副本，寫入失敗的暫存索引不會被移入。
            state = "retained"
            print(f"[提醒] {name}門牌保留舊版：{type(exc).__name__} {str(exc)[:180]}", flush=True)
        else:
            sources[code] = county
            if (work / code).is_dir():
                shutil.rmtree(dest / code)
                (work / code).rename(dest / code)
                updated, state = today, "updated"
            else:
                state = "current"
        status["counties"][code] = {"month": sources[code]["month"], "updated_at": updated, "state": state}
        if fallback and state != "retained":
            status["counties"][code]["via"] = "OpenAddresses"
        print(f"{name} {sources[code]['month']} {state}", flush=True)
    status["lodging"] = refresh_lodging(dest, work, towns, today, last.get("lodging", {}))
    for name, data in (("sources.json", sources), ("status.json", status)):
        (dest / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="實際檢查與轉檔，但不替換網站資料")
    args = parser.parse_args()
    raw = json.loads((index.ROOT / "data/tw/towns.json").read_text(encoding="utf-8"))["towns"]
    towns = {code: {index.norm(d["name"]) for d in districts} for code, districts in raw.items()}
    # 整份檢查在同一磁碟的副本完成。中斷時不會提交到一半的門牌、期別或校驗值。
    with tempfile.TemporaryDirectory(dir=index.ROOT, prefix=".addresses-") as tmp:
        work = Path(tmp)
        dest = work / "next"
        shutil.copytree(index.OUT, dest)
        status = refresh(dest, towns, work, dt.datetime.now(TZ).date().isoformat())
        failed = [k for k, v in status["counties"].items() if v["state"] == "retained"]
        print(f"22 縣市完成檢查，{len(failed)} 個縣市因異常保留原資料")
        if args.dry_run:
            return int(bool(failed or status["lodging"].get("retained")))
        backup = work / "previous"
        index.OUT.rename(backup)
        try:
            dest.rename(index.OUT)
        except BaseException:
            backup.rename(index.OUT)
            raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
