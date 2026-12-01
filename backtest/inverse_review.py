"""추세전환에서 인버스 처리 방식 비교: 그대로 / 15% 상한 / 제외 / 급락 필터(인버스만·전체)."""
import itertools
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import etf_robustness as er  # noqa: E402
from config import ETF_ROTATION_ASSETS  # noqa: E402

INV = "114800"


def main():
    dates, arr, si = er.prepare()
    grid = list(itertools.product([40, 60, 90, 120], [(40, 80), (60, 120), (90, 180), (20, 120), (120, 240)]))
    no_inv = [c for c in ETF_ROTATION_ASSETS if c != INV]
    cap = lambda c, i: 15 / 40 if c == INV else 1.0
    variants = {
        "인버스 40% (상한 없음)": {},
        "인버스 15% 상한 (현재)": {"size_fn": cap},
        "인버스 제외": {"assets": no_inv},
        "15% + 인버스 급락 필터 -8%": {"size_fn": cap, "pullback": 0.08, "pullback_assets": {INV}},
        "15% + 인버스 급락 필터 -5%": {"size_fn": cap, "pullback": 0.05, "pullback_assets": {INV}},
        "15% + 전 종목 급락 필터 -8%": {"size_fn": cap, "pullback": 0.08},
    }
    rows = []
    for name, kw in variants.items():
        eq, tr = er.simulate(dates, arr, si, alloc=1.0, cash_rate=0.03, **kw, **er.BASE)
        avg = [er.simulate(dates, arr, si, alloc=1.0, cash_rate=0.03, **kw,
                           **{**er.BASE, "ma": ma, "short": a, "long": b})[0].pct_change().fillna(0) for ma, (a, b) in grid]
        ea = (1 + pd.concat(avg, axis=1).mean(axis=1)).cumprod()
        f = lambda e: [float(x) for x in er.stat(e)] + [float(er.stat(e, "2017", "2021")[0]), float(er.stat(e, "2022", "2026")[0])]
        a, b = f(eq), f(ea)
        rows.append({"방식": name, "연(현재설정)": a[0], "낙폭": a[1], "앞": a[3], "뒤": a[4], "매매": len(tr),
                     "연(20개평균)": b[0], "낙폭(평균)": b[1], "앞(평균)": b[3], "뒤(평균)": b[4]})
        print(name, "done", flush=True)
    pd.set_option("display.width", 220)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
