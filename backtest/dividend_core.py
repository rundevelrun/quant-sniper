"""배당 비중을 높인 코어 자산배분 비교(원화 기준, 월 1회 리밸런싱, 분배금 재투자 총수익).

프록시(야후): 국내 고배당 161510.KS, 미국 배당 SCHD×원달러(환노출), 나스닥 QQQ×원달러,
국고채10년 148070.KS, 금 GC=F(환헤지 근사: 달러 가격 그대로), 달러 원달러 환율(이자 미반영).
분배금 수익률 = 총수익(수정주가) - 가격 수익. 세금 미반영(ISA 비과세 가정에 가까움).
"""
import datetime
import json
import os

import numpy as np
import pandas as pd

C = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "yahoo")


def load(name):
    d = json.load(open(os.path.join(C, f"{name}.json")))["chart"]["result"][0]
    idx = pd.to_datetime([datetime.date.fromtimestamp(t) for t in d["timestamp"]])
    q = d["indicators"]
    s = pd.DataFrame({"close": q["quote"][0]["close"], "adj": q["adjclose"][0]["adjclose"]}, index=idx)
    return s[~s.index.duplicated()].dropna()


def main():
    fx = load("KRW_X")["close"]
    raw = {"KRDIV": load("kr_hidiv"), "USDIV": load("SCHD"), "NQ": load("QQQ"), "BOND": load("148070.KS"),
           "GOLD": load("GC_F"), "USD": None}
    idx = raw["KRDIV"].index.intersection(raw["USDIV"].index)
    idx = idx[idx >= "2013-01-01"]
    fxr = fx.reindex(idx).ffill()
    tr, pr = {}, {}
    for k, s in raw.items():
        if k == "USD":
            tr[k] = pr[k] = fxr.pct_change()
            continue
        s = s.reindex(idx).ffill()
        conv = fxr if k in ("USDIV", "NQ") else 1.0
        tr[k] = (s["adj"] * conv).pct_change()
        pr[k] = (s["close"] * conv).pct_change()
    TR, PR = pd.DataFrame(tr).fillna(0), pd.DataFrame(pr).fillna(0)
    INC = (TR - PR).clip(lower=0)  # 분배금 수익률(일별)

    mixes = {
        "현재 (배당 15%)": {"KRDIV": .075, "USDIV": .075, "NQ": .15, "BOND": .40, "GOLD": .15, "USD": .15},
        "배당 30% (나스닥→배당)": {"KRDIV": .15, "USDIV": .15, "NQ": 0, "BOND": .40, "GOLD": .15, "USD": .15},
        "배당 45%": {"KRDIV": .225, "USDIV": .225, "NQ": 0, "BOND": .25, "GOLD": .15, "USD": .15},
        "배당 60%": {"KRDIV": .30, "USDIV": .30, "NQ": 0, "BOND": .25, "GOLD": .075, "USD": .075},
        "배당 100% (국내50·미국50)": {"KRDIV": .5, "USDIV": .5},
        "미국 배당 100%": {"USDIV": 1.0},
        "국내 고배당 100%": {"KRDIV": 1.0},
        "나스닥 100% (참고)": {"NQ": 1.0},
    }
    months = pd.Series(idx, index=idx).groupby([idx.year, idx.month]).first().values
    rows = []
    for name, w in mixes.items():
        w = pd.Series(w).reindex(TR.columns).fillna(0)
        hold, val, eq, inc = w.copy(), 1.0, [], []
        for d in idx:
            inc.append(float((hold * INC.loc[d]).sum() / hold.sum()))
            hold = hold * (1 + TR.loc[d])
            val = hold.sum()
            if d in months:
                hold = w * val
            eq.append(val)
        eq = pd.Series(eq, index=idx)
        inc = pd.Series(inc, index=idx)
        yrs = (idx[-1] - idx[0]).days / 365.25
        cagr = eq.iloc[-1] ** (1 / yrs) - 1
        yearly_inc = inc.groupby(idx.year).sum()
        y = eq.resample("YE").last().pct_change()
        rows.append({"구성": name, "총수익 연": round(cagr * 100, 1),
                     "최대 낙폭": round((eq / eq.cummax() - 1).min() * 100, 1),
                     "분배율(최근 3년 평균)": round(yearly_inc.loc[2023:2025].mean() * 100, 2),
                     "1억 → 지금": round(eq.iloc[-1], 2),
                     "지금 연 배당금(만원)": round(eq.iloc[-1] * yearly_inc.loc[2023:2025].mean() * 1e4, 0),
                     "최악의 해": round(y.min() * 100, 1)})
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 220)
    print(f"기간 {idx[0].date()} ~ {idx[-1].date()}")
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
