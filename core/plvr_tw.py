"""全台實價登錄下載器（給 GitHub Actions 產生全台網頁資料用；只用標準函式庫）。

和 plvr.py（只抓臺南市）同樣的三種檔案，但一次拿全國：
  1. 季檔     DownloadSeason?season=115S2&type=zip&fileName=lvr_landcsv.zip   （全國 zip）
             抓不到 zip 時改成逐縣市 DownloadSeason?season=…&fileName=A_lvr_land_A.csv
  2. 前期檔   DownloadHistory?type=history&fileName=20260911                    （本來就是全國 zip）
  3. 本期檔   Download?type=zip&fileName=lvr_landcsv.zip                       （全國 zip；失敗改逐縣市）

下載後一律展開成「一期一個資料夾、每縣市三個檔」（a 買賣、b 預售屋、c 租賃）：
  data/cache/plvr_tw/season_115S2/a_lvr_land_a.csv、a_lvr_land_b.csv、a_lvr_land_c.csv、b_lvr_land_a.csv …
資料夾裡有 _done_v2 檔才算完整（舊版的 _done 仍可讀，但更新時會重抓一次以補上租賃檔）；季檔與前期檔不會變，下載過就不再下載；本期檔每次重抓。
"""
import datetime
import io
import os
import shutil
import time
import zipfile

from . import plvr, prices
from .taiwan import COUNTIES

CACHE = os.path.join(prices.CACHE_DIR, "plvr_tw")
BASE_URL = plvr.BASE_URL
KINDS = ("a", "b")                     # a=不動產買賣、b=預售屋
FILE_KINDS = ("a", "b", "c")           # 下載時另外帶 c=租賃（租金行情）
DONE = "_done_v2"                      # v2 起含租賃檔；只有舊標記的資料夾會重抓一次
CODES = [c["code"].lower() for c in COUNTIES]
# 離島（澎湖、金門、連江）偶爾整季沒有檔案；其他縣市少了就是沒抓好，不能當作這一季完成
ISLANDS = {"x", "w", "z"}
# 要保留幾季：土地「近兩年」、租金「比去年」要 24 個月以上（每季檔約涵蓋 3 個月的登錄，交易日期還會再早一點）
SEASONS = 9


def _missing(name):
    """這一期資料夾裡還沒有買賣檔（a）的縣市代碼。"""
    d = _dir(name)
    return [c for c in CODES if not os.path.exists(os.path.join(d, "%s_lvr_land_a.csv" % c))]


def _say(progress, msg):
    if progress:
        progress(msg)
    else:
        print(msg, flush=True)


def _dir(name):
    return os.path.join(CACHE, name)


def is_done(name):
    return os.path.exists(os.path.join(_dir(name), DONE))


def _mark_done(name, note=""):
    with open(os.path.join(_dir(name), DONE), "w", encoding="utf-8") as f:
        f.write(note or datetime.datetime.now().isoformat())


def _extract_zip(z_bytes, name):
    """把全國 zip 裡各縣市的買賣檔、預售屋檔、租賃檔展開到資料夾；回傳展開了幾個買賣檔。"""
    d = _dir(name)
    os.makedirs(d, exist_ok=True)
    n = 0
    with zipfile.ZipFile(io.BytesIO(z_bytes)) as z:
        for member in z.namelist():
            base = member.split("/")[-1].lower()
            for code in CODES:
                for kind in FILE_KINDS:
                    if base == "%s_lvr_land_%s.csv" % (code, kind):
                        with open(os.path.join(d, base), "wb") as f:
                            f.write(z.read(member))
                        n += kind == "a"
    return n


def _per_county(name, url_for, progress, insecure=False):
    """逐縣市下載（全國 zip 抓不到時的備案）；回傳拿到幾個縣市的買賣檔。"""
    d = _dir(name)
    os.makedirs(d, exist_ok=True)
    got = 0
    for i, c in enumerate(COUNTIES):
        if i == 3 and got == 0:
            break                          # 前幾個縣市都沒有：這一期根本還沒釋出，不必再問
        for kind in FILE_KINDS:
            try:
                b = plvr.fetch(url_for(c["code"], kind.upper()), insecure=insecure)
            except plvr.DownloadError as e:
                _say(progress, "  %s %s %s 失敗：%s" % (name, c["short"], kind, e))
                continue
            if plvr.looks_like_csv(b):
                with open(os.path.join(d, "%s_lvr_land_%s.csv" % (c["code"].lower(), kind)), "wb") as f:
                    f.write(b)
                if kind == "a":
                    got += 1
            time.sleep(0.5)
    return got


