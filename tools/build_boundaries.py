"""產生「依條件找房」使用的各縣市簡化區界。只在更新圖資時執行。

資料來源：內政部國土測繪中心，鄉鎮市區界線（TWD97經緯度），政府資料開放授權條款第 1 版。
https://data.gov.tw/dataset/7441
使用 https://maps.nlsc.gov.tw/download/鄉鎮市區界線(TWD97經緯度).zip 的 TOWN_MOI_1120317。

    pip install "pyshp>=2.3,<3" "shapely>=2.1,<2.2"
    python tools/build_boundaries.py town.zip
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile

import shapefile
import shapely as geo
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.taiwan import COUNTIES  # noqa: E402


def project(towns):
    # 以縣市中緯線修正經緯度比例。共用邊界一起簡化，縮小後仍能拼合。
    names = sorted(towns)
    polygons = [towns[name] for name in names]
    x0, y0, x1, y1 = geo.total_bounds(polygons)
    ratio = math.cos(math.radians((y0 + y1) / 2))
    scale = 2000 / max((x1 - x0) * ratio, y1 - y0)
    shapes = geo.coverage_simplify(geo.set_precision(polygons, 1e-7), 2 / scale)

    def xy(x, y):
        return round((x - x0) * ratio * scale), round((y1 - y) * scale)

    def ring_path(ring):
        points = [xy(x, y) for x, y in ring.coords[:-1]]
        return "M" + " ".join(f"{x},{y}" for x, y in points) + "Z"

    zones = {}
    for name, g in zip(names, shapes):
        parts = sorted(geo.get_parts(g), key=lambda p: -p.area)
        # 第一個點在多邊形內部，用來畫標籤引線，避免落在海面或相鄰行政區。
        anchor = geo.maximum_inscribed_circle(parts[0], tolerance=0.5 / scale).coords[0]
        path = "".join(ring_path(r) for i, p in enumerate(parts) if i == 0 or p.area * scale ** 2 > 4
                       for r in (p.exterior, *p.interiors))
        zones[name] = [*xy(*anchor), path]
    return {"size": xy(x1, y0), "zones": zones}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    archive = parser.parse_args().archive
    with ZipFile(archive) as z:
        source, = [n for n in z.namelist() if Path(n).name.startswith("TOWN_MOI_") and n.endswith(".shp")]
    groups = defaultdict(dict)
    with shapefile.Reader(f"{archive}/{source}") as sf:
        for row in sf.iterShapeRecords():
            county, name = row.record.COUNTYNAME, row.record.TOWNNAME
            g = shape(row.shape.__geo_interface__)
            # 略去遠離本島的無人島、東沙及南沙，避免基隆、宜蘭和高雄主圖縮成小點。
            parts = [p for p in geo.get_parts(g) if p.centroid.x < 122.1 and p.centroid.y > 21
                     and (county != "基隆市" or p.centroid.y < 25.3)]
            if not parts:
                raise ValueError(name)
            groups[county][name] = geo.MultiPolygon(parts)
    out = ROOT / "web" / "data" / "boundaries"
    out.mkdir(parents=True, exist_ok=True)
    for county in COUNTIES:
        result = project(groups[county["name"]])
        result["source"] = Path(source).stem
        target = out / (county["code"] + ".json")
        target.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print(county["name"], len(result["zones"]), target.stat().st_size)


if __name__ == "__main__":
    main()
