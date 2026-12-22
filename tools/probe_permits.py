"""暫時的：測試建照開放資料 API（連線、筆數、欄位）。個人起造人不印。"""
import json, os, socket, sys, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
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
def probe(c):
    h, out = H[c], []
    try:
        ip = socket.gethostbyname(h); t0 = time.time()
        socket.create_connection((ip, 443), 10).close(); out.append("%s TCP ok %.1fs" % (c, time.time() - t0))
    except Exception as e:
        out.append("%s TCP ERR %s" % (c, e))
    for ym in ("115年11月", "114年12月"):
        q = {"d": "OPENDATA", "c": "BUILDLIC", "Start": 1, "執照類別": "建造執照", "發照日期": ym}
        t0 = time.time()
        try:
            t = plvr.fetch("https://%s/opendata/OpenDataSearchUrl.do?%s" % (h, urllib.parse.urlencode(q)), timeout=40).decode("utf-8", "replace")
            os_ = objs(t)
            rows = [r for o in os_ for r in ((o.get("data") or []) if isinstance(o, dict) else o)]
        except Exception as e:
            out.append("%s %s ERR %s %s %.0fs" % (c, ym, type(e).__name__, str(e)[:300], time.time() - t0)); continue
        out.append("== %s %s %d chars %d objs %d rows %.0fs" % (c, ym, len(t), len(os_), len(rows), time.time() - t0))
        if rows:
            out.append("  keys: %s" % list(rows[0]))
            out += ["  " + json.dumps(r, ensure_ascii=False)[:1500] for r in rows if "公司" in json.dumps(r, ensure_ascii=False)][:3]
        else: out.append("  " + repr(t[:200]))
    return "\n".join(out)
with ThreadPoolExecutor(5) as ex:
    for r in ex.map(probe, H): print(r, flush=True)
