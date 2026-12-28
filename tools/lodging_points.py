"""宜蘭、連江旅宿參考點。只採用交通部觀光署的地址與座標，與 OSM 門牌分開。"""
import collections
import datetime as dt
import gzip
import json
import re
import zipfile

from tools import build_house_numbers as index


URL = "https://media.taiwan.net.tw/XMLReleaseAll_public/v2.0/Zh_tw/Hotel-json.zip"
FILE = "lodging.json.gz"
COUNTIES = {"宜蘭縣": "G", "連江縣": "Z"}
VILLAGE = re.compile(r"^[一-鿿]{1,4}?[里村](?:\d+鄰)?(?![路街區巷弄]|[一二三四五六七八九十]+[路街])(?=[一-鿿])")
ADDRESS = re.compile(r"([一-鿿\d]+?)(\d+(?:之\d+)*號(?:之\d+)?)(?:\d+樓)?")


def parse(street, county, town):
    value = index.norm(street).removeprefix(county).removeprefix(town)
    value = re.sub(r"(?<=\d)-(?=\d+號)", "之", value)
    value = re.sub(r"([村里])\d+鄰", r"\1", value)
    match = ADDRESS.fullmatch(value)
    if not match:
        return None
    street, number = match.groups()
    if county == "宜蘭縣":
        street = VILLAGE.sub("", street)
        street = index.SECTION.sub(lambda m: m[1] + "一二三四五六七八九十"[int(m[2])-1] + "段", street)
    if not street or street.endswith("之") or street[-1].isdigit():
        return None
    return street, number


def distance2(a, b):
    return ((a[0] - b[0]) * 111000) ** 2 + ((a[1] - b[1]) * 101000) ** 2


def close_to_line(point, line, radius):
    for i in range(2, len(line), 2):
        x, y = line[i - 2:i]
        dx, dy = line[i] - x, line[i + 1] - y
        t = ((point[0] - x) * dx + (point[1] - y) * dy) / (dx * dx + dy * dy or 1)
        t = min(1, max(0, t))
        if distance2(point, (x + dx * t, y + dy * t)) <= radius ** 2:
            return True
    return False


def plausible(code, street, point, geo):
    """擋掉錯縣市、落在別的鄉鎮或遠離登記道路的參考點。"""
    if code == "Z":
        name = {"福沃村": "福澳村", "后沃村": "后澳村", "馬祖村": "馬港", "仁愛村": "鐵板村"}.get(street, street)
        center = geo["places"].get(name)
        return bool(center and distance2(point, center) <= 850 ** 2)
    road = re.sub(r"\d+巷(?:\d+弄)?$", "", street)
    lines = geo["roads"].get(street) or geo["roads"].get(road)
    if lines:
        return any(close_to_line(point, line, 120 if road == street else 300) for line in lines)
    center = geo["places"].get(street)
    return bool(center and distance2(point, center) <= 600 ** 2)


def build(payload, towns, today):
    date = dt.datetime.fromisoformat(payload["UpdateTime"]).date().isoformat()
    if date > today or payload["ProviderID"] != "A15010000H":
        raise ValueError("旅宿資料日期或提供機關異常")
    points = {}
    counts = {}
    for county, code in COUNTIES.items():
        geo = {town: json.loads((index.ROOT / "web/data/tw" / code / "roads" /
                                 (town + ".json")).read_bytes()) for town in towns[code]}
        rows = []
        for h in payload["Hotels"]:
            addr = h.get("PostalAddress") or {}
            town = addr.get("Town")
            if addr.get("City") != county or town not in geo or h.get("ServiceStatus") != 1:
                continue
            key = parse(addr.get("StreetAddress") or "", county, town)
            lat, lng = h.get("PositionLat"), h.get("PositionLon")
            if not key or not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
                continue
            if plausible(code, key[0], (lat, lng), geo[town]):
                rows.append((town, *key, lat, lng))
        # 剔除多個不同地址共用的預設座標。
        locations = collections.defaultdict(set)
        for *key, lat, lng in rows:
            locations[round(lat, 6), round(lng, 6)].add(tuple(key))
        points[code] = index.build((r for r in rows if len(locations[round(r[3], 6), round(r[4], 6)]) == 1),
                                   towns[code])
        counts[code] = sum(len(h) for streets in points[code].values() for h in streets.values())
    return {"date": date, "counts": counts, "points": points}


def install(archive, dest, towns, today):
    with zipfile.ZipFile(archive) as z:
        info = z.getinfo("HotelList.json")
        if info.file_size > 100 * 1024 ** 2:
            raise ValueError("旅宿資料容量異常")
        data = build(json.loads(z.read(info)), towns, today)
    path = dest / FILE
    old = json.loads(gzip.decompress(path.read_bytes())) if path.exists() else None
    if old and data["date"] < old["date"]:
        raise ValueError("旅宿版本倒退")
    for code, minimum in (("G", 1000), ("Z", 100)):
        if data["counts"][code] < minimum or (old and data["counts"][code] < old["counts"][code] * .9):
            raise ValueError(f"{code} 旅宿參考點筆數異常")
        if set(data["points"][code]) != towns[code]:
            raise ValueError(f"{code} 旅宿缺少行政區")
    if not old or old["points"] != data["points"]:
        packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_bytes(gzip.compress(packed, mtime=0))
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    else:
        data = old
    return {"date": data["date"], "counts": data["counts"]}
