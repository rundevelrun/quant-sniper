"""추세전환에 외국인 수급 필터 추가 검증.

전일까지 코스피 외국인 N일 누적 순매수로 국내 주식 ETF(KODEX 200, 코스닥150)는 순매수일 때만,
인버스는 순매도일 때만 후보로 둔다. 해외·채권·금·달러는 영향 없음. 인버스 15% 상한 적용(현재 정책).
"""
import itertools
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import etf_robustness as er  # noqa: E402

INV, DOM = "114800", {"069500", "229200"}


def main():
    dates, arr, si = er.prepare()
    f = pd.read_csv(os.path.join(er.CACHE, "flows", "investor_KOSPI.csv"), dtype={"date": str}).drop_duplicates("date")
    f.index = pd.to_datetime(f["date"])
    fn = f["foreign"].reindex(dates).fillna(0)
    cap = lambda c, i: 15 / 40 if c == INV else 1.0
    grid = list(itertools.product([40, 60, 90, 120], [(40, 80), (60, 120), (90, 180), (20, 120), (120, 240)]))
    start = max(si, int(dates.searchsorted(pd.Timestamp("2015-03-01"))))
    variants = {"현재 (수급 필터 없음)": None}
    for n in (5, 20, 60):
        s = fn.rolling(n).sum().shift(1).values  # 전일까지
        def make(s, mode):
            def ok(c, i):
                if c in DOM and mode in ("dom", "both"):
                    return s[i] > 0
                if c == INV and mode in ("inv", "both"):
                    return s[i] < 0
                return True
            return ok
        variants[f"{n}일 · 국내ETF만"] = make(s, "dom")
        variants[f"{n}일 · 인버스만"] = make(s, "inv")
        variants[f"{n}일 · 둘 다"] = make(s, "both")
    rows = []
    for name, fnc in variants.items():
        kw = {"size_fn": cap, "cash_rate": 0.03, "elig_fn": fnc}
        eq, tr = er.simulate(dates, arr, start, alloc=1.0, **kw, **er.BASE)
        avg = [er.simulate(dates, arr, start, alloc=1.0, **kw, **{**er.BASE, "ma": ma, "short": a, "long": b})[0]
               .pct_change().fillna(0) for ma, (a, b) in grid]
        ea = (1 + pd.concat(avg, axis=1).mean(axis=1)).cumprod()
        g = lambda e: [float(x) for x in er.stat(e)] + [float(er.stat(e, "2015", "2020")[0]), float(er.stat(e, "2021", "2026")[0])]
        a, b = g(eq), g(ea)
        rows.append({"방식": name, "연": a[0], "낙폭": a[1], "샤프": a[2], "앞15-20": a[3], "뒤21-26": a[4], "매매": len(tr),
                     "평균 연": b[0], "평균 낙폭": b[1], "평균 앞": b[3], "평균 뒤": b[4]})
        print(name, "done", flush=True)
    pd.set_option("display.width", 220)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
