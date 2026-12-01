"""장기 추세(현행)에 단기 확인 조건을 더하면 나아지는지: N일 수익률>0일 때만 후보·보유.

변형: 전 종목/인버스만, N=5·10·20일. 모멘텀 가중에 1개월 추가(1/3/6개월)도 비교. 인버스 15% 상한 적용.
"""
import itertools
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import etf_robustness as er  # noqa: E402

INV = "114800"


def main():
    dates, arr, si = er.prepare()
    closes = {c: pd.Series(a["Close"], index=dates).ffill().values for c, a in arr.items()}
    cap = lambda c, i: 15 / 40 if c == INV else 1.0
    grid = list(itertools.product([40, 60, 90, 120], [(40, 80), (60, 120), (90, 180), (20, 120), (120, 240)]))

    def confirm(n, only_inv):
        def ok(c, i):
            if only_inv and c != INV:
                return True
            cl = closes[c]
            return i - 1 - n >= 0 and cl[i - 1] > cl[i - 1 - n]
        return ok
    variants = {"현재": None}
    for n in tuple(int(x) for x in os.environ.get("NS", "5,10,20").split(",")):
        if not os.environ.get("INV_ONLY"):
            variants[f"전 종목 {n}일 수익>0"] = confirm(n, False)
        variants[f"인버스만 {n}일 수익>0"] = confirm(n, True)
    rows = []
    for name, fn in variants.items():
        kw = {"size_fn": cap, "cash_rate": 0.03, "elig_fn": fn}
        eq, tr = er.simulate(dates, arr, si, alloc=1.0, **kw, **er.BASE)
        avg = [er.simulate(dates, arr, si, alloc=1.0, **kw, **{**er.BASE, "ma": ma, "short": a, "long": b})[0]
               .pct_change().fillna(0) for ma, (a, b) in grid]
        ea = (1 + pd.concat(avg, axis=1).mean(axis=1)).cumprod()
        g = lambda e: [float(x) for x in er.stat(e)] + [float(er.stat(e, "2017", "2021")[0]), float(er.stat(e, "2022", "2026")[0])]
        a, b = g(eq), g(ea)
        rows.append({"방식": name, "연": a[0], "낙폭": a[1], "앞": a[3], "뒤": a[4], "매매": len(tr),
                     "평균 연": b[0], "평균 낙폭": b[1], "평균 앞": b[3], "평균 뒤": b[4]})
        print(name, "done", flush=True)
    pd.set_option("display.width", 220)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
