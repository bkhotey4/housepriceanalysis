"""建照開放資料：解析建管系統 API 與新北市 CSV、個人起造人不收、建商購地紀錄對到建照與預售屋備查、抓不到時沿用上次的。"""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import permits, plvr  # noqa: E402
from core.datacheck import LAND_STATUS  # noqa: E402
from tools import build_permits  # noqa: E402

ROW = {"執照類別": "建造執照", "核發執照字號": "(115)府都建字第00001號", "變更設計次數": "00", "總樓地板面積": "7970.86㎡",
       "地上層數": "14層", "地下層數": "3層", "戶數": "52戶", "起造人代表人": "測試建設股份有限公司,負責人:王大明", "發照日期": "115年11月09日",
       "建築物用途": "H2集合住宅", "地號": [{"行政區": "新竹市", "地段": "光武段", "地號母號": "1100", "地號子號": "0002"}],
       "門牌": [{"行政區": "東區"}]}


def deal(**kw):
    return {"developer": "測試建設（某集團）", "county": "O", "district": "東區", "location": "光武段 1100-2 地號", "date": "2026-05",
            "status": "取得土地", **kw}


class PermitsTest(unittest.TestCase):
    def test_owner_names(self):
        f = permits.orgs_of
        self.assertEqual(f("測試建設股份有限公司 負責人：王大明"), ["測試建設股份有限公司"])
        self.assertEqual(f("測試開發建設有限公司 王大明"), ["測試開發建設有限公司"])
        self.assertEqual(f("測試建設股份有限公司(負責人:王大明)"), ["測試建設股份有限公司"])
        self.assertEqual(f("甲乙建設有限公司 負責人:王大明,丙丁建設有限公司 負責人:李小華"), ["甲乙建設有限公司", "丙丁建設有限公司"])
        self.assertEqual(f("王大明"), [])                                # 個人不收
        self.assertEqual(f("王Ｏ明 等 3 人"), [])

    def test_dates(self):
        for s in ("115年11月09日", "1151109", "115/11/09"):
            self.assertEqual(permits.roc_date(s), "2026-11-09")
        for s in ("年月日", "//", "", "1151399"):
            self.assertEqual(permits.roc_date(s), "")

    def test_sites(self):
        f = permits.sites_of
        self.assertEqual(f("新北市板橋區新都段59地號"), [("新都段", "59", "")])
        self.assertEqual(f("新店區安坑段外挖子小段46-1地號"), [("安坑段外挖子小段", "46", "1")])
        self.assertEqual(f("水湳經貿園區文商段 39、40 地號"), [("文商段", "39", ""), ("文商段", "40", "")])
        self.assertEqual(f("大營段 15 筆土地（地號 1335～1528-2）"), [("大營段", "", "")])      # 筆數不是地號
        self.assertEqual(f("和緯路三段與文賢一路口，新店十四張區段徵收範圍（公告未載段、地號）"), [])  # 路名、區段徵收不是地段

    def test_api_row(self):
        text = json.dumps({"data": [ROW]}) + json.dumps({"data": None}) + json.dumps({"data": [dict(ROW, 起造人代表人="王大明")]})
        rows = permits.parse_api(text)                                   # 好幾段 JSON 接在一起
        self.assertEqual(len(rows), 2)
        got = [p for p in (permits.from_api(r, ["東區", "北區"]) for r in rows) if p]
        self.assertEqual(len(got), 1)
        p = got[0]
        self.assertEqual((p["date"], p["owner"], p["dist"], p["units"], p["up"], p["down"]),
                         ("2026-11-09", "測試建設股份有限公司", "東區", 52, 14, 3))
        self.assertEqual(p["sites"], [["光武段", "1100", "2"]])
        self.assertEqual(permits.parse_api('{"data":null}'), [])

    def test_ntpc_merges_lots(self):
        base = {"license_number": "115板使字第00098號", "proprietor": "測試建設股份有限公司 負責人:王大明", "date_licensing": "1150402",
                "number_of_stories": "14", "ground_floor": "5", "total_floor_area": "12200", "use_of_buildings": "集合住宅H2"}
        rows = [dict(base, building_site="新北市板橋區新都段59地號", households="93"),
                dict(base, building_site="新北市板橋區新都段60地號", households="0"),
                dict(base, license_number="115板建字第00001號", building_site="新北市板橋區新都段1地號", households="9")]
        out = permits.from_ntpc(rows, ["板橋區"])
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["units"], out[0]["dist"], len(out[0]["sites"])), (93, "板橋區", 2))

    def test_merge_keeps_latest(self):
        a = {"no": "1", "date": "2026-01-01"}
        b = {"no": "1", "date": "2026-03-01"}
        self.assertEqual(permits.merge([a], [b, {"no": "2", "date": "2020-01-01"}], "2025-01-01"), [b])

    def link(self, it, **case):
        c = {"kind": "預售備查", "date": "2026-10-01", "owner": "測試建設股份有限公司", "dist": "東區", "sites": [["光武段", "1100", "2"]],
             "units": 60, "title": "x", "url": "u", **case}
        out = permits.link([it], {"O": [c]}, LAND_STATUS)
        return (out[0]["level"], out[0]["status"]) if out else None

    def test_link(self):
        self.assertEqual(self.link(deal()), ("高", "預售中"))
        self.assertEqual(self.link(deal(), owner="別家建設有限公司"), ("高", "預售中"))            # 同一塊地：起造人可能是建經公司或信託
        self.assertIsNone(self.link(deal(), sites=[["光武段", "999", ""]]))                       # 同段不同地號
        self.assertEqual(self.link(deal(location="光武段土地")), ("中", "預售中"))                 # 沒寫地號：要同一家建商
        self.assertIsNone(self.link(deal(location="光武段土地"), owner="別家建設有限公司"))
        self.assertIsNone(self.link(deal(), date="2026-04-30"))                                   # 取得土地之前的案子
        self.assertIsNone(self.link(deal(), dist="北區"))
        self.assertIsNone(self.link(deal(status="預售中")))                                       # 沒有新進展
        self.assertEqual(self.link(deal(status="已取得建照")), ("高", "預售中"))
        self.assertEqual(self.link(deal(), kind="使用執照"), ("高", "完工"))
        self.assertIsNone(self.link(deal(status="取消")))

    def test_buildcase_cases(self):
        """備查沒有地號清單時改看坐落街道；新竹市只寫市名時，行政區當成不知道"""
        import zipfile
        from core import plvr_tw
        head = ",".join(["鄉鎮市區"] + ["x"] * 14) + "\n"
        row = "新竹市,甲案,光武段1100-2地號,測試建設股份有限公司,60,住宅區,住家用,鋼筋混凝土造,1151001,,,1150801,(115)字第1號,,\n"
        tmp, old = tempfile.mkdtemp(), plvr_tw.CACHE
        plvr_tw.CACHE = tmp
        try:
            with zipfile.ZipFile(os.path.join(tmp, "buildcase.zip"), "w") as z:
                z.writestr("o_lvr_buildcase.csv", head + row)
                z.writestr("o_lvr_buildingland.csv", "編號,土地位置\n")
            cases = build_permits.buildcase_cases()
            self.assertEqual((cases["O"][0]["dist"], cases["O"][0]["sites"]), ("", [("光武段", "1100", "2")]))
            self.assertEqual(permits.link([deal()], cases, LAND_STATUS)[0]["status"], "預售中")
        finally:
            plvr_tw.CACHE = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_update_falls_back(self):
        tmp, old = tempfile.mkdtemp(), (build_permits.STATE, plvr.fetch)
        build_permits.STATE = tmp
        today, calls = datetime.date(2026, 12, 22), []
        try:
            def ok(url, **kw):
                calls.append(url)
                return json.dumps({"data": [ROW] if len(calls) == 2 else []}).encode("utf-8")
            plvr.fetch = ok
            st = build_permits.update("O", today, ["東區"], sleep=lambda s: None)
            self.assertEqual(len(calls), build_permits.KEEP_MONTHS)
            self.assertEqual([p["no"] for p in st["items"]], [ROW["核發執照字號"]])
            self.assertEqual(build_permits.load("O"), st)                 # 存檔讀得回來
            calls.clear()
            build_permits.update("O", today, ["東區"], sleep=lambda s: None)
            self.assertEqual(len(calls), build_permits.RECHECK)           # 舊的月份不重抓

            def down(url, **kw):
                calls.append(url)
                raise plvr.DownloadError("逾時")
            plvr.fetch = down
            calls.clear()
            again = build_permits.update("O", today, ["東區"], sleep=lambda s: None)
            self.assertEqual(len(calls), 2)                               # 連不上就停，不會每個月都等逾時
            self.assertEqual(len(again["items"]), 1)                      # 沿用上次的
        finally:
            build_permits.STATE, plvr.fetch = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
