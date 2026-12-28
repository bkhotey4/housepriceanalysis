import gzip
import json
import unittest

from tools import build_house_numbers as index


class HouseNumberTest(unittest.TestCase):
    def test_build(self):
        def row(number, lng="120.68"):
            return "大里區", "測試路1段１２巷２弄", number, "24.10012378", lng

        rows = [row("３號"), row("３號"), row("３號之１"), row("３之１號", "120.69"), row("３號五樓之２"),
                row("４號"), row("４號", "120.67"), row("４號"), row("５號", "0"), row("６號", "")]
        self.assertEqual(index.build(rows, {"大里區"}), {"大里區": {"測試路一段12巷2弄": {
            "3號": (24.100124, 120.68), "3號之1": (24.100124, 120.68), "3之1號": (24.100124, 120.69)}}})

    def test_published_districts(self):
        towns = json.loads((index.ROOT / "data/tw/towns.json").read_text(encoding="utf-8"))["towns"]
        self.assertEqual(len(towns), 22)
        self.assertEqual(sum(map(len, towns.values())), 368)
        status = index.OUT / "status.json"
        if status.exists():
            report = json.loads(status.read_text(encoding="utf-8"))
            self.assertEqual(set(report["counties"]), set(towns))
            for code, record in report["counties"].items():
                self.assertEqual(record["month"], index.SOURCES[code]["month"])
                self.assertLessEqual(record["updated_at"], report["checked_at"])
                self.assertIn(record["state"], {"current", "retained", "updated"})
        for code, districts in towns.items():
            for district in districts:
                name = index.norm(district["name"])
                with gzip.open(index.OUT / code / (name + ".json.gz")) as f:
                    data = json.load(f)
                self.assertEqual((data["county"], data["district"]), (code, name))
                self.assertEqual(data["month"], index.SOURCES[code]["month"])
                self.assertTrue(data["streets"])
                for houses in data["streets"].values():
                    self.assertTrue(all(21.8 < lat < 26.5 and 118 < lng < 122.1 for lat, lng in houses.values()))
