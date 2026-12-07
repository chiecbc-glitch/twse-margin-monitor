#!/usr/bin/env python3
"""
證交所「信用交易統計」爬蟲：整體融資 + 8 個電子相關產業的融資餘額。

- 只用 Python 標準庫，不需 pip install。
- 可續跑：已抓過的日期不會重抓；休市日會記在 holidays，不再重複請求。
- 輸出：data/margin.json 與 data/margin.js（後者讓 index.html 直接雙擊也能開）。

用法：
    python fetch_margin.py                       # 補抓最近 7 天（日常排程用）
    python fetch_margin.py --days 730            # 回溯 2 年（首次建置）
    python fetch_margin.py --days 730 --budget-minutes 330   # 限制單次執行時間
"""
import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.parse
import urllib.request

URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN"
REFERER = "https://www.twse.com.tw/zh/trading/margin/mi-margn.html"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

# 證交所產業別代號 → 名稱（對應網頁下拉選單）
INDUSTRIES = {
    "24": "半導體業",
    "25": "電腦及週邊設備業",
    "26": "光電業",
    "27": "通信網路業",
    "28": "電子零組件業",
    "29": "電子通路業",
    "30": "資訊服務業",
    "31": "其他電子業",
}

TZ_TW = timezone(timedelta(hours=8))


class FetchError(Exception):
    pass


# ---------------------------------------------------------------- HTTP
_last_request = 0.0
DELAY = 3.0  # 秒；證交所對過於頻繁的請求會封鎖 IP，請勿調太小


def request_json(params, retries=4, timeout=30):
    global _last_request
    url = URL + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(retries):
        wait = DELAY + random.uniform(0, 1.0) - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, "Accept": "application/json", "Referer": REFERER}
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
            last = e
            time.sleep(10 * (i + 1))  # 退避重試
    raise FetchError(f"請求失敗：{params} → {last}")


# ---------------------------------------------------------------- 解析
def to_int(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "--", "-"):
        return 0
    try:
        return int(float(s))
    except ValueError:
        return None


def tables_of(js):
    """相容新版（tables）與舊版（creditList / data）格式。回傳 [(title, fields, rows)]。"""
    out = []
    for t in js.get("tables") or []:
        out.append((t.get("title", ""), t.get("fields") or [], t.get("data") or []))
    if not out and js.get("creditList"):
        out.append(("信用交易統計", js.get("creditFields") or [], js["creditList"]))
        if js.get("data"):
            out.append(("融資融券彙總", js.get("fields") or [], js["data"]))
    return out


def is_no_data(js):
    """True＝該日無資料（休市／尚未公布）；格式異常或被限流則丟出 FetchError。"""
    stat = str(js.get("stat", ""))
    if stat.upper().startswith("OK"):
        return not any(rows for _, _, rows in tables_of(js))
    if "沒有符合" in stat or "No matching" in stat or "不提供" in stat:
        return True
    raise FetchError(f"證交所回應異常：{stat or js}")


def parse_summary(js):
    """從「信用交易統計」取出整體 融資張數 / 融券張數 / 融資金額(仟元) 的『今日餘額』。"""
    for _, fields, rows in tables_of(js):
        if "今日餘額" not in fields:
            continue
        idx = fields.index("今日餘額")
        res = {}
        for r in rows:
            if not r or len(r) <= idx:
                continue
            label = str(r[0]).replace("（", "(").replace("）", ")").replace(" ", "")
            v = to_int(r[idx])
            if "融資" in label and "金額" in label:
                res["margin_amount_k"] = v
            elif "融資" in label and "單位" in label:
                res["margin_units"] = v
            elif "融券" in label and "單位" in label:
                res["short_units"] = v
        if "margin_units" in res and "margin_amount_k" in res:
            return res
    return None


def parse_industry(js):
    """個股明細表：加總『融資』的今日餘額（欄位中第一個「今日餘額」＝融資，第二個＝融券）。單位：張。"""
    for _, fields, rows in tables_of(js):
        if "代號" in fields and "今日餘額" in fields:
            idx = fields.index("今日餘額")
            total, stocks = None, 0
            for r in rows:
                if len(r) <= idx:
                    continue
                v = to_int(r[idx])
                if v is None:
                    raise FetchError("個股明細出現無法解析的數字")
                code = str(r[0]).strip()
                name = str(r[1]).strip() if len(r) > 1 else ""
                if not code or "合計" in code or "合計" in name:
                    total = v  # 證交所自帶的「合計」列（代號為空）：不可再當成個股加總
                else:
                    stocks += v
            if total is not None and total != stocks:
                print(f"  提醒：合計列 {total:,} 與個股加總 {stocks:,} 不一致，採用合計列", file=sys.stderr)
            return total if total is not None else stocks
    return None


