"""新竹市、嘉義市的實價登錄「鄉鎮市區」欄只寫市名（全部成交都是「新竹市」），各區統計就空了。
這裡用門牌補行政區：
1. 地址本身寫了區名（「東區忠孝路…」）就用它；
2. 否則看路名：這條路只在一個區（OSM 道路檔，web/data/tw/<代碼>/roads/<區>.json），或 90% 以上的長度在同一區，就歸那一區；
3. 還是分不出來的（跨區的大馬路、OSM 沒有的路）維持市名：只算進全市統計，不硬塞到某一區。
"""
import json
import math
import os

from . import address, prices

SHARE = 0.9       # 一條路 90% 以上的長度在同一區才算（邊界上的路常常被畫進隔壁區一小段）


def _length(chains):
    n = 0.0
    for ch in chains:
        for i in range(0, len(ch) - 2, 2):
            n += math.hypot(ch[i + 2] - ch[i], ch[i + 3] - ch[i + 1])
    return n


def road_owner(roads_dir, dists):
    """{路名: 區名}：只放分得出來的路"""
    share = {}
    for d in dists:
        path = os.path.join(roads_dir, "%s.json" % d)
        try:
            with open(path, encoding="utf-8") as f:
                roads = json.load(f).get("roads", {})
        except (OSError, ValueError):
            continue
        for name, chains in roads.items():
            share.setdefault(name, {})[d] = share.get(name, {}).get(d, 0.0) + _length(chains)
    owner = {}
    for name, s in share.items():
        tot = sum(s.values())
        best = max(s, key=s.get)
        if len(s) == 1 or (tot > 0 and s[best] / tot >= SHARE):
            owner[name] = best
    return owner


def fill(items, city_names, dists, owner):
    """items 裡行政區寫成市名的，照上面的規則補上區名（直接改 x["dist"]）。回傳 (補上的筆數, 分不出來的筆數)。"""
    city_names = set(city_names)
    done = left = 0
    for x in items:
        if x.get("dist") not in city_names:
            continue
        rest = address.normalize(x.get("addr") or "")
        for c in city_names:
            if rest.startswith(c):
                rest = rest[len(c):]
        d = next((d for d in dists if rest.startswith(d)), None)
        if d is None:
            road = prices.road_of(rest, "", strip=False) if rest else ""
            d = owner.get(road)
        if d:
            x["dist"] = d
            done += 1
        else:
            left += 1
    return done, left
