#!/usr/bin/env python3
"""평일 장전(08:40)·장마감(15:40) 숫자 요약을 status-hub(info)로 보낸다. Claude 없이 systemd 타이머로 실행.

    python3 tools/daily_brief.py premarket|close [--print]

숫자만 모은다. 해석(시가 예상·대응)이 필요하면 사용자가 Claude를 부른다.
"""
import datetime
import json
import os
import subprocess
import sys
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOTIFY = "/home/niphyang/.local/bin/notify"
UA = {"User-Agent": "Mozilla/5.0"}


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def _load(name, default=None):
    try:
        with open(os.path.join(BASE, name), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {} if default is None else default


def pct(v):
    try:
        return f"{float(v):+.2f}%"
    except (TypeError, ValueError):
        return "-"


def yahoo_change(symbol):
    """마지막 가격과 전일 종가 대비 등락률. range=1d의 chartPreviousClose가 직전 거래일 종가다."""
    meta = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1d&interval=1d")[
        "chart"]["result"][0]["meta"]
    price, prev = float(meta["regularMarketPrice"]), float(meta["chartPreviousClose"])
    return price, (price / prev - 1) * 100


def naver_index(code):
    d = _get(f"https://polling.finance.naver.com/api/realtime/domestic/index/{code}")["datas"][0]
    return d["closePrice"], float(d["fluctuationsRatio"]), str(d.get("localTradedAt", ""))[:10]


def position_lines(positions, rotation):
    lines = []
    for name, p in (positions or {}).items():
        buy, last = float(p.get("buy_price") or 0), float(p.get("last_price") or 0)
        ret = pct((last / buy - 1) * 100) if buy and last else "-"
        line = f"{name} {int(p.get('shares') or 0)}주 {ret} (현재 {last:,.0f}"
        if buy:
            line += f" · 손절 {buy * (1 - float(p.get('stop_loss_pct') or 0.05)):,.0f}"
        ma = rotation.get("ma") if rotation.get("target_code") == p.get("code") else None
        if ma:
            line += f" · 추세선 {float(ma) * 1.01:,.0f}"
        lines.append(line + ")")
    return lines or ["추세 포지션 없음"]


def premarket():
    rows = []
    for label, sym in (("S&P500", "^GSPC"), ("나스닥", "^IXIC"), ("반도체(SOX)", "^SOX"),
                       ("VIX", "^VIX"), ("S&P 선물", "ES=F"), ("나스닥 선물", "NQ=F"), ("원/달러", "KRW=X")):
        try:
            price, chg = yahoo_change(sym)
            val = f"{price:,.1f}" if sym in ("^VIX", "KRW=X") else ""
            rows.append(f"{label} {pct(chg)}" + (f" ({val})" if val else ""))
        except Exception:
            rows.append(f"{label} 조회 실패")
    rotation = _load("dashboard_state.json").get("etf_rotation", {})
    out = ["장전 점검 (숫자만)", " · ".join(rows[:4]), " · ".join(rows[4:])]
    out += position_lines(_load("positions.json"), rotation)
    return "\n".join(out)


def close(today=None):
    today = today or datetime.date.today().isoformat()
    k200, kchg, traded = naver_index("KPI200")
    if traded and traded != today:
        return None  # 휴장일
    _, kospi_chg, _ = naver_index("KOSPI")
    risk = _load("risk_state.json")
    dash = _load("dashboard_state.json")
    rotation = dash.get("etf_rotation", {})
    trades = [t for t in _load("trades.json", []) if str(t.get("timestamp", "")).startswith(today)]
    out = [f"장 마감 요약 {today[5:].replace('-', '/')}",
           f"코스피200 {k200} ({pct(kchg)}) · 코스피 {pct(kospi_chg)}",
           " · ".join([f"계좌 오늘 {pct(risk.get('daily_return_pct'))}",
                       f"TWR {pct(risk.get('twr_return_pct'))}",
                       f"누적 {pct(risk.get('cumulative_return_pct'))}",
                       f"고점 대비 {pct(-abs(float(risk.get('account_drawdown_pct') or 0)))}",
                       f"원금 {float(risk.get('total_net_capital') or 0):,.0f}원"])]
    out += position_lines(_load("positions.json"), rotation)
    if rotation.get("target_name"):
        out.append(f"추세전환 목표: {rotation['target_name']} (점수 {float(rotation.get('score_pct') or 0):+.1f})")
    out.append("매매: " + (", ".join(
        f"{'매수' if t.get('type') == 'BUY' else '매도'} {t.get('name')} {t.get('shares')}주" for t in trades)
        if trades else "없음"))
    return "\n".join(out)


def main(argv):
    kind = argv[1] if len(argv) > 1 else ""
    if kind not in ("premarket", "close"):
        print(__doc__)
        return 2
    msg = premarket() if kind == "premarket" else close()
    if msg is None:
        print("휴장일 - 보내지 않음")
        return 0
    if "--print" in argv:
        print(msg)
        return 0
    subprocess.run([NOTIFY, "--project", "quant", "--level", "info", "-"],
                   input=msg, text=True, check=False, timeout=10)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