def _season(name, progress, insecure):
    """下載某一季；尚未釋出回傳 False。"""
    if is_done("season_" + name):
        return True
    _say(progress, "下載季檔 %s（全國）…" % name)
    try:
        z = plvr.fetch("%s/DownloadSeason?season=%s&type=zip&fileName=lvr_landcsv.zip" % (BASE_URL, name),
                       timeout=600, insecure=insecure)
    except plvr.DownloadError as e:
        z = b""
        _say(progress, "  全國 zip 失敗：%s，改逐縣市下載" % e)
    if z[:2] == b"PK" and _extract_zip(z, "season_" + name) >= len(CODES):
        _mark_done("season_" + name, "zip")
        return True
    got = _per_county("season_" + name, lambda code, kind: "%s/DownloadSeason?season=%s&fileName=%s_lvr_land_%s.csv" % (
        BASE_URL, name, code, kind), progress, insecure)
    miss = _missing("season_" + name)
    if got and set(miss) <= ISLANDS:   # 離島偶爾整季沒有檔案；本島縣市少了就下次再補
        _mark_done("season_" + name, "per-county %d" % got)
        return True
    if got:
        print("[提醒] 季檔 %s 有縣市沒抓到（%s），這次先不用這一季，下次更新再補" % (name, "、".join(miss)), flush=True)
    if not _old_done("season_" + name):  # 舊版下載過（只有 _done）的保留，下次再補抓租賃檔；全新的半套才刪掉
        shutil.rmtree(_dir("season_" + name), ignore_errors=True)
    return False


def _old_done(name):
    return os.path.exists(os.path.join(_dir(name), "_done"))


def update(progress=None, seasons_wanted=SEASONS, insecure=False, today=None):
    """下載（或補齊）全台資料。回傳資料夾清單。"""
    today = today or datetime.date.today()
    os.makedirs(CACHE, exist_ok=True)
    found = []
    for roc, q in plvr.season_candidates(today, seasons_wanted + 2):    # 第一個是本季（一定還沒釋出），中間也可能缺一季
        name = plvr.season_name(roc, q)
        if is_done("season_" + name) or _season(name, progress, insecure) or _old_done("season_" + name):
            found.append((roc, q))         # 這次下載失敗但舊版資料還在，也照樣用（不會因為一次忙線就刪掉舊季檔）
        elif found:
            print("[提醒] 季檔 %s 這次下載不到，網站資料會少這一季（下次更新再試）" % name, flush=True)
            continue                       # 中間有一季抓不到：跳過，繼續找更舊的，湊滿 seasons_wanted 季
        if len(found) >= seasons_wanted:
            break
    if not found:
        raise plvr.DownloadError("找不到任何可下載的季檔（全國）。")
    latest_end = plvr.season_end_date(*found[0])
    keep = {"season_" + plvr.season_name(*f) for f in found}

    # 前期檔：比最新季檔還新的才需要
    try:
        html = plvr.fetch(BASE_URL + "/DownloadHistory_ajax_list", timeout=60, insecure=insecure).decode("utf-8", "replace")
        dates = [d for d in plvr.parse_history_dates(html) if d > latest_end]
    except plvr.DownloadError as e:
        _say(progress, "讀取前期發布清單失敗：%s（沿用已下載的前期檔）" % e)
        dates = []
        keep.update(n for n in os.listdir(CACHE) if n.startswith("hist_") and n[5:] > latest_end and is_done(n))
    for d in dates:
        name = "hist_" + d
        keep.add(name)
        if is_done(name):
            continue
        _say(progress, "下載前期檔 %s（全國）…" % d)
        try:
            z = plvr.fetch("%s/DownloadHistory?type=history&fileName=%s" % (BASE_URL, d), timeout=600, insecure=insecure)
        except plvr.DownloadError as e:
            _say(progress, "  前期檔 %s 下載失敗：%s（這次先跳過）" % (d, e))
            continue
        if z[:2] == b"PK" and _extract_zip(z, name):
            _mark_done(name)

    # 本期檔：每次重抓
    _say(progress, "下載本期檔（全國）…")
    shutil.rmtree(_dir("cur_new"), ignore_errors=True)
    try:
        z = plvr.fetch("%s/Download?type=zip&fileName=lvr_landcsv.zip" % BASE_URL, timeout=600, insecure=insecure)
    except plvr.DownloadError:
        z = b""
    got = _extract_zip(z, "cur_new") if z[:2] == b"PK" else 0
    if got < len(CODES):
        got = max(got, _per_county("cur_new", lambda code, kind: "%s/Download?fileName=%s_lvr_land_%s.csv" % (BASE_URL, code, kind),
                                   progress, insecure))
    if (got and set(_missing("cur_new")) <= ISLANDS) or (got and not is_done("cur") and not _old_done("cur")):
        shutil.rmtree(_dir("cur"), ignore_errors=True)
        os.replace(_dir("cur_new"), _dir("cur"))
        _mark_done("cur", today.isoformat())
    else:
        shutil.rmtree(_dir("cur_new"), ignore_errors=True)
        _say(progress, "本期檔只拿到 %d 個縣市，沿用上次下載的本期檔。" % got)
    if is_done("cur") or _old_done("cur"):
        keep.add("cur")

    # 清掉用不到的舊資料夾（被新季檔涵蓋的前期檔、太舊的季檔）
    for name in os.listdir(CACHE):
        if os.path.isdir(_dir(name)) and name not in keep:
            shutil.rmtree(_dir(name), ignore_errors=True)
    return sorted(keep)


