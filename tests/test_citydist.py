"""新竹市、嘉義市：實價登錄的行政區欄只寫市名，用門牌與道路檔補上區名，分不出來的維持市名（只算全市）。"""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import citydist  # noqa: E402


def road(*pts):
    return [[c for p in pts for c in p]]


class CityDistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        files = {"東區": {"至善街": road((0, 0), (0, 1)), "中山路": road((0, 0), (0, 1)), "光復路一段": road((0, 0), (0, 9.5))},
                 "北區": {"西大路": road((1, 0), (1, 1)), "中山路": road((1, 0), (1, 1)), "光復路一段": road((1, 0), (1, 0.5))}}
        for d, roads in files.items():
            with open(os.path.join(self.tmp, d + ".json"), "w", encoding="utf-8") as f:
                json.dump({"roads": roads}, f, ensure_ascii=False)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_fill(self):
        owner = citydist.road_owner(self.tmp, ["東區", "北區", "香山區"])
        self.assertEqual(owner["至善街"], "東區")
        self.assertEqual(owner["光復路一段"], "東區")          # 95% 在東區
        self.assertNotIn("中山路", owner)                      # 兩區各一半：分不出來
        items = [{"dist": "新竹市", "addr": "新竹市至善街33巷25號四樓"},
                 {"dist": "新竹市", "addr": "西大路１２號"},
                 {"dist": "新竹市", "addr": "北區中山路70號9樓"},       # 地址寫了區名
                 {"dist": "新竹市", "addr": "中山路70號9樓"},
                 {"dist": "新竹市", "addr": "大同段123地號"},
                 {"dist": "香山區", "addr": "至善街1號"}]               # 已經有區名的不動
        done, left = citydist.fill(items, {"新竹市"}, ["東區", "北區", "香山區"], owner)
        self.assertEqual([x["dist"] for x in items], ["東區", "北區", "北區", "新竹市", "新竹市", "香山區"])
        self.assertEqual((done, left), (3, 2))


if __name__ == "__main__":
    unittest.main()
