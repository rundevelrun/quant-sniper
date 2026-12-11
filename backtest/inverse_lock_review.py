"""인버스 수익 보호 손절선 비교(12/11 요청): 현재(재해 손절만) vs +X% 도달 후 보호선."""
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
    inv = {INV}
    variants = {
        "현재: 보호 없음": {},
        "+4% 후 손절선 +1%": {"lock": (0.04, 0.01), "lock_assets": inv},
        "+4% 후 손절선 본전": {"lock": (0.04, 0.0), "lock_assets": inv},
        "+6% 후 손절선 +2%": {"lock": (0.06, 0.02), "lock_assets": inv},
        "+4% 후 고점 -4% 추적": {"lock": (0.04, 0.01, 0.04), "lock_assets": inv},
        "+4% 후 고점 -6% 추적": {"lock": (0.04, 0.01, 0.06), "lock_assets": inv},
        "(참고) 전 종목 +4%→+1%": {"lock": (0.04, 0.01)},
    }
    rows = []
    for name, kw in variants.items():
        log = []
        eq, tr = er.simulate(dates, arr, si, alloc=1.0, cash_rate=0.03, size_fn=cap, log=log, **kw, **er.BASE)
        inv_tr = [t for t in log if t["code"] == INV]
        inv_ret = [t["exit"] / t["entry"] - 1 for t in inv_tr]
        avg = [er.simulate(dates, arr, si, alloc=1.0, cash_rate=0.03, size_fn=cap, **kw,
                           **{**er.BASE, "ma": ma, "short": a, "long": b})[0].pct_change().fillna(0)
               for ma, (a, b) in grid]
        ea = (1 + pd.concat(avg, axis=1).mean(axis=1)).cumprod()
        a, b = er.stat(eq), er.stat(ea)
        rows.append({"방식": name, "연%": a[0], "낙폭%": a[1], "샤프": a[2],
                     "앞(17-21)": er.stat(eq, "2017", "2021")[0], "뒤(22-26)": er.stat(eq, "2022", "2026")[0],
                     "인버스매매": len(inv_tr), "인버스평균%": round(sum(inv_ret) / max(1, len(inv_ret)) * 100, 2),
                     "연%(20설정평균)": b[0], "낙폭%(평균)": b[1]})
        print(name, "done", flush=True)
    pd.set_option("display.width", 250)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
