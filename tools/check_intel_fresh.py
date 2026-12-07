"""檢查每週情資排程有沒有漏跑。

每週一的雲端排程（tools/routine_prompt.md）跑完會在 data/update_log/ 寫一份 YYYY-MM-DD*.md 紀錄。
最新一份紀錄距今（台灣日期）超過 7 天，代表排程至少漏跑一週（例如 2026-11-23 那週就沒跑，當時沒人發現）。

    python tools/check_intel_fresh.py              # 只檢查：過期就印出「[提醒] …」（tools/ci.sh 用，會寫進 logs/ci/latest.md）
    python tools/check_intel_fresh.py --issue      # 過期就在 GitHub 開 Issue（或在已開的那張留言）；恢復更新就自動關掉
    python tools/check_intel_fresh.py --today 2026-11-25   # 指定「今天」（測試用）

結束代碼一律為 0：漏跑只是提醒，不擋網站部署。
"""
import argparse
import datetime
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "data", "update_log")
MAX_DAYS = 7
ISSUE_TITLE = "自動回報：每週情資排程漏跑"
LABEL = "情資漏跑"   # 和資料更新的「自動回報」分開：資料更新的提醒不會留言到這張，這張自動關閉也不會關到別張
TW = datetime.timezone(datetime.timedelta(hours=8))
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def latest_log_date(log_dir=LOG_DIR):
    """data/update_log/ 裡檔名開頭日期最新的一天；沒有任何紀錄就回傳 None。"""
    best = None
    try:
        names = os.listdir(log_dir)
    except OSError:
        return None
    for name in names:
        m = _DATE.match(name)
        if not m or not name.endswith(".md"):
            continue
        try:
            d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        if best is None or d > best:
            best = d
    return best


def check(today, log_dir=LOG_DIR, max_days=MAX_DAYS):
    """回傳 (是否過期, 最新紀錄日期, 距今天數, 說明文字)。"""
    last = latest_log_date(log_dir)
    if last is None:
        return True, None, None, "[提醒] 每週情資：data/update_log/ 沒有任何更新紀錄，雲端排程可能沒有在跑"
    days = (today - last).days
    if days > max_days:
        return True, last, days, ("[提醒] 每週情資已 %d 天沒有更新（最新紀錄 %s），每週一的雲端排程可能漏跑，"
                                  "請到 claude.ai/code 的排程頁面看執行紀錄" % (days, last.isoformat()))
    return False, last, days, "每週情資正常：最新紀錄 %s（%d 天前）" % (last.isoformat(), days)


def gh(*args, input_text=None):
    try:
        r = subprocess.run(["gh", *args], input=input_text, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def open_issue_number():
    """標題為 ISSUE_TITLE、還沒關的 Issue 編號；沒有就回傳空字串。"""
    rc, out, _ = gh("issue", "list", "--state", "open", "--label", LABEL, "--search", ISSUE_TITLE + " in:title",
                    "--json", "number,title", "--jq", '.[] | select(.title == "%s") | .number' % ISSUE_TITLE)
    return out.splitlines()[0] if rc == 0 and out else ""


def sync_issue(stale, text, run_url=""):
    """過期：開 Issue（已有就留言，每週最多一則，由排程頻率決定）。沒過期：有開著的就留言後關掉。"""
    if not os.environ.get("GH_TOKEN"):
        print("沒有 GH_TOKEN，略過 Issue")
        return
    num = open_issue_number()
    body = text + ("\n\n執行紀錄：" + run_url if run_url else "")
    if stale:
        gh("label", "create", LABEL, "--color", "fbca04", "--description", "每週情資排程超過 7 天沒有更新", "--force")
        if num:
            rc, out, err = gh("issue", "comment", num, "--body-file", "-", input_text=body)
        else:
            rc, out, err = gh("issue", "create", "--title", ISSUE_TITLE, "--label", LABEL, "--body-file", "-", input_text=body)
        print("Issue：", out or err)
    elif num:
        rc, out, err = gh("issue", "close", num, "--comment", text + "，自動關閉。")
        print("已關閉 Issue #%s" % num if rc == 0 else "關閉 Issue 失敗：" + err)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--issue", action="store_true", help="過期時在 GitHub 開 Issue，恢復時關掉")
    ap.add_argument("--today", help="指定今天 YYYY-MM-DD（測試用，預設台灣今天）")
    ap.add_argument("--max-days", type=int, default=MAX_DAYS)
    ap.add_argument("--log-dir", default=LOG_DIR)
    a = ap.parse_args(argv)
    today = datetime.date.fromisoformat(a.today) if a.today else datetime.datetime.now(TW).date()
    stale, _, _, text = check(today, a.log_dir, a.max_days)
    print(text)
    if a.issue:
        s, r, i = os.environ.get("GITHUB_SERVER_URL"), os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
        sync_issue(stale, text, "%s/%s/actions/runs/%s" % (s, r, i) if s and r and i else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
