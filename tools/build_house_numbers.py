"""重建全台門牌索引。原始檔、授權及執行方式見 web/README.md。"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data" / "addresses"
SOURCES = json.loads((OUT / "sources.json").read_text(encoding="utf-8"))
# 臺中原始檔的鄉鎮市區代碼為 6600100 至 6602900，與網站顯示順序不同。
TAICHUNG = {f"66{i:03}00": name for i, name in enumerate(
    ("中區 東區 南區 西區 北區 西屯區 南屯區 北屯區 豐原區 東勢區 大甲區 清水區 沙鹿區 梧棲區 "
     "后里區 神岡區 潭子區 大雅區 新社區 石岡區 外埔區 大安區 烏日區 大肚區 龍井區 霧峰區 "
     "太平區 大里區 和平區").split(), 1)}
NUMBER = re.compile(r"(\d+(?:之\d+)*號(?:之\d+)?)([地下一二三四五六七八九十百零〇\d]+樓(?:之\d+)?)?")
ADDRESS = re.compile(r"(.+?)(\d+(?:之\d+)*號.*)")
SECTION = re.compile(r"(大道|路|街)([1-9]|10)段")
OLD_NAMES = {"頭份鎮": "頭份市", "員林鎮": "員林市"}


def norm(value):
    return "".join(unicodedata.normalize("NFKC", value).split()).replace("臺", "台")


def csv_rows(path, code):
    if code == "B" and path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                street = (row["街、路段"] or row["地區"]) + row["巷"] + row["弄"]
                yield TAICHUNG[row["鄉鎮市區代碼"]], street, row["號"], row["WGS84緯度"], row["WGS84經度"]
        return
    with zipfile.ZipFile(path) as z:
        info, = [i for i in z.infolist() if i.filename.lower().endswith(".csv") and not i.filename.startswith("__")]
        if info.file_size > 1024 ** 3:
            raise ValueError("門牌 CSV 容量異常")
        with io.TextIOWrapper(z.open(info), encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if norm(row["county"]) != norm(SOURCES[code]["name"]):
                    raise ValueError(f"{code} 原始檔縣市不符")
                if code == "O":  # 新竹市未分欄
                    parts = ADDRESS.fullmatch(norm(row["address"]))
                    if parts:
                        yield row["town"], *parts.groups(), row["Y"], row["X"]
                    continue
                street = (row["street"] or row["area"] or row["village"]) + row["lane"] + row["alley"]
                number = row["number"]
                if code == "J":  # 新竹縣欄位內的巷、弄、號分別編成 G-、H-、I-
                    street = street.replace("G-", "巷").replace("H-", "弄")
                    number = number.replace("I-", "號")
                yield row["town"], street, number, row["y_4326"], row["x_4326"]


def osm_rows(path):
    """只處理宜蘭和連江。使用帶有門牌的節點，封閉建物取外框頂點平均。"""
    import osmium
    cities = {SOURCES[k]["name"]: k for k in ("G", "Z")}
    filt = osmium.filter.TagFilter(*[("addr:city", city) for city in cities])
    rows = defaultdict(list)
    for obj in osmium.FileProcessor(str(path)).with_locations("sparse_mem_array").with_filter(filt):
        t = obj.tags
        street = t.get("addr:street") or t.get("addr:place")
        number = t.get("addr:housenumber")
        if not number or not street:
            continue
        if obj.is_node():
            lat, lng = obj.location.lat, obj.location.lon
        elif obj.is_way() and obj.is_closed() and len(obj.nodes) > 3:
            nodes = list(obj.nodes)[:-1]
            lat = sum(n.lat for n in nodes) / len(nodes)
            lng = sum(n.lon for n in nodes) / len(nodes)
        else:
            continue
        number = norm(number).replace("-", "之")
        if "號" not in number:
            number += "號"
        rows[cities[t["addr:city"]]].append((t.get("addr:district", ""), street, number, lat, lng))
    return rows


def build(rows, towns):
    ground, floors = (defaultdict(lambda: defaultdict(dict)) for _ in range(2))
    for town, street, number, lat, lng in rows:
        town = OLD_NAMES.get(town, norm(town))
        if town not in towns:
            continue
        m = NUMBER.fullmatch(norm(number))
        if not m:
            continue
        street = norm(street)
        street = SECTION.sub(lambda s: s[1] + "一二三四五六七八九十"[int(s[2])-1] + "段", street)
        # 原始資料偶有附號或樓層誤植於地區欄，避免與後面的門牌號碼拼成另一戶。
        if not street or "?" in street or "�" in street or street.endswith(("之", "-")) or street[-1].isdigit():
            continue
        try:
            lat, lng = float(lat), float(lng)
        except ValueError:
            continue
        # 過濾缺值和投影錯誤，包含金門、馬祖及蘭嶼。
        if not (21.8 < lat < 26.5 and 118 < lng < 122.1):
            continue
        point = (round(lat, 6), round(lng, 6))
        houses = (floors if m[2] else ground)[town][street]
        # 互相衝突的點位不猜。分開保留「12之3號」與「12號之3」。
        if houses.setdefault(m[1], point) != point:
            houses[m[1]] = None
    # 無地面層紀錄時，僅採用各樓層座標一致的門牌。
    for town, streets in floors.items():
        for street, houses in streets.items():
            base = ground[town][street]
            for number, point in houses.items():
                base.setdefault(number, point)
    return {d: {s: {n: p for n, p in houses.items() if p} for s, houses in streets.items() if any(houses.values())}
            for d, streets in ground.items()}


def write_points(code, points, towns, source, out_dir):
    missing = towns - {t for t in points if points[t]}
    if missing:
        raise ValueError(f"{code} 缺少 {missing}，未寫入此縣市")
    (out_dir / code).mkdir(parents=True, exist_ok=True)
    count = 0
    for town, streets in sorted(points.items()):
        count += sum(map(len, streets.values()))
        data = {"county": code, "district": town, "month": source["month"], "streets": streets}
        dest = out_dir / code / (town + ".json.gz")
        with dest.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=5, mtime=0) as out:
            out.write(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode())
    print(f"{code} {source['name']} {len(points)} 區 {count:,} 個門牌點位", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="存放 sources.json 列出的原始檔")
    parser.add_argument("codes", nargs="*", help="只更新指定縣市，預設全部")
    args = parser.parse_args()
    towns = json.loads((ROOT / "data/tw/towns.json").read_text(encoding="utf-8"))["towns"]
    osm = None
    for code in args.codes or SOURCES:
        source = SOURCES[code]
        path = args.folder / source["file"]
        if code in ("G", "Z") and osm is not None:
            rows = osm[code]
        else:
            if hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
                raise ValueError(f"{path.name} 檔案版本不符")
            if code in ("G", "Z"):
                osm = osm_rows(path)
                rows = osm[code]
            else:
                rows = csv_rows(path, code)
        names = {norm(t["name"]) for t in towns[code]}
        write_points(code, build(rows, names), names, source, OUT)


if __name__ == "__main__":
    main()