def folders():
    if not os.path.isdir(CACHE):
        return []
    # 舊版（沒有租賃檔）下載的資料夾也照樣讀，下次更新時才補抓
    return sorted(n for n in os.listdir(CACHE) if os.path.isdir(_dir(n))
                  and (is_done(n) or os.path.exists(os.path.join(_dir(n), "_done"))))


def load_county(code, cancels=None):
    """某縣市的所有交易（買賣＋預售），已去重。

    傳入 cancels（list）時，已解約的預售屋另外放進 cancels（去重後），給「建案解約率」用。"""
    code = code.lower()
    txs, cx = [], []
    for name in folders():
        for kind in KINDS:
            path = os.path.join(_dir(name), "%s_lvr_land_%s.csv" % (code, kind))
            if not os.path.exists(path):
                continue
            with open(path, "rb") as f:
                text = f.read().decode("utf-8-sig", "replace")
            if text.strip():
                for x in prices.parse_csv_text(text, presale=(kind == "b"), keep_cancelled=True):
                    (cx if x.get("cancel") else txs).append(x)
    cx = prices.dedupe(cx)
    gone = {x["id"] for x in cx if x["id"]}
    if cancels is not None:
        cancels.extend(cx)
    return prices.dedupe([x for x in txs if x["id"] not in gone])


def load_county_land(code):
    """某縣市的純土地成交（全部大小，已去重）；大面積的篩選在 core/land.py。"""
    from . import land
    code = code.lower()
    items = []
    for name in folders():
        path = os.path.join(_dir(name), "%s_lvr_land_a.csv" % code)
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig", "replace")
        if text.strip():
            items.extend(land.parse_land_csv(text))
    return prices.dedupe(items)


def rent_files(code):
    """某縣市已下載的租賃檔路徑（診斷用）。"""
    code = code.lower()
    out = []
    for name in folders():
        path = os.path.join(_dir(name), "%s_lvr_land_c.csv" % code)
        if os.path.exists(path):
            out.append(path)
    return out


def load_county_rent(code):
    """某縣市的所有住宅租賃（已去重）；沒有租賃檔回傳空 list。"""
    from . import rent
    code = code.lower()
    items = []
    for name in folders():
        path = os.path.join(_dir(name), "%s_lvr_land_c.csv" % code)
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig", "replace")
        if text.strip():
            items.extend(rent.parse_rent_csv(text))
    return rent.dedupe(items)


def as_of():
    p = os.path.join(_dir("cur"), DONE)
    if not os.path.exists(p):
        p = os.path.join(_dir("cur"), "_done")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read().strip()[:10]
    except OSError:
        return datetime.date.today().isoformat()
