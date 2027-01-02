"""公告日期是來源讀取狀態，不是資料完整性的保證。"""
import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import taiwan
from tools import build_plans

DAY = datetime.date(2027, 1, 2)
ITEM = {
    "county": "D", "district": "永康區", "stage": "新建工程",
    "title": "測試公共建設", "unit": "測試機關", "budget_wan": 6000,
    "status": "招標中", "last": "20261230", "url": "https://example.invalid/notice",
}
STATE = {"through": "20270101", "last_ok": "20261230",
         "missing": ["20261231", "20270101"], "items": [ITEM]}


class PlansCoverageTest(unittest.TestCase):
    def export(self, state):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(build_plans, "WEB_TW", tmp):
            build_plans.write_web(json.loads(json.dumps(state)), DAY)
            return {c["code"]: json.loads((Path(tmp) / c["code"] / "plans.json").read_text(encoding="utf-8"))
                    for c in taiwan.COUNTIES}

    def test_coverage_all_counties_including_empty(self):
        files = self.export(STATE)
        self.assertEqual(len(files), 22)
        for code, payload in files.items():
            self.assertEqual(payload["through"], "20270101")
            self.assertEqual(payload["last_ok"], "20261230")
            self.assertEqual(payload["missing"], ["20261231", "20270101"])
            self.assertEqual(payload["built"], "2027-01-02")
            self.assertEqual(payload["items"], [ITEM] if code == "D" else [])

    def test_legacy_state_does_not_promote_attempt(self):
        files = self.export({"through": "20270101", "items": []})
        self.assertIsNone(files["D"]["last_ok"])
        self.assertEqual(files["D"]["missing"], [])

    @unittest.skipUnless(shutil.which("node"), "沒有安裝 Node.js")
    def test_renderer_coverage_and_filters(self):
        # 真實 plans.js 與 logic.js，隔離 main.js 的整站狀態。測試文字與表格，
        # 不做真實網路請求或變更任何使用者設定。
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("plans.js", "logic.js"):
                shutil.copyfile(ROOT / "web/js" / name, folder / name)
            (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
            (folder / "main.js").write_text(
                'export const D = {county:{code:"D"}}; export const S = {current:"台南市"};'
                'export const esc = s => String(s).replace(/[&<>"\']/g, c => ({"&":"&amp;","<":"&lt;",'
                '">":"&gt;",\'"\':"&quot;","\'":"&#39;"})[c]); export function renderPanel() {}',
                encoding="utf-8")
            (folder / "payload.json").write_text(json.dumps(self.export(STATE)["D"], ensure_ascii=False), encoding="utf-8")
            (folder / "test.mjs").write_text(r"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
globalThis.document = {addEventListener() {}};
const {D,S} = await import('./main.js');
const {plansSection} = await import('./plans.js');
const pd = JSON.parse(fs.readFileSync(new URL('./payload.json', import.meta.url), 'utf8'));
const render = (payload, current='台南市', stage='') => {
  D.plans=payload; S.current=current; S.planStage=stage; return plansSection();
};
const h = render(pd);
const coverage = /公告清單最近一次成功讀取日：2026-12-30/;
const gaps = /2 個公告日待補抓；不代表當天沒有公告/;
assert.match(h, coverage); assert.match(h, gaps); assert.doesNotMatch(h, /看到 2027-01-01/);
assert.match(h, /測試公共建設/); assert.match(h, /預算 6,000 萬/); assert.match(h, /https:\/\/example\.invalid\/notice/);
for (const empty of [render({...pd,items:[]}), render(pd,'無資料區'), render(pd,'台南市','環評')]) {
  assert.match(empty, coverage); assert.match(empty, gaps); assert.match(empty, /已整理的公告/);
  assert.doesNotMatch(empty, /<table/);
}
const current = render({...pd, last_ok:'20270101', missing:[]});
assert.match(current, /成功讀取日：2027-01-01/); assert.doesNotMatch(current, /待補抓/);
const table = html => html.match(/<table[\s\S]*?<\/table>/)[0];
assert.equal(table(h), table(current));
const {last_ok, missing, ...legacy} = pd;
const old = render(legacy);
assert.match(old, /資料整理日期：2027-01-02/); assert.match(old, /成功讀取日期未提供/);
assert.doesNotMatch(old, /2027-01-01/); assert.equal(table(h), table(old));
const unknown = render({...pd,last_ok:null,items:[]});
assert.match(unknown, /成功讀取日期未提供/); assert.match(unknown, gaps);
""", encoding="utf-8")
            result = subprocess.run(["node", str(folder / "test.mjs")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
