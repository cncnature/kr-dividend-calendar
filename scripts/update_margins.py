"""관련 종목 영업이익률(OPM) — OpenDART 단일회사 주요계정(fnlttSinglAcnt) 최신 분기 기준.

마진 지표 두 가지를 수출 품목 순위에 결합한다.
  ① 품목 수출단가(달러/kg) 전년동월비 — update_exports.py 가 계산 (가격 전가력·제품 믹스 대용치)
  ② 관련 종목 영업이익률 — 최신 분기 OPM 과 전년동기 대비 변화(%p). 연결(CFS) 우선, 없으면 개별(OFS).
근거: 매출총이익률·영업이익률 '수준'과 '개선'은 이후 수익률을 설명하는 대표 품질 팩터
      (Novy-Marx 2013 "The other side of value: The gross profitability premium", JFE).
출력: data/margins.json  {stock_code: {name, year, quarter, sales, op, opm, opm_py, opm_chg_pp, fs}}
환경: DART_API_KEY
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from update_dart import corp_codes  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = os.environ.get("DART_API_KEY", "")
URL = "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json?"
OUT = os.path.join(ROOT, "data", "margins.json")
# 보고서 코드: 1분기 11013, 반기 11012, 3분기 11014, 사업보고서 11011
QUARTERS = [(11014, "3Q"), (11012, "2Q"), (11013, "1Q"), (11011, "4Q")]


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except (ValueError, TypeError):
        return None


def fetch(corp_code: str, year: int, reprt: int) -> list[dict]:
    q = dict(crtfc_key=KEY, corp_code=corp_code, bsns_year=year, reprt_code=reprt)
    req = urllib.request.Request(URL + urllib.parse.urlencode(q), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    if d.get("status") != "000":
        global _dbg
        if _dbg < 3:
            _dbg += 1
            print(f"  fnlttSinglAcnt {corp_code} {year} {reprt}: {d.get('status')} {d.get('message')}", flush=True)
        return []
    return d.get("list", [])


_dbg = 0
_dbg2 = 0


def margin(rows: list[dict], fs: str) -> dict | None:
    """매출액·영업이익 당기 3개월(thstrm_amt)과 전년동기(frmtrm_amt)로 OPM 계산."""
    g = {}
    for r in rows:
        if r.get("fs_div") != fs:
            continue
        nm = r.get("account_nm", "").replace(" ", "")
        if nm in ("매출액", "수익(매출액)", "영업수익"):
            g["sales"] = r
        elif nm == "영업이익" or nm == "영업이익(손실)":
            g["op"] = r
    if "sales" not in g or "op" not in g:
        return None
    s, o = _num(g["sales"].get("thstrm_amount")), _num(g["op"].get("thstrm_amount"))
    sp, op_ = _num(g["sales"].get("frmtrm_amount")), _num(g["op"].get("frmtrm_amount"))
    if not s or o is None:
        return None
    opm = o / s * 100
    opm_py = op_ / sp * 100 if sp and op_ is not None else None
    return {"sales": s, "op": o, "opm": round(opm, 2), "opm_py": None if opm_py is None else round(opm_py, 2),
            "opm_chg_pp": None if opm_py is None else round(opm - opm_py, 2),
            "sales_yoy": None if not sp else round((s / sp - 1) * 100, 1), "fs": fs}


def latest_margin(corp_code: str) -> dict | None:
    """가장 최근에 제출된 분기부터 역순으로 시도 (3Q 보고서는 11월 중순 이후 제출)."""
    today = dt.date.today()
    tries = []
    for y in (today.year, today.year - 1):
        for code, q in QUARTERS:
            tries.append((y, code, q))
    for y, code, q in tries:
        try:
            rows = fetch(corp_code, y, code)
        except Exception:  # noqa: BLE001
            rows = []
        time.sleep(0.1)
        if not rows:
            continue
        global _dbg2
        if _dbg2 < 2:
            _dbg2 += 1
            print(f"  샘플 {corp_code} {y} {code}: " + " | ".join(f"{r.get('fs_div')}/{r.get('sj_div')}/{r.get('account_nm')}={r.get("thstrm_amount")}" for r in rows[:14]), flush=True)
        for fs in ("CFS", "OFS"):
            m = margin(rows, fs)
            if m:
                return {"year": y, "quarter": q, **m}
    return None


def main():
    if not KEY:
        print("DART_API_KEY 없음")
        return
    items = json.load(open(os.path.join(ROOT, "data", "export_items.json"), encoding="utf-8"))["items"]
    cc = corp_codes()
    out = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    stocks = {k: v for it in items for k, v in it["stocks"].items()}
    for code, name in stocks.items():
        if code not in cc:
            print("corp_code 없음", code, name)
            continue
        m = latest_margin(cc[code])
        if m:
            out[code] = {"name": name, **m, "updated": dt.date.today().isoformat()}
            print(f"{name:12s} {m['year']}{m['quarter']} OPM {m['opm']:6.1f}% (전년동기 {m['opm_py']}) 매출 YoY {m['sales_yoy']}")
        else:
            print("재무 없음", code, name)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
