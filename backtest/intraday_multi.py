"""장중 여러 번 매매: 전일 대비 +X% 이상이면서 당일 고가를 새로 쓰면 매수, 고점 대비 -T% 또는 손절 -S%면 매도,
재진입 허용, 15:15 강제 청산. 1분봉(약 1년), 비용 왕복 0.13%(ETF)/0.43%(개별주: 세금 0.2%+수수료+슬리피지 추정)."""
import itertools
import os
import sys

import numpy as np
import pandas as pd
from multiprocessing import Pool

C = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "minutes")


def run(m, x, trail, stop, cost):
    """numpy 배열로 하루씩 처리(iterrows 대비 수십 배 빠름)."""
    out = []
    prev_close = None
    t_min = m.index.hour * 60 + m.index.minute
    day = m.index.normalize()
    close, high = m["close"].to_numpy(float), m["high"].to_numpy(float)
    bounds = np.flatnonzero(np.r_[True, day[1:] != day[:-1], True])
    for s0, s1 in zip(bounds[:-1], bounds[1:]):
        sel = np.arange(s0, s1)
        sel = sel[(t_min[sel] >= 541) & (t_min[sel] <= 1159)]
        if len(sel) < 100:
            if len(sel):
                prev_close = close[sel[-1]]
            continue
        if prev_close is None:
            prev_close = close[sel[-1]]
            continue
        hi, pos, peak = high[sel[0]], None, 0.0
        for j in sel:
            px, tm = close[j], t_min[j]
            if pos is None:
                if tm < 900 and px / prev_close - 1 >= x and px >= hi:
                    pos, peak = px, px
            else:
                peak = max(peak, px)
                if px <= peak * (1 - trail) or px <= pos * (1 - stop) or tm >= 915:
                    out.append(px / pos - 1 - cost)
                    pos = None
            hi = max(hi, high[j])
        if pos is not None:
            out.append(close[sel[-1]] / pos - 1 - cost)
        prev_close = close[sel[-1]]
    return pd.Series(out, dtype=float)


def job(args):
    code, nm, cost = args
    m = pd.read_csv(os.path.join(C, f"{code}.csv"), parse_dates=["time"]).set_index("time").sort_index()
    rows = []
    for x, trail, stop in itertools.product((0.01, 0.02, 0.03), (0.01, 0.02), (0.01, 0.02)):
        r = run(m, x, trail, stop, cost)
        if len(r):
            rows.append({"종목": nm, "조건": f"+{x*100:.0f}% 신고가·고점-{trail*100:.0f}%·손절-{stop*100:.0f}%",
                         "거래": len(r), "평균(비용후)%": round(r.mean() * 100, 3), "승률%": round((r > 0).mean() * 100),
                         "합계%": round(r.sum() * 100, 1)})
    return rows


def main():
    syms = {"229200": ("코스닥150 ETF", 0.0013), "069500": ("KODEX 200", 0.0013)}
    big = [s.strip() for s in open(os.path.join(C, "symbols.txt")) if s.strip()][71:101]  # 상위 대형주 일부
    jobs = [(c, nm, cost) for c, (nm, cost) in syms.items()] + [(c, c, 0.0043) for c in big[:15]]
    jobs = [j for j in jobs if os.path.exists(os.path.join(C, f"{j[0]}.csv"))]
    with Pool(min(8, len(jobs))) as pool:
        rows = [r for rs in pool.map(job, jobs) for r in rs]
    df = pd.DataFrame(rows)
    pd.set_option("display.width", 200)
    etf = df[df["종목"].isin(["코스닥150 ETF", "KODEX 200"])]
    print(etf.sort_values("평균(비용후)%", ascending=False).to_string(index=False))
    stk = df[~df["종목"].isin(["코스닥150 ETF", "KODEX 200"])]
    print("\n[개별 대형주 15종목] 조건별 평균:")
    print(stk.groupby("조건")[["거래", "평균(비용후)%", "승률%"]].mean().round(3).sort_values("평균(비용후)%", ascending=False).to_string())


if __name__ == "__main__":
    main()
