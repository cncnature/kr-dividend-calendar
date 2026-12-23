"""시장 전체 '현금ㆍ현물배당결정' 공시 수집 → 상장사 전 종목 배당 기준일·배당금 (data/confirmed_all.json).

stocks.json(수동 시드 20종목)과 별개로, 유가증권·코스닥 전 종목의 배당결정 공시를 DART에서 모아
build.py 가 종목을 자동 생성한다(시드에 없는 종목은 공시 기준일 패턴으로 다음 해 일정을 예상).

- 공시 목록: list.json, corp_code 없이 pblntf_ty=I(거래소공시), 80일 단위 분할 (dart_signals.list_all)
- 원문 파싱: update_dart.parse_doc (1주당 배당금·배당기준일·지급예정일·배당종류), 결과는 data/div_docs_cache.json 에 캐시
- 기간: 첫 실행/주 1회(DART_ALL_FULL=1)는 DART_ALL_DAYS(기본 430일), 평일 일일 실행은 최근 10일만 추가
출력: data/confirmed_all.json  {code: {"name", "market", "items": [{period, record_date, dps, pay_date, source, rcept_no, disclosed, report}]}}
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(__file__))
import dart_signals as S  # noqa: E402
from update_dart import parse_doc, period_from  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "confirmed_all.json")
CACHE = os.path.join(ROOT, "data", "div_docs_cache.json")
PAT = re.compile(r"현금.?현물배당결정|현금배당결정|현물배당결정")


def main():
    if not S.KEY:
        print("DART_API_KEY 없음")
        return
    today = dt.date.today()
    full = os.environ.get("DART_ALL_FULL") == "1" or not os.path.exists(OUT)
    days = int(os.environ.get("DART_ALL_DAYS", "430")) if full else 10
    b, e = (today - dt.timedelta(days=days)).strftime("%Y%m%d"), today.strftime("%Y%m%d")
    print(f"기간 {b}~{e} ({'전체' if full else '증분'})", flush=True)

    rows = [x for x in S.list_all(b, e, pblntf_ty="I") if x.get("stock_code") and PAT.search(x["report_nm"].replace(" ", "")) and "자회사" not in x["report_nm"]]
    print("배당결정 공시", len(rows), flush=True)

    cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
    todo = [x["rcept_no"] for x in rows if x["rcept_no"] not in cache]
    print("원문 파싱 신규", len(todo), flush=True)
    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(parse_doc, rn): rn for rn in todo}
        for f in as_completed(futs):
            rn = futs[f]
            try:
                cache[rn] = f.result()
            except Exception as exc:  # noqa: BLE001
                cache[rn] = {"err": str(exc)[:60]}
            done += 1
            if done % 300 == 0:
                print("  파싱", done, flush=True)
                json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)

    prev = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    out = prev
    n_new = 0
    for x in sorted(rows, key=lambda r: r["rcept_dt"]):  # 오래된 것부터 → 같은 기준일은 최신(정정) 공시가 덮어씀
        info = cache.get(x["rcept_no"]) or {}
        if not info.get("record_date"):
            continue
        code = x["stock_code"]
        ent = out.setdefault(code, {"name": x["corp_name"], "market": "KOSPI" if x["corp_cls"] == "Y" else "KOSDAQ", "items": []})
        ent["name"] = x["corp_name"]
        item = {"period": period_from(info["record_date"], info.get("kind")), "record_date": info["record_date"], "dps": info.get("dps"),
                "pay_date": info.get("pay_date"), "kind": info.get("kind"), "source": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={x['rcept_no']}",
                "rcept_no": x["rcept_no"], "disclosed": x["rcept_dt"], "report": x["report_nm"].strip()}
        if any(i["rcept_no"] == item["rcept_no"] for i in ent["items"]):
            continue
        ent["items"] = sorted([i for i in ent["items"] if i["record_date"] != item["record_date"]] + [item], key=lambda i: i["record_date"], reverse=True)
        n_new += 1
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n_items = sum(len(v["items"]) for v in out.values())
    print(f"종목 {len(out)}개, 배당 건 {n_items}건 (신규 {n_new})", flush=True)


if __name__ == "__main__":
    main()
