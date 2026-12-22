"""暫時的：測試建照開放資料 API（連線、筆數、欄位）。個人起造人不印。"""
import json, os, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import plvr
H = {"H": "building.tycg.gov.tw", "B": "mcgbm.taichung.gov.tw", "O": "build.hccg.gov.tw", "E": "buildmis.kcg.gov.tw", "G": "building.e-land.gov.tw"}
def objs(t):
    d, i, out = json.JSONDecoder(), 0, []
    while i < len(t):
        while i < len(t) and t[i] not in "{[": i += 1
        if i >= len(t): break
        o, i = d.raw_decode(t, i); out.append(o)
    return out
for c, h in H.items():
    for ym in ("115年11月", "115年10月", "114年12月"):
        q = {"d": "OPENDATA", "c": "BUILDLIC", "Start": 1, "執照類別": "建造執照", "發照日期": ym}
        t0 = time.time()
        try:
            b = plvr.fetch("https://%s/opendata/OpenDataSearchUrl.do?%s" % (h, urllib.parse.urlencode(q)), timeout=60)
        except Exception as e:
            print(c, ym, "ERR", type(e).__name__, str(e)[:250], "%.0fs" % (time.time() - t0)); continue
        t = b.decode("utf-8", "replace")
        try:
            os_ = objs(t)
            rows = [r for o in os_ for r in ((o.get("data") or []) if isinstance(o, dict) else o)]
        except Exception as e:
            print(c, ym, "PARSE", e, repr(t[:300])); continue
        print("==", c, ym, len(b), "bytes", len(os_), "objs", len(rows), "rows", "%.0fs" % (time.time() - t0))
        if rows:
            print("  keys:", list(rows[0]))
            for r in [r for r in rows if "公司" in json.dumps(r, ensure_ascii=False)][:4]:
                print("  ", json.dumps(r, ensure_ascii=False)[:1500])
        else: print("  ", repr(t[:200]))
        time.sleep(1)
