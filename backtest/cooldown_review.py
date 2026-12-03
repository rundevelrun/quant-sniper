"""손절 후 같은 자산 재진입 쉬기(cooldown) 기간 비교: 0/1/3/5/10/20거래일."""
import itertools
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import etf_robustness as er  # noqa: E402

INV = "114800"


def main():
    dates, arr, si = er.prepare()
    grid = list(itertools.product([40, 60, 90, 120], [(40, 80), (60, 120), (90, 180), (20, 120), (120, 240)]))
    cap = lambda c, i: 15 / 40 if c == INV else 1.0
    rows = []
    for cd in (0, 1, 3, 5, 10, 20):
        kw = {"size_fn": cap, "cooldown": cd}
        eq, tr = er.simulate(dates, arr, si, alloc=1.0, cash_rate=0.03, **kw, **er.BASE)
        avg = [er.simulate(dates, arr, si, alloc=1.0, cash_rate=0.03, **kw,
                           **{**er.BASE, "ma": ma, "short": a, "long": b})[0].pct_change().fillna(0) for ma, (a, b) in grid]
        ea = (1 + pd.concat(avg, axis=1).mean(axis=1)).cumprod()
        f = lambda e: [float(x) for x in er.stat(e)] + [float(er.stat(e, "2017", "2021")[0]), float(er.stat(e, "2022", "2026")[0])]
        a, b = f(eq), f(ea)
        rows.append({"쉬기(거래일)": cd, "연(현재)": a[0], "낙폭": a[1], "앞": a[3], "뒤": a[4], "매매": len(tr),
                     "연(20평균)": b[0], "낙폭(평균)": b[1], "앞(평균)": b[3], "뒤(평균)": b[4]})
    pd.set_option("display.width", 220)
    print(pd.DataFrame(rows).round(4).to_string(index=False))


if __name__ == "__main__":
    main()
