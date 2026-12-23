"""배당락 전후 주가 통계 계산 (GitHub Actions에서 실행).

데이터: 네이버 금융 일봉 (fchart.stock.naver.com, XML)
각 과거 배당락일(E)에 대해
  pre_close      : E 직전 거래일 종가(배당 권리 포함 마지막 가격)
  ex_close       : E 종가
  ex_day_pct     : (ex_close / pre_close - 1) × 100     ← 배당락일 하락률
  theory_pct     : -dps / pre_close × 100               ← 배당금만큼의 이론 배당락
  excess_pct     : ex_day_pct - theory_pct              ← 이론치 대비 추가 하락(-)/선방(+)
  runup_days     : E 이전 40거래일 구간 저점이 E로부터 며칠 전인지 (= "배당락 n일 전부터 상승")
  runup_pct      : 저점 종가 → pre_close 상승률
  pre5_pct       : E 직전 5거래일 등락률
  recover_days   : E 이후 종가가 pre_close를 회복하기까지 거래일 수 (60거래일 내 미회복이면 null)
출력: data/price_stats.json  {code: {ex_date: {...}}}
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAVER = "https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count={count}&requestType=0"
LOOKBACK = 40
RECOVER_WINDOW = 60


def fetch_daily(code: str, count: int = 800) -> list[tuple[dt.date, float]]:
    req = urllib.request.Request(NAVER.format(code=code, count=count), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
    # 네이버 응답은 <?xml ... encoding="euc-kr"?> 선언 — expat이 다바이트 인코딩을 거부하므로 먼저 문자열로 디코딩
    import re
    txt = raw.decode("euc-kr", "ignore") if b"euc-kr" in raw[:100].lower() else raw.decode("utf-8", "ignore")
    txt = re.sub(r"^<\?xml[^>]*\?>", "", txt.strip())
    root = ET.fromstring(txt)
    out = []
    for item in root.iter("item"):
        d, o, h, l, c, v = item.attrib["data"].split("|")
        out.append((dt.datetime.strptime(d, "%Y%m%d").date(), float(c)))
    return sorted(out)


def compute(series: list[tuple[dt.date, float]], ex_date: dt.date, dps: float | None) -> dict | None:
    dates = [d for d, _ in series]
    closes = [c for _, c in series]
    if ex_date not in dates:
        return None
    i = dates.index(ex_date)
    if i < 2:
        return None
    pre_close, ex_close = closes[i - 1], closes[i]
    ex_day_pct = (ex_close / pre_close - 1) * 100
    lo = max(0, i - 1 - LOOKBACK)
    window = closes[lo:i]            # 배당락 전일까지
    j = lo + window.index(min(window))
    runup_days = (i - 1) - j         # 저점으로부터 배당락 전일까지의 거래일 수
    runup_pct = (pre_close / closes[j] - 1) * 100
    pre5_pct = (pre_close / closes[i - 6] - 1) * 100 if i >= 6 else None
    recover = None
    for k in range(i + 1, min(len(closes), i + 1 + RECOVER_WINDOW)):
        if closes[k] >= pre_close:
            recover = k - i
            break
    theory = (-dps / pre_close * 100) if dps else None
    r = lambda x: None if x is None else round(x, 2)
    return {
        "pre_close": pre_close, "ex_close": ex_close,
        "ex_day_pct": r(ex_day_pct), "theory_pct": r(theory),
        "excess_pct": r(ex_day_pct - theory) if theory is not None else None,
        "runup_days": runup_days + 1, "runup_pct": r(runup_pct),
        "runup_start": dates[j].isoformat(), "pre5_pct": r(pre5_pct),
        "recover_days": recover, "low_close": closes[j],
    }


def main():
    sys.path.insert(0, os.path.dirname(__file__))
    from concurrent.futures import ThreadPoolExecutor
    from build import derive
    from stocks_auto import confirmed_merged, load_all_stocks

    stocks = load_all_stocks()
    confirmed = confirmed_merged()
    sp = os.path.join(ROOT, "data", "price_stats.json")
    stats = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    lp = os.path.join(ROOT, "data", "last_close.json")
    last = json.load(open(lp, encoding="utf-8")) if os.path.exists(lp) else {}
    today = dt.date.today()

    jobs = []
    for st in stocks:
        code = st["code"]
        ex_dates: dict[str, float | None] = {e: None for e in st.get("history_ex_dates", [])}
        for d in st.get("dividends", []) + confirmed.get(code, []):
            ex = derive(dt.date.fromisoformat(d["record_date"]))["ex_date"]
            ex_dates[ex] = d.get("dps")
        todo = [e for e in ex_dates if dt.date.fromisoformat(e) < today and e not in stats.get(code, {})]
        stale = last.get(code, {}).get("date", "") < (today - dt.timedelta(days=1)).isoformat()
        if todo or stale:
            jobs.append((st, todo, ex_dates))

    def work(job):
        st, todo, ex_dates = job
        try:
            series = fetch_daily(st["code"], count=800 if todo else 5)
        except Exception as exc:  # noqa: BLE001
            return st, todo, ex_dates, None, str(exc)[:60]
        return st, todo, ex_dates, series, None

    n_stats = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for st, todo, ex_dates, series, err in ex.map(work, jobs):
            code = st["code"]
            if not series:
                print(f"[{code}] fetch failed: {err}")
                continue
            last[code] = {"close": series[-1][1], "date": series[-1][0].isoformat()}
            for e in todo:
                res = compute(series, dt.date.fromisoformat(e), ex_dates[e])
                if res:
                    stats.setdefault(code, {})[e] = res
                    n_stats += 1
    print(f"종목 {len(stocks)}개 중 조회 {len(jobs)}개, 새 배당락 통계 {n_stats}건")
    json.dump(stats, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(last, open(lp, "w", encoding="utf-8"), ensure_ascii=False)


if __name__ == "__main__":
    main()
