"""每月門牌更新的離線測試，外部目錄及下載結果由測試提供。"""
import gzip
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import update_house_numbers as update
from tools import build_house_numbers as index
from tools import ci_report
from tools import lodging_points as lodging


class HouseUpdateTest(unittest.TestCase):
    def test_retained_county_warns_on_later_deployments(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "web" / "data"
            (Path(tmp) / "logs").mkdir()
            (data / "tw").mkdir(parents=True)
            (data / "addresses").mkdir()
            (data / "tw/index.json").write_text(json.dumps({"counties": [
                {"code": "B", "short": "台中市", "has_data": True}]}), encoding="utf-8")
            (data / "addresses/status.json").write_text(json.dumps({"checked_at": "2026-12-15",
                 "counties": {"B": {"state": "retained"}}}), encoding="utf-8")
            with patch.object(ci_report, "ROOT", tmp), patch.object(ci_report, "LOG", str(Path(tmp) / "logs")), \
                    patch.object(ci_report, "report_issue") as alert, patch.object(ci_report, "close_issues") as close, \
                    patch("builtins.print"):
                ci_report.main()
                self.assertIn("台中市保留原資料", alert.call_args.args[1])
                close.assert_not_called()

    def test_openaddresses_period_and_source(self):
        old = dict(index.SOURCES["K"], data="https://data.openaddresses.io/old.zip")
        layer = {"license": {"text": "CC BY 4.0"}, "conform": {"format": "csv"},
                 "data": "https://data.openaddresses.io/cache/2027-02-10-test/Miaoli_2027_01.zip"}
        doc = {"coverage": {"ISO 3166": {"alpha2": "TW-MIA"}}, "layers": {"addresses": [layer]}}
        with patch.object(update, "fetch", side_effect=lambda url: json.dumps(doc)) as get:
            self.assertEqual(update.oa_source(old)["month"], "2027-01")
            self.assertIn("/mia/regionwide-zh.json", get.call_args.args[0])
            layer["data"] = old["data"]
            self.assertIs(update.oa_source(old), old)
            layer["data"] = "https://example.org/file_2027_01.zip"
            with self.assertRaises(ValueError):
                update.oa_source(old)

    def test_taichung_new_year_and_latest_month(self):
        rid = "22222222-2222-2222-2222-222222222222"
        catalog = "".join(f"  '/api/v1/no-auth/resource.download?rid={key}':\n"
                          f"    summary: '臺中市{year}年1月至各月份GIS門牌資料(CSV檔)'\n"
                          for year, key in [(116, rid), (115, rid.replace("2", "1"))])
        listing = ("檔案名稱,地圖網址\r\n"
                   "臺中市116年2月GIS門牌號碼,https://drive.google.com/file/d/new/view\r\r\n"
                   "臺中市116年1月GIS門牌號碼,https://drive.google.com/file/d/older/view\r\r\n")
        with patch.object(update, "fetch", side_effect=[catalog, TimeoutError(), listing]) as get:
            result = update.taichung_source(index.SOURCES["B"])
            self.assertTrue(get.call_args.args[0].endswith(rid))
            self.assertEqual(result["month"], "2027-02")
            self.assertEqual(result["file"], "hpa-tc-202702.csv")
            self.assertIn("/new/", result["data"])

    def test_osm_metadata_only_and_checksum_mismatch(self):
        sources = {k: {"md5": "1" * 32} for k in update.OSM}
        with patch.object(update, "fetch", return_value="1" * 32 + "  taiwan.osm.pbf") as get:
            self.assertIsNone(update.osm_source(sources, Path(".")))
            self.assertEqual(get.call_count, 1)
        with patch.object(update, "fetch", side_effect=["a" * 32, ("unused", "b" * 32)]) as get:
            with self.assertRaisesRegex(ValueError, "校驗檔不一致"):
                update.osm_source(sources, Path("."))
            self.assertEqual(get.call_count, 2)

    def test_taichung_official_list_without_catalog(self):
        old = dict(index.SOURCES["B"], catalog_year=115, catalog_id="test-id")
        manifest = "檔案名稱,地圖網址\n臺中市115年11月GIS門牌號碼,https://drive.google.com/file/d/nov/view\n"
        with patch.object(update, "fetch", side_effect=[TimeoutError(), "{}", manifest]) as fetch:
            self.assertEqual(update.taichung_source(old)["month"], "2026-11")
            self.assertEqual(fetch.call_args.args[0], update.TC_DOWNLOAD + "test-id")

    def test_taichung_preview_uses_field_names_and_skips_download_host(self):
        preview = {"success": True, "payload": {"fields": [
            {"field": "f2", "title": "地圖網址"}, {"field": "f4", "title": "\ufeff檔案名稱"}],
            "total": 2, "records": [{"f4": f"臺中市116年{n}月GIS門牌號碼",
                                   "f2": f"https://drive.google.com/file/d/key-{n}/view"} for n in (11, 2)]}}
        old = dict(index.SOURCES["B"], month="2027-01")
        with patch.object(update, "taichung_catalog", return_value=(116, "example")), \
                patch.object(update, "fetch", return_value=json.dumps(preview)) as fetch:
            result = update.taichung_source(old)
            fetch.assert_called_once_with(update.TC_PREVIEW + "example&limit=20")
            self.assertEqual(result["month"], "2027-11")
            self.assertIn("key-11", result["data"])
        preview["payload"]["total"] = 3
        with patch.object(update, "fetch", return_value=json.dumps(preview)):
            with self.assertRaisesRegex(ValueError, "不完整"):
                update.taichung_preview(116, "example")

    def test_lodging_address_and_geo_checks(self):
        self.assertEqual(lodging.parse("協和村２鄰五結中路2段559巷5-1號", "宜蘭縣", "五結鄉"),
                         ("五結中路二段559巷", "5之1號"))
        self.assertEqual(lodging.parse("介壽村3鄰47-3號", "連江縣", "南竿鄉"), ("介壽村", "47之3號"))
        self.assertIsNone(lodging.parse("公園路98巷17、19號", "宜蘭縣", "五結鄉"))
        geo = {"roads": {"測試路": [[24.5, 121.72, 24.51, 121.72]]}, "places": {"介壽村": [26.16, 119.95]}}
        self.assertTrue(lodging.plausible("G", "測試路", (24.505, 121.7202), geo))
        self.assertFalse(lodging.plausible("G", "測試路", (24.5, 121.82), geo))
        self.assertFalse(lodging.plausible("Z", "介壽村", (24.5, 121.72), geo))

    def test_lodging_download_failure_preserves_index(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(update, "fetch", side_effect=TimeoutError()):
            root = Path(tmp)
            (root / lodging.FILE).write_bytes(b"previous")
            info = update.refresh_lodging(root, root, {}, "2027-01-15", {"date": "2026-12-28"})
            self.assertEqual(info, {"date": "2026-12-28", "retained": True})
            self.assertEqual((root / lodging.FILE).read_bytes(), b"previous")

    def test_lodging_data(self):
        with gzip.open(index.OUT / lodging.FILE) as f:
            data = json.load(f)
        self.assertEqual(set(data["points"]), {"G", "Z"})
        for code, n in (("G", 12), ("Z", 4)):
            towns = data["points"][code]
            self.assertEqual(len(towns), n)
            self.assertEqual(data["counts"][code], sum(len(h) for t in towns.values() for h in t.values()))
            for town, streets in towns.items():
                geo = json.loads((index.ROOT / "web/data/tw" / code / "roads" / (town + ".json")).read_bytes())
                self.assertTrue(all(lodging.plausible(code, street, pt, geo)
                                    for street, houses in streets.items() for pt in houses.values()))

    def test_taichung_backup_never_downgrades(self):
        old = dict(index.SOURCES["B"], file="nov.csv", month="2026-11")
        backup = dict(old, file="txg.zip", data="https://data.openaddresses.io/test.zip", month="2026-10")
        with patch.object(update, "oa_source", return_value=backup), patch.object(update, "fetch") as download:
            result = update.update_one("B", old, set(), Path("."), Path("."), "2026-12-28", None, alternate=True)
            self.assertIs(result, old)
            download.assert_not_called()

    def test_validate_district(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp)
            houses = {str(i) + "號": [25.01, 121.51] for i in range(25)}
            with gzip.open(old / "信義區.json.gz", "wt", encoding="utf-8") as f:
                json.dump({"streets": {"市府路": houses}}, f)
            for bad in ({}, {"信義區": {"市府路": {"1號": [25, 121.5]}}},
                        {"信義區": {"市府路": {n: [24.01, 121.51] for n in houses}}}):
                with self.assertRaises(ValueError):
                    update.validate(bad, old, {"信義區"})

    def test_refresh_independent_counties_and_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "snapshot"
            dest.mkdir()
            sources = {k: dict(v, month="2026-01") for k, v in index.SOURCES.items()}
            sources["B"]["catalog_year"] = 116
            (dest / "sources.json").write_text(json.dumps(sources), encoding="utf-8")
            towns = {k: {"信義區"} for k in sources}
            for code in ("A", "F", "C"):
                (dest / code).mkdir()
                with gzip.open(dest / code / "信義區.json.gz", "wt", encoding="utf-8") as f:
                    json.dump({"streets": {"市府路": {"1號": [25.01, 121.51]}}}, f)
            previous = (dest / "F/信義區.json.gz").read_bytes()

            def lookup(old):
                if old["name"] == "基隆市":
                    raise TimeoutError("來源逾時")
                if old["name"] in ("臺北市", "新北市"):
                    return dict(old, data="https://data.openaddresses.io/" + old["file"], month="2027-01")
                return old

            def download(url, path, limit):
                if path.stem == "nwt":
                    path.write_bytes(b"broken")
                else:
                    with zipfile.ZipFile(path, "w") as z:
                        z.writestr("points.csv", ("county,town,street,area,lane,alley,number,y_4326,x_4326\n"
                                                "臺北市,信義區,市府路,,,,１號,25.01001,121.51\n").encode())
                return "a" * 64, "b" * 32

            with patch("builtins.print"), patch.object(update, "osm_source", return_value=None), \
                    patch.object(update, "refresh_lodging", return_value={}), \
                    patch.object(update, "oa_source", side_effect=lookup), \
                    patch.object(update, "taichung_source", side_effect=lambda old: old), \
                    patch.object(update, "fetch", side_effect=download) as get:
                work = Path(tmp) / "run"
                work.mkdir()
                result = update.refresh(dest, towns, work, "2027-01-15")["counties"]
                self.assertEqual(get.call_count, 2)
                self.assertEqual(result["A"]["state"], "updated")
                self.assertEqual(result["F"]["state"], "retained")
                self.assertEqual(result["C"]["state"], "retained")
                self.assertEqual(result["D"]["state"], "current")
                self.assertEqual((dest / "F/信義區.json.gz").read_bytes(), previous)
                with gzip.open(dest / "A/信義區.json.gz") as f:
                    self.assertEqual(json.load(f)["month"], "2027-01")
                new = json.loads((dest / "sources.json").read_text(encoding="utf-8"))
                self.assertEqual(new["A"]["sha256"], "a" * 64)
                self.assertEqual(new["F"], sources["F"])
                result = update.refresh(dest, towns, work, "2027-02-15")["counties"]
                self.assertEqual(get.call_count, 3)  # 重試失敗的縣市，不重抓成功的檔案
                self.assertEqual(result["A"]["state"], "current")
                self.assertEqual(result["A"]["updated_at"], "2027-01-15")