def fetch_day(d):
    ds = d.strftime("%Y%m%d")
    js = request_json({"date": ds, "selectType": "MS", "response": "json"})
    if is_no_data(js):
        return None
    summ = parse_summary(js)
    if not summ:
        raise FetchError(f"{ds} 無法解析「信用交易統計」，證交所格式可能已變更")
    ind = {}
    for code in INDUSTRIES:
        js = request_json({"date": ds, "selectType": code, "response": "json"})
        if is_no_data(js):
            raise FetchError(f"{ds} 產業 {code} 無資料（整體有資料，疑似不完整，略過不存）")
        v = parse_industry(js)
        if v is None:
            raise FetchError(f"{ds} 產業 {code} 無法解析個股明細，證交所格式可能已變更")
        ind[code] = v
    return {"date": d.isoformat(), **summ, "ind": ind}


# ---------------------------------------------------------------- 存取
SCHEMA = 2  # v2：修正產業合計重複計算 → 舊版資料自動作廢並重抓


def load(out_dir):
    p = os.path.join(out_dir, "margin.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("schema") != SCHEMA:
            print(f"偵測到舊版資料（{len(data.get('rows', []))} 筆，產業數字有誤），已清除並重抓。", flush=True)
            data["rows"] = []
            data["_dirty"] = True  # 需要寫回檔案（即使這次沒抓到新資料）
        return data
    return {"rows": [], "holidays": []}


def save(out_dir, data):
    data["rows"].sort(key=lambda r: r["date"])
    data["holidays"] = sorted(set(data["holidays"]))
    data["industries"] = INDUSTRIES
    data.pop("_dirty", None)
    data["schema"] = SCHEMA
    data["updated"] = datetime.now(TZ_TW).isoformat(timespec="seconds")
    os.makedirs(out_dir, exist_ok=True)
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for name, text in (("margin.json", body), ("margin.js", "window.MARGIN_DATA=" + body + ";\n")):
        tmp = os.path.join(out_dir, name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, os.path.join(out_dir, name))


# ---------------------------------------------------------------- 主程式
def main(argv=None):
    global DELAY
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="往回補抓幾天（預設 7）")
    ap.add_argument("--delay", type=float, default=DELAY, help="每次請求間隔秒數（預設 3）")
    ap.add_argument("--budget-minutes", type=float, default=0, help="最長執行分鐘數，0＝不限")
    ap.add_argument("--out-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
    args = ap.parse_args(argv)
    DELAY = args.delay

    today = datetime.now(TZ_TW).date()
    data = load(args.out_dir)
    have = {r["date"] for r in data["rows"]}
    hol = set(data["holidays"])

    todo = []
    for i in range(args.days + 1):
        d = today - timedelta(days=i)
        if d.weekday() < 5 and d.isoformat() not in have and d.isoformat() not in hol:
            todo.append(d)  # 由新到舊

    print(f"待處理 {len(todo)} 個交易日候選（已有 {len(have)} 筆、休市 {len(hol)} 天）", flush=True)
    t0 = time.time()
    fails = 0
    added = 0
    aborted = False
    for d in todo:
        if args.budget_minutes and (time.time() - t0) / 60 > args.budget_minutes:
            print("已達時間上限，下次執行會接續。", flush=True)
            break
        try:
            row = fetch_day(d)
        except FetchError as e:
            fails += 1
            print(f"[失敗 {fails}/3] {d}: {e}", file=sys.stderr, flush=True)
            if fails >= 3:
                print("連續失敗，停止（可能被限流或格式變更）。已抓到的資料已保存。", file=sys.stderr)
                aborted = True
                break
            continue
        fails = 0
        if row is None:
            # 近 3 天無資料可能只是尚未公布，不能當成休市記下來
            if (today - d).days >= 3:
                hol.add(d.isoformat())
                data["holidays"] = list(hol)
                save(args.out_dir, data)
            print(f"{d} 無資料", flush=True)
            continue
        data["rows"].append(row)
        added += 1
        save(args.out_dir, data)
        print(f"{d} OK  融資 {row['margin_units']:,} 張 / {row['margin_amount_k']/1e5:,.0f} 億", flush=True)

    # 沒有任何變動時不要寫檔：否則「updated」時間戳每次都會改變，造成無意義的 commit 與網頁重新部署
    if data.get("_dirty") or not os.path.exists(os.path.join(args.out_dir, "margin.json")):
        save(args.out_dir, data)
    print(f"完成：新增 {added} 筆，共 {len(data['rows'])} 筆。", flush=True)
    return 1 if aborted else 0


if __name__ == "__main__":
    sys.exit(main())
