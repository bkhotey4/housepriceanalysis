"""建照開放資料：新竹市等縣市建管系統的建造執照、新北市的使用執照，整理成同一種格式；並把建商購地紀錄對到建照與預售屋備查。

來源兩種（網址在 tools/build_permits.py）：
  * 建管系統 API（新竹市、桃園、台中、高雄、宜蘭同一套系統）：執照類別＝建造執照，一次查一個發照月份，每頁 100 筆。
  * 新北市「建築執照存查」CSV：發照日期、執照號碼（「115板使字第00098號」＝使用執照，蓋好了才會核發），一個案子每筆地號一列。

整理後每一案：
  {"no", "date", "kind": 建造執照／使用執照, "changed": 是否為變更設計, "owner", "dist", "sites": [[段名, 母號, 子號]…],
   "units", "up", "down", "area_ping", "use"}
只收公司或機關起造的案子（個人起造人不收），而且要有一定規模（見 big_enough），不然整份都是自用住宅。
"""
import json
import re

PING_M2 = 3.305785
MIN_UNITS, MIN_M2 = 5, 1000
_ORG = re.compile(r"[^\s,，、;；:：()（）]*?(?:公司|銀行|基金會|合作社|農會|學校|大學|國小|國民小學|國中|國民中學|高中|高級中學|醫院|政府|公所|管理局|管理處)")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_SEC = re.compile(r"([\u4e00-\u9fff]+?段(?!徵)(?:[\u4e00-\u9fff]{1,6}?小段)?)")
_LOTS = re.compile(r"\s*(?:地號)?\s*((?:\d+(?:[-之]\d+)?(?:\s*[、,，]\s*)?)+)(?!\s*(?:\d|筆|年|米|公尺))")
_LOT = re.compile(r"(\d+)(?:[-之](\d+))?")


def orgs_of(s):
    """起造人欄位 → 公司或機關名稱（去掉負責人姓名；可能不只一家）。都是個人就回傳空清單。"""
    out = []
    for m in _ORG.findall(s or ""):
        m = re.sub(r"^(?:負責人|代表人|及|與|和)+", "", m)
        if len(m) >= 4 and m not in out:
            out.append(m)
    return out


def num(s):
    m = _NUM.search(str(s or "").replace(",", ""))
    return float(m.group()) if m else 0.0


def roc_date(s):
    """「115年11月09日」「1150105」「091/01/02」→ YYYY-MM-DD；不是日期回傳空字串。"""
    s = (s or "").strip()
    m = re.match(r"^(\d{2,3})\s*[年/.-]\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})", s) or re.match(r"^(\d{2,3})(\d{2})(\d{2})$", s)
    if not m:
        return ""
    y, mo, d = (int(x) for x in m.groups())
    return "%04d-%02d-%02d" % (y + 1911, mo, d) if 1 <= mo <= 12 and 1 <= d <= 31 else ""


def lot_no(mother, child=""):
    return str(int(mother)), str(int(child)) if str(child or "").strip().isdigit() and int(child) else ""


def sites_of(text):
    """地點文字 → [(段名, 母號, 子號)]；只寫段名、沒寫地號時母號是空字串。路名的「三段」「區段徵收」不算。"""
    out, text = [], (text or "").replace("臺", "台")
    for m in _SEC.finditer(text):
        sec = re.split(r"[區市鄉鎮]", m.group(1))[-1]
        if len(sec) < 3 or re.search(r"路|街|大道|線|未載|^[與及]|^[一二三四五六七八九十]+段", sec):
            continue
        lots = _LOTS.match(text, m.end())
        found = [(sec,) + lot_no(*x) for x in _LOT.findall(lots.group(1))] if lots else []
        for s in found or [(sec, "", "")]:
            if s not in out:
                out.append(s)
    return out


def big_enough(p):
    return p["units"] >= MIN_UNITS or p["area_ping"] * PING_M2 >= MIN_M2


# ------------------------------------------------------------------ 建管系統 API
def parse_api(text):
    """回應可能是 {"data": [...]}、{"data": null}，也可能好幾段 JSON 接在一起（新竹市）→ 原始資料列。"""
    dec, i, rows = json.JSONDecoder(), 0, []
    while True:
        starts = [p for p in (text.find("{", i), text.find("[", i)) if p >= 0]
        if not starts:
            return rows
        o, i = dec.raw_decode(text, min(starts))
        rows += (o.get("data") or []) if isinstance(o, dict) else o


def from_api(r, dists=()):
    """API 一列 → 一案；個人起造或沒有執照號碼、日期回傳 None。dists：這個縣市的行政區名（認得的才填）。"""
    owner, date = orgs_of(r.get("起造人代表人")), roc_date(r.get("發照日期"))
    no = (r.get("核發執照字號") or "").strip()
    if not owner or not date or not no:
        return None
    sites, dist = [], ""
    for g in r.get("地號") or []:
        sec, mo = (g.get("地段") or "").strip().replace("臺", "台"), str(g.get("地號母號") or "").strip()
        sub = (g.get("小段") or "").strip()
        if sec and mo.isdigit():
            s = (sec + (sub if sub and sub not in sec else ""),) + lot_no(mo, g.get("地號子號"))
            if s not in sites:
                sites.append(s)
    for g in (r.get("門牌") or []) + (r.get("地號") or []):
        dist = dist or next((d for d in dists if d in (g.get("行政區") or "").replace("臺", "台")), "")
    return {"no": no, "date": date, "kind": "建造執照", "changed": num(r.get("變更設計次數")) > 0,
            "owner": "、".join(owner), "dist": dist, "sites": [list(s) for s in sites],
            "units": int(num(r.get("戶數"))), "up": int(num(r.get("地上層數"))), "down": int(num(r.get("地下層數"))),
            "area_ping": round(num(r.get("總樓地板面積")) / PING_M2, 1), "use": (r.get("建築物用途") or "").strip()[:80]}


