"""시장 급반등 '계기'의 숫자 흔적으로 인버스를 피하면 나아지는지.

전일 확정 데이터로 판단해 조건이 켜진 날부터 N일 동안 인버스를 후보·보유에서 제외(→ 매도).
A: KODEX 200 하루 상승률 ≥ x%   B: 2일 누적 ≥ x%   C: 코스피 외국인 하루 순매수가 최근 1년 상위 q 이상
인버스 15% 상한·대기자금 연 3% 적용. 판정: 두 기간 모두 개선 + 주변값에서도 유지.
"""
import itertools
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import etf_robustness as er  # noqa: E402

INV = "114800"


def main():
    dates, arr, si = er.prepare()
    k = pd.Series(arr["069500"]["Close"], index=dates).ffill()
    r1, r2 = k.pct_change(), k.pct_change(2)
    f = pd.read_csv(os.path.join(er.CACHE, "flows", "investor_KOSPI.csv"), dtype={"date": str}).drop_duplicates("date")
    f.index = pd.to_datetime(f["date"])
    fn = f["foreign"].reindex(dates)
    cap = lambda c, i: 15 / 40 if c == INV else 1.0
    grid = list(itertools.product([40, 60, 90, 120], [(40, 80), (60, 120), (90, 180), (20, 120), (120, 240)]))

    def block(trig, hold):
        t = trig.fillna(False).values
        blocked = [False] * len(t)
        last = -10**9
        for i in range(len(t)):
            if i > 0 and t[i - 1]:          # 전일 확정 신호
                last = i
            blocked[i] = i - last < hold
        return lambda c, i: not (c == INV and blocked[i])

    variants = {"현재": None}
    for x, h in itertools.product((0.02, 0.03, 0.04), (5, 10, 20)):
        variants[f"A 하루 +{x*100:.0f}%·{h}일"] = block(r1 >= x, h)
    for x, h in itertools.product((0.04, 0.06), (5, 10, 20)):
        variants[f"B 2일 +{x*100:.0f}%·{h}일"] = block(r2 >= x, h)
    for q, h in itertools.product((0.95, 0.98), (5, 10, 20)):
        thr = fn.rolling(250, min_periods=120).quantile(q)
        variants[f"C 외국인 상위{(1-q)*100:.0f}%·{h}일"] = block(fn >= thr, h)
    rows = []
    for name, fnc in variants.items():
        kw = {"size_fn": cap, "cash_rate": 0.03, "elig_fn": fnc}
        eq, tr = er.simulate(dates, arr, si, alloc=1.0, **kw, **er.BASE)
        avg = [er.simulate(dates, arr, si, alloc=1.0, **kw, **{**er.BASE, "ma": ma, "short": a, "long": b})[0]
               .pct_change().fillna(0) for ma, (a, b) in grid]
        ea = (1 + pd.concat(avg, axis=1).mean(axis=1)).cumprod()
        g = lambda e: [float(v) for v in er.stat(e)] + [float(er.stat(e, "2017", "2021")[0]), float(er.stat(e, "2022", "2026")[0])]
        a, b = g(eq), g(ea)
        rows.append({"방식": name, "연": a[0], "낙폭": a[1], "앞": a[3], "뒤": a[4], "매매": len(tr),
                     "평균 연": b[0], "평균 낙폭": b[1], "평균 앞": b[3], "평균 뒤": b[4]})
    out = pd.DataFrame(rows)
    base = out.iloc[0]
    out["통과"] = (out["앞"] > base["앞"]) & (out["뒤"] > base["뒤"]) & (out["평균 앞"] > base["평균 앞"]) & (out["평균 뒤"] > base["평균 뒤"])
    pd.set_option("display.width", 230)
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
