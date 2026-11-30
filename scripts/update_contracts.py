"""관련 종목의 공시 기반 수주 모멘텀 — DART 단일판매ㆍ공급계약체결 공시(최근 12개월) 집계.

왜 공시인가: HBM 장기공급계약(LTA)·방산·LNG 수주 '예상치'는 언론·증권사 추정이라 검증 불가. 여기서는
  거래소 수시공시로 확정된 계약만 쓰고(금액·기간·지역이 공시 원문에 있음), 미공시 LTA는 '없음'으로 둔다.
지표(종목별 → 품목별 합산)
  contract_12m   최근 12개월 공시 계약금액 합계(원)
  sales          공시에 적힌 최근 매출액(원) (가장 최근 공시 기준)
  ratio_pct      계약금액 합계 / 최근 매출액 × 100  (수주 모멘텀)
  long_share     종료일이 다음 해 1/1 이후인 계약금액 비중(장기 공급 비중)
  export_share   판매·공급지역이 해외인 계약금액 비중
출력: data/contracts.json
환경: DART_API_KEY
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import dart_signals as S  # noqa: E402
from backtest_pead import parse_contract  # noqa: E402
from update_dart import corp_codes  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "contracts.json")
DOMESTIC = re.compile(r"국내|한국|대한민국|^-$|^$")


def list_contracts(corp_code: str, bgn: str, end: str) -> list[dict]:
    q = dict(crtfc_key=S.KEY, corp_code=corp_code, bgn_de=bgn, end_de=end, pblntf_detail_ty="I001", page_count=100)
    d = json.loads(S._get(S.LIST_URL + urllib.parse.urlencode(q)))
    if d.get("status") != "000":
        return []
    return [x for x in d.get("list", []) if re.search(r"단일판매.?공급계약체결", x["report_nm"].replace(" ", "")) and not re.search(r"정정|해지|철회", x["report_nm"])]


def parse_period(txt: str) -> tuple[str | None, str | None, str]:
    g = lambda pat: (re.search(pat, txt) or [None, None])[1]
    start = g(r"계약기간\s*시작일\s*(\d{4}-\d{2}-\d{2})")
    end = g(r"계약기간\s*시작일\s*(?:\d{4}-\d{2}-\d{2}|-)\s*종료일\s*(\d{4}-\d{2}-\d{2})")
    region = (g(r"판매.?공급지역\s*(.{1,30}?)\s*\d\.\s*계약기간") or "").strip()
    return start, end, region


def main():
    if not S.KEY:
        print("DART_API_KEY 없음")
        return
    items = json.load(open(os.path.join(ROOT, "data", "export_items.json"), encoding="utf-8"))["items"]
    cc = corp_codes()
    today = dt.date.today()
    bgn, end = (today - dt.timedelta(days=365)).strftime("%Y%m%d"), today.strftime("%Y%m%d")
    next_year = dt.date(today.year + 1, 1, 1).isoformat()
    prev = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    cache = prev.get("_docs", {})  # rcept_no → 파싱 결과
    out = {"_docs": cache, "generated": today.isoformat(), "window": [bgn, end]}
    stocks = {k: v for it in items for k, v in it["stocks"].items()}
    for code, name in stocks.items():
        if code not in cc:
            continue
        lst = list_contracts(cc[code], bgn, end)
        time.sleep(0.1)
        rows = []
        for x in lst:
            rn = x["rcept_no"]
            if rn not in cache:
                try:
                    t = S.doc_text(rn)
                    p = parse_contract(t)
                    st_, en, region = parse_period(t)
                    cache[rn] = {"amount": p["amount"], "sales": p["sales"], "ratio_pct": p["ratio_pct"], "party": p["party"][:40],
                                 "start": st_, "end": en, "region": region, "date": x["rcept_dt"]}
                    time.sleep(0.1)
                except Exception as exc:  # noqa: BLE001
                    cache[rn] = {"err": str(exc)[:60], "date": x["rcept_dt"]}
            if cache[rn].get("amount"):
                rows.append(cache[rn])
        total = sum(r["amount"] for r in rows)
        sales = max((r["sales"] or 0) for r in rows) if rows else None
        long_amt = sum(r["amount"] for r in rows if r.get("end") and r["end"] >= next_year)
        exp_amt = sum(r["amount"] for r in rows if r.get("region") and not DOMESTIC.search(r["region"]))
        out[code] = {"name": name, "n": len(rows), "contract_12m": total, "sales": sales,
                     "ratio_pct": round(total / sales * 100, 1) if sales else None,
                     "long_share": round(long_amt / total * 100) if total else None,
                     "export_share": round(exp_amt / total * 100) if total else None,
                     "latest": sorted(rows, key=lambda r: r["date"], reverse=True)[:3]}
        print(f"{name:12s} 공시 {len(rows)}건 합계 {total/1e8:,.0f}억 (매출대비 {out[code]['ratio_pct']}%) 장기 {out[code]['long_share']}% 해외 {out[code]['export_share']}%")
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