# ------------------------------------------------------------------ 新北市 CSV
def from_ntpc(rows, dists=()):
    """新北市 CSV（dict 列）→ 使用執照各案；同一張執照每筆地號一列，合併成一案。"""
    out = {}
    for r in rows:
        no, date, owner = (r.get("license_number") or "").strip(), roc_date(r.get("date_licensing")), orgs_of(r.get("proprietor"))
        if "使字" not in no or not date or not owner:
            continue
        p = {"no": no, "date": date, "kind": "使用執照", "changed": False, "owner": "、".join(owner),
             "dist": next((d for d in dists if d in (r.get("building_site") or "").replace("臺", "台")), ""), "sites": [],
             "units": int(num(r.get("households"))), "up": int(num(r.get("number_of_stories"))), "down": int(num(r.get("ground_floor"))),
             "area_ping": round(num(r.get("total_floor_area")) / PING_M2, 1), "use": (r.get("use_of_buildings") or "").strip()[:80]}
        q = out.setdefault(no, p)
        for k in ("units", "up", "down", "area_ping"):
            q[k] = max(q[k], p[k])
        for k in ("dist", "use"):
            q[k] = q[k] or p[k]
        q["sites"] += [list(s) for s in sites_of(r.get("building_site")) if list(s) not in q["sites"]]
    return list(out.values())


def merge(old, new, since):
    """同一張執照留最新的一次（變更設計會用同一個號碼再發一次），since 之前的不留；新的在前。"""
    by = {}
    for p in list(old) + list(new):
        if p["date"] >= since and (p["no"] not in by or p["date"] >= by[p["no"]]["date"]):
            by[p["no"]] = p
    return sorted(by.values(), key=lambda p: (p["date"], p["no"]), reverse=True)


# ------------------------------------------------------------------ 建商購地紀錄 ↔ 建照、預售屋備查
STAGES = {"建造執照": "已取得建照", "預售備查": "預售中", "使用執照": "完工"}
_TAIL = re.compile(r"(?:股份)?有限公司|事業|集團|機構|聯盟|合作")


def developers_of(s):
    """landbank 的建商欄（可能有括號說明、好幾家）→ 可以比對的名稱。"""
    s = re.sub(r"[（(][^）)]*[）)]", "", s or "")
    names = [_TAIL.sub("", x).strip() for x in re.split(r"[＋+、，,/／與及]", s)]
    return [x for x in names if len(x) >= 4]


def same_owner(devs, owner):
    return any(o.startswith(d) for d in devs for o in re.split(r"[、,，]", owner or ""))


def match_level(item, case):
    """「高」：同一段、同一地號；「中」：同一段、同一建商，但其中一邊沒寫地號；對不上回傳空字串。
    case：{"date", "owner", "dist", "sites"}。早於取得日期的不算（那是前一手的案子）。"""
    if not case["date"] or case["date"][:len(str(item.get("date") or ""))] < str(item.get("date") or ""):
        return ""
    a, b = (item.get("district") or "").replace("臺", "台"), (case.get("dist") or "").replace("臺", "台")
    if a and b and a != b:
        return ""
    mine = sites_of(item.get("location"))
    pairs = [(x, y) for x in mine for y in case["sites"] if x[0].endswith(y[0]) or y[0].endswith(x[0])]
    if any(x[1] and x[1] == y[1] and x[2] == y[2] for x, y in pairs):
        return "高"
    if any(not x[1] or not y[1] for x, y in pairs) and same_owner(developers_of(item.get("developer")), case["owner"]):
        return "中"
    return ""


def link(items, cases, order):
    """建商購地紀錄 → 有新進展的清單。cases：{縣市代碼: [case…]}（多一個 "kind"、"title"、"url"）；order：狀態由早到晚。
    只列比目前 status 更後面的進展；可信度高的優先，再取進度最後面、日期最新的。"""
    out = []
    for it in items:
        if it.get("status") in ("完工", "取消"):
            continue
        best = None
        for c in cases.get(it.get("county"), []):
            stage = STAGES[c["kind"]]
            if order.index(stage) <= order.index(it["status"]):
                continue
            lv = match_level(it, c)
            key = (lv == "高", order.index(stage), c["date"])
            if lv and (best is None or key > best[0]):
                best = (key, {"county": it["county"], "developer": it["developer"], "location": it["location"], "status": stage,
                              "level": lv, "date": c["date"], "title": c["title"], "owner": c["owner"], "units": c.get("units") or 0,
                              "url": c["url"]})
        if best:
            out.append(best[1])
    return out
