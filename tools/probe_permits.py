"""暫時的：測試新北、台中官方開放資料下載點。個人起造人不印。"""
import collections, csv, io, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import plvr
U = {"F": "https://data.ntpc.gov.tw/api/datasets/c1487d7b-fff1-43d3-a2ce-4716eab4d286/csv/file",
     "F2": "https://data.ntpc.gov.tw/api/datasets/c1487d7b-fff1-43d3-a2ce-4716eab4d286/json?page=0&size=100",
     "B": "https://newdatacenter.taichung.gov.tw/api/v1/no-auth/resource.download?rid=8bf590db-7813-4a33-8341-39621034e709",
     "B2": "https://mcgbm.taichung.gov.tw/opendata/OpenDataSearchUrl.do?d=OPENDATA&c=BUILDLIC&Start=1"}
def probe(k):
    t0, out = time.time(), []
    try: b = plvr.fetch(U[k], timeout=60)
    except Exception as e: return "%s ERR %s %.0fs" % (k, str(e)[:400], time.time() - t0)
    t = b.decode("utf-8-sig", "replace")
    out.append("== %s %d bytes %.0fs head=%r" % (k, len(b), time.time() - t0, t[:60]))
    try:
        rows = list(csv.DictReader(io.StringIO(t))) if t[:1] not in "[{" else json.loads(t)
        if isinstance(rows, dict): out.append("dict keys %s" % list(rows)[:10]); rows = next((v for v in rows.values() if isinstance(v, list)), [])
        out.append("rows %d keys %s" % (len(rows), list(rows[0]) if rows else ""))
        dk = next((x for x in rows[0] if "發照" in x or "date" in x.lower()), None)
        ds = [str(r.get(dk) or "") for r in rows]
        out.append("date key %s sample %s" % (dk, ds[:3] + ds[-3:]))
        out.append("by year-month (top): %s" % sorted(collections.Counter(re.sub(r"\D", "", d)[:5] for d in ds).items())[-15:])
        out += [json.dumps(r, ensure_ascii=False)[:1300] for r in rows if "公司" in json.dumps(r, ensure_ascii=False)][-3:]
    except Exception as e: out.append("PARSE %s %r" % (e, t[:300]))
    return "\n".join(out)
with ThreadPoolExecutor(4) as ex:
    for r in ex.map(probe, U): print(r, flush=True)
