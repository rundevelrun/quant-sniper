"""추세전환 손절 사후 분석: 손절 빈도·개장 갭 손절 비율·손절 뒤 가격 흐름·손절 폭별 성과."""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import etf_robustness as er  # noqa: E402
from config import ETF_ROTATION_ASSETS  # noqa: E402


def main():
    dates, arr, si = er.prepare()
    log = []
    er.simulate(dates, arr, si, alloc=1.0, log=log, **er.BASE)
    df = pd.DataFrame(log)
    df["ret"] = df.exit / df.entry - 1
    df["name"] = df.code.map(ETF_ROTATION_ASSETS)
    df["days"] = df.exit_i - df.entry_i
    for h in (1, 5, 20):
        df[f"after{h}"] = [arr[c]["Close"][min(i + h, len(dates) - 1)] / x - 1 for c, i, x in zip(df.code, df.exit_i, df.exit)]
    stops = df[df.reason != "switch"]
    print(f"전체 청산 {len(df)}회, 손절 {len(stops)}회({len(stops)/len(df)*100:.0f}%), 개장 갭 손절 {int((df.reason=='gap_stop').sum())}회")
    print("손절 평균 손실 %.2f%% (일반 %.2f%%, 갭 %.2f%%)" % (
        stops.ret.mean() * 100, df[df.reason == 'stop'].ret.mean() * 100, df[df.reason == 'gap_stop'].ret.mean() * 100))
    print("손절 뒤 해당 ETF 수익(손절가 대비) 1일/5일/20일 평균: %.2f%% / %.2f%% / %.2f%%" % tuple(stops[f"after{h}"].mean() * 100 for h in (1, 5, 20)))
    print("손절 뒤 20일 더 내려간 비율(손절이 맞았던 비율): %.0f%%" % ((stops.after20 < 0).mean() * 100))
    print("\n[종목별 손절]")
    g = stops.groupby("name").agg(횟수=("ret", "size"), 평균손실=("ret", "mean"), 갭=("reason", lambda x: (x == "gap_stop").sum()),
                                   손절후20일=("after20", "mean"), 보유일=("days", "median"))
    g["평균손실"] = (g["평균손실"] * 100).round(2)
    g["손절후20일"] = (g["손절후20일"] * 100).round(2)
    print(g.sort_values("횟수", ascending=False).to_string())
    inv = df[df.code == "114800"]
    print(f"\n[인버스] 진입 {len(inv)}회, 손절 {int((inv.reason!='switch').sum())}회, 평균 수익 {inv.ret.mean()*100:.2f}%, 승률 {(inv.ret>0).mean()*100:.0f}%")
    print("\n[손절 폭별 성과: 연수익, 낙폭, 샤프] 전체 / 앞 2017–21 / 뒤 2022–26")
    for st in (0.03, 0.05, 0.07, 0.10, None):
        eq, tr = er.simulate(dates, arr, si, alloc=1.0, **{**er.BASE, "stop": st})
        print(f"  손절 {st}: {er.stat(eq)} / {er.stat(eq,'2017','2021')} / {er.stat(eq,'2022','2026')} 매매 {len(tr)}")
    df.to_csv(os.path.join(er.CACHE, "stop_review.csv"), index=False)


if __name__ == "__main__":
    main()
