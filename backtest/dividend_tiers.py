"""시드 구간별 배당 비중 후보를 계좌 전체(코어+추세전환+대기자금) 기준으로 비교한다.

- 코어 자산·분배금 프록시는 dividend_core.py와 같다(야후, 원화 환산, 세금 미반영).
- 추세전환은 etf_robustness 현재 설정(BASE) 결과를 쓴다.
- 대기자금은 연 2.5%(CD금리 ETF 근사). 매일 목표 비중 유지 근사.
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dividend_core as dc  # noqa: E402
import etf_robustness as er  # noqa: E402

CASH_YIELD = 0.025

# 계좌 대비 비중(%). DIV는 국내 고배당·미국 배당 반반.
MIXES = {
    "지금 (배당 7.5)": dict(DIV=7.5, NQ=7.5, BOND=20, GOLD=7.5, USD=7.5, TREND=40, CASH=10),
    "배당 15 (나스닥→배당)": dict(DIV=15, NQ=0, BOND=20, GOLD=7.5, USD=7.5, TREND=40, CASH=10),
    "배당 25 (추세 30)": dict(DIV=25, BOND=20, GOLD=7.5, USD=7.5, TREND=30, CASH=10),
    "배당 35 (추세 20)": dict(DIV=35, BOND=20, GOLD=7.5, USD=7.5, TREND=20, CASH=10),
    "배당 50 (추세 10)": dict(DIV=50, BOND=20, GOLD=7.5, USD=7.5, TREND=10, CASH=5),
    "배당 70 (추세 0)": dict(DIV=70, BOND=15, GOLD=5, USD=5, CASH=5),
}


def core_returns():
    fx = dc.load("KRW_X")["close"]
    raw = {"KRDIV": dc.load("kr_hidiv"), "USDIV": dc.load("SCHD"), "NQ": dc.load("QQQ"),
           "BOND": dc.load("148070.KS"), "GOLD": dc.load("GC_F")}
    idx = raw["KRDIV"].index.intersection(raw["USDIV"].index)
    fxr = fx.reindex(idx).ffill()
    tr, pr = {"USD": fxr.pct_change()}, {"USD": fxr.pct_change()}
    for k, s in raw.items():
        s = s.reindex(idx).ffill()
        conv = fxr if k in ("USDIV", "NQ") else 1.0
        tr[k] = (s["adj"] * conv).pct_change()
        pr[k] = (s["close"] * conv).pct_change()
    TR, PR = pd.DataFrame(tr).fillna(0), pd.DataFrame(pr).fillna(0)
    return TR, (TR - PR).clip(lower=0)


def main():
    TR, INC = core_returns()
    dates, arr, si = er.prepare()
    trend_eq, _ = er.simulate(dates, arr, si, alloc=1.0, **er.BASE)
    trend = trend_eq.pct_change().fillna(0)
    idx = TR.index.intersection(trend.index)
    TR, INC, trend = TR.loc[idx], INC.loc[idx], trend.loc[idx]
    TR["DIV"] = (TR["KRDIV"] + TR["USDIV"]) / 2
    INC["DIV"] = (INC["KRDIV"] + INC["USDIV"]) / 2
    TR["TREND"], TR["CASH"] = trend, CASH_YIELD / 252
    INC["TREND"], INC["CASH"] = 0.0, CASH_YIELD / 252

    rows = []
    for name, w in MIXES.items():
        w = pd.Series(w, dtype=float).reindex(TR.columns).fillna(0) / 100
        r = (TR * w).sum(axis=1)
        inc = (INC * w).sum(axis=1)
        eq = (1 + r).cumprod()
        yrs = len(r) / 252
        ye = eq.resample("YE").last()
        yr = ye.pct_change()
        yr.iloc[0] = ye.iloc[0] - 1
        income = inc.groupby(idx.year).sum().loc[2023:2025].mean()
        rows.append({
            "구성": name,
            "연수익": round((eq.iloc[-1] ** (1 / yrs) - 1) * 100, 1),
            "최대낙폭": round((eq / eq.cummax() - 1).min() * 100, 1),
            "최악의해": round(yr.min() * 100, 1),
            "분배율": round(income * 100, 2),
            "1억당 월배당(만원)": round(income * 1e4 / 12, 0),
            "22년": round(yr.get(pd.Timestamp("2022-12-31"), np.nan) * 100, 1),
        })
    print(f"기간 {idx[0].date()} ~ {idx[-1].date()} (계좌 전체, 세금 미반영)")
    pd.set_option("display.width", 220)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
