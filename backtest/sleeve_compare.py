"""계좌 전체 비교: 현재(코어50·추세40·대기10) vs 추가 전략 ①나스닥 2배+200일선 ②KODEX200+외국인 순매수+60일선.

코어: 올웨더형 근사(combo_allocation과 동일). 추세전환: 현행 설정·인버스 15% 상한·미투입 현금 연 3%.
① 국내 상장 나스닥100 2배(환노출) 근사 = QLD(수정주가) × 원/달러, 전일 종가 > 200일선이면 보유, 아니면 연 3%.
② KODEX 200: 전일까지 외국인 5일 순매수 > 0 이고 전일 종가 > 60일선×1.01이면 보유, 아니면 연 3%.
비용: 진입·청산 편도 0.065%. 세금·분배금·레버리지 교육/예탁금 조건 미반영. 매일 비중 유지 근사.
"""
import itertools
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import combo_allocation as ca  # noqa: E402
import etf_robustness as er  # noqa: E402
import static_allocation as sa  # noqa: E402

C = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
INV, CASH, ONE = "114800", 0.03 / 252, 0.00065


def yahoo(name, field="adjclose"):
    j = json.load(open(os.path.join(C, "yahoo", f"{name}.json")))["chart"]["result"][0]
    q = j["indicators"]["adjclose"][0]["adjclose"] if field == "adjclose" else j["indicators"]["quote"][0][field]
    s = pd.Series(q, index=pd.to_datetime(j["timestamp"], unit="s").normalize())
    return s[~s.index.duplicated()].dropna()


def timed(price, hold):
    r = price.pct_change().fillna(0)
    hold = hold.astype(bool)
    sw = hold != hold.shift(1, fill_value=False)
    return r.where(hold, CASH) - sw * ONE


def main():
    dates, arr, si = er.prepare()
    idx = dates[si:]
    cap = lambda c, i: 15 / 40 if c == INV else 1.0
    rot = er.simulate(dates, arr, si, alloc=1.0, size_fn=cap, cash_rate=0.03, **er.BASE)[0].pct_change().fillna(0)
    grid = list(itertools.product([40, 60, 90, 120], [(40, 80), (60, 120), (90, 180), (20, 120), (120, 240)]))
    rot_avg = pd.concat([er.simulate(dates, arr, si, alloc=1.0, size_fn=cap, cash_rate=0.03,
                                     **{**er.BASE, "ma": ma, "short": a, "long": b})[0].pct_change().fillna(0)
                         for ma, (a, b) in grid], axis=1).mean(axis=1)
    data = sa.load_prices([sa.K, sa.NQ, sa.SP, sa.B3, sa.B10, sa.GOLD, sa.USD], "2014-01-01", sa.CACHE)
    close = pd.DataFrame({c: d["Close"] for c, d in data.items()}).ffill()
    core = sa.simulate(close, sa.PORTFOLIOS["올웨더형(주식30·채권40·금15·달러15)"], idx[0]).pct_change().fillna(0).reindex(idx).fillna(0)

    fx = yahoo("KRW_X", "close")
    qld = yahoo("lev_QLD")
    lev_px = (qld * fx.reindex(qld.index).ffill()).dropna()
    lev_hold = (qld > qld.rolling(200).mean()).shift(1, fill_value=False)
    lev = timed(lev_px, lev_hold.reindex(lev_px.index).fillna(False)).reindex(idx).fillna(CASH)

    k = pd.read_csv(os.path.join(C, "069500.csv"), index_col=0, parse_dates=True)["Close"]
    f = pd.read_csv(os.path.join(C, "flows", "investor_KOSPI.csv"), dtype={"date": str}).drop_duplicates("date")
    f.index = pd.to_datetime(f["date"])
    fn5 = f["foreign"].reindex(k.index).fillna(0).rolling(5).sum()
    fh = ((fn5 > 0) & (k > k.rolling(60).mean() * 1.01)).shift(1, fill_value=False)
    frg = timed(k, fh).reindex(idx).fillna(CASH)

    mixes = [("현재: 코어50·추세40·대기10", .5, .4, 0, 0), ("①A 코어50·추세30·레버20", .5, .3, .2, 0),
             ("①B 코어45·추세35·레버20", .45, .35, .2, 0), ("①C 코어40·추세40·레버20", .4, .4, .2, 0),
             ("②A 코어50·추세30·외국인20", .5, .3, 0, .2), ("②B 코어45·추세35·외국인20", .45, .35, 0, .2),
             ("②C 코어40·추세40·외국인20", .4, .4, 0, .2), ("①+② 코어40·추세30·레버15·외국인15", .4, .3, .15, .15)]
    rows = []
    for name, wc, wr, wl, wf in mixes:
        park = 1 - wc - wr - wl - wf
        for tn, tr in (("현재설정", rot), ("20개평균", rot_avg)):
            r = wc * core + wr * tr + wl * lev + wf * frg + park * CASH
            m = ca.metrics(r)
            rows.append({"구성": name, "추세": tn, "연": m["연수익"], "낙폭": m["낙폭"], "샤프": m["샤프"],
                         "앞17-21": m["앞"], "뒤22-26": m["뒤"], "최악의 해": m["최악의 해"], "최고의 해": m["최고의 해"]})
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 230)
    for tn in ("현재설정", "20개평균"):
        print(f"\n[추세전환 {tn}]")
        print(out[out["추세"] == tn].drop(columns="추세").to_string(index=False))
    for nm, s in (("① 레버 단독", lev), ("② 외국인 단독", frg), ("추세전환 단독", rot)):
        print(nm, ca.metrics(s), "보유비율", round(float((s != CASH).mean()) * 100))
    print("월간 상관 추세전환-①", round(rot.resample("ME").sum().corr(lev.resample("ME").sum()), 2),
          "추세전환-②", round(rot.resample("ME").sum().corr(frg.resample("ME").sum()), 2))
    print("기간", idx[0].date(), "~", idx[-1].date())


if __name__ == "__main__":
    main()
