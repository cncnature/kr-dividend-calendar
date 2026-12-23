"""시드 종목(data/stocks.json) + DART 전 종목 배당결정 공시(data/confirmed_all.json)로 종목 목록을 합친다.

자동 생성 종목의 규칙: 최근 15개월 공시 기준일을 귀속기간(결산/1Q/2Q/3Q)별로 모아 가장 최근 (월, 일)을 다음 해에도 쓰는 fixed 규칙.
월말 기준일은 일=31로 저장해 build.rule_dates 가 해당 월 말일로 맞춘다. 귀속 라벨은 rule["labels"]{월: 라벨}로 보존.
freq: 귀속기간 종류 수 1→연, 2→반기, 3 이상→분기. confidence: 공시 기반이므로 B.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(path, default):
    p = os.path.join(ROOT, path)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default


def auto_stock(code: str, ent: dict, today: dt.date) -> dict | None:
    since = (today - dt.timedelta(days=457)).isoformat()  # 15개월
    items = [i for i in ent["items"] if i["record_date"] >= since]
    if not items:
        return None
    by_type: dict[str, dict] = {}
    for i in sorted(items, key=lambda x: x["record_date"]):  # 최신이 덮어씀
        by_type[i["period"].split("-")[1]] = i
    dates, labels = [], {}
    for typ, i in by_type.items():
        r = dt.date.fromisoformat(i["record_date"])
        day = 31 if r.day == calendar.monthrange(r.year, r.month)[1] else r.day
        if r.month in labels:  # 같은 달에 두 종류가 잡히면(드묾) 최신 것만
            continue
        dates.append([r.month, day])
        labels[str(r.month)] = typ
    n = len(by_type)
    freq = "연" if n == 1 else "반기" if n == 2 else "분기"
    return {"code": code, "name": ent["name"], "market": ent["market"], "freq": freq,
            "rule": {"type": "fixed", "dates": sorted(dates), "labels": labels},
            "confidence": "B", "auto": True,
            "note": f"DART 배당결정 공시 {len(items)}건(최근 15개월) 기준 자동 생성 — 기준일은 직전 공시와 같은 월·일로 예상, 공시가 오면 확정으로 교체.",
            "dividends": [{k: i.get(k) for k in ("period", "record_date", "dps", "pay_date", "source")} for i in ent["items"][:8]],
            "history_ex_dates": []}


def load_all_stocks(today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    seeds = _load("data/stocks.json", {"stocks": []})["stocks"]
    seed_codes = {s["code"] for s in seeds}
    out = list(seeds)
    for code, ent in _load("data/confirmed_all.json", {}).items():
        if code in seed_codes:
            continue
        st = auto_stock(code, ent, today)
        if st:
            out.append(st)
    return out


def confirmed_merged() -> dict:
    """시드용 confirmed.json + 전 종목 confirmed_all.json 을 {code: [items]} 로 합친다(시드 우선)."""
    conf = _load("data/confirmed.json", {})
    for code, ent in _load("data/confirmed_all.json", {}).items():
        if code not in conf:
            conf[code] = [{k: v for k, v in i.items() if k != "kind"} for i in ent["items"]]
    return conf
