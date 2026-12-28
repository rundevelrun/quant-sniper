"""status-hub(텔레그램 중계기)로 봇 상태와 꼭 필요한 알림만 보낸다.

사용법: ~/status-hub/README.md. 프로젝트 이름은 `quant`.
- 상태(정기 보고 한 줄): 5분마다 덮어쓰기, 20분 넘게 끊기면 보고에 '갱신 끊김' 표시
- urgent: 신규 주문 중단(거래 중단 전환), 루프 예외 3회 연속
- info: 체결(매수·매도) — 체결은 드물고 사람이 알아야 하는 결과라 무음 알림으로 보낸다
알림 실패는 봇 동작에 영향을 주지 않는다.
"""
import json
import os
import subprocess

PROJECT = os.getenv("QS_HUB_PROJECT", "quant")
NOTIFY_BIN = os.path.expanduser("~/.local/bin/notify")
STATUS_INTERVAL_SECONDS = 300
STATUS_STALE_MINUTES = 20
LOOP_ERROR_URGENT_COUNT = 3

# 봇 프로세스(__main__)에서만 켠다. 테스트·백테스트에서 import 해도 아무것도 보내지 않는다.
ENABLED = False


def send(args):
    if not ENABLED or not os.path.exists(NOTIFY_BIN):
        return False
    try:
        subprocess.run([NOTIFY_BIN, "--project", PROJECT, *args],
                       check=False, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def _pct(value):
    try:
        return f"{float(value):+.2f}%"
    except (TypeError, ValueError):
        return "-"


def status_line(market_open, positions, context, net_capital, halted, halt_reason=""):
    """정기 보고 한 줄, 항목은 " · "로 나눈다:
    장중 · 인버스 68주 +9.46% · 오늘 +0.59% · TWR -0.47% · 원금 634,039원"""
    parts = ["장중" if market_open else "장외"]
    held = []
    for name, pos in (positions or {}).items():
        buy = float(pos.get("buy_price") or 0)
        last = float(pos.get("last_price") or 0)
        ret = _pct((last / buy - 1) * 100) if buy and last else "-"
        short = str(name).replace("KODEX ", "").replace(" 추세", "")
        held.append(f"{short} {int(pos.get('shares') or 0)}주 {ret}")
    parts.extend(held or ["추세 포지션 없음"])
    parts.append(f"오늘 {_pct(context.get('daily_return_pct'))}")
    parts.append(f"TWR {_pct(context.get('twr_return_pct'))}")
    if net_capital:
        parts.append(f"원금 {float(net_capital):,.0f}원")
    if halted:
        parts.append(f"신규주문 중단({halt_reason or '사유 확인 필요'})")
    return " · ".join(parts)


def status_args(line, state="ok", details=None):
    """정상은 한 줄 그대로, 문제(warn/error)는 README의 JSON 형식으로 state를 함께 보낸다."""
    if state == "ok":
        return ["--status", line, "--stale-after", str(STATUS_STALE_MINUTES)]
    payload = {"status": line, "state": state, "stale_after_minutes": STATUS_STALE_MINUTES}
    if details:
        payload["details"] = details
    return ["--status", json.dumps(payload, ensure_ascii=False)]


def trade_message(trade):
    kind = "매수" if trade.get("type") == "BUY" else "매도"
    shares = int(trade.get("shares") or 0)
    price = trade.get("exit_price") if kind == "매도" else trade.get("entry_price")
    try:
        price_text = f"{float(price):,.0f}원"
    except (TypeError, ValueError):
        price_text = "-"
    msg = f"{kind} 체결: {trade.get('name', '')} {shares}주 @{price_text}"
    if kind == "매도":
        msg += f" ({_pct(trade.get('net_return_pct'))}, {trade.get('reason', '')})"
    return msg


class Reporter:
    """루프 1회마다 observe()를 불러 상태 전환만 골라 알린다."""

    def __init__(self, trade_count, halted=False):
        self.trade_count = trade_count
        self.halted = halted
        self.loop_errors = 0
        self.last_status_at = None  # 첫 루프에서 바로 상태를 올린다

    def observe(self, now_ts, trades, halted, halt_reason, status_fn):
        sent = []
        for trade in (trades or [])[self.trade_count:]:
            sent.append(("info", trade_message(trade)))
        self.trade_count = len(trades or [])
        if halted and not self.halted:
            sent.append(("urgent", f"신규 주문 중단: {halt_reason or '사유 미기록'}. 봇 로그 확인 필요"))
        self.halted = halted
        if self.loop_errors >= LOOP_ERROR_URGENT_COUNT:
            sent.append(("info", "루프 예외 복구됨"))
        self.loop_errors = 0
        for level, msg in sent:
            send(["--level", level, msg])
        if (self.last_status_at is None or sent
                or now_ts - self.last_status_at >= STATUS_INTERVAL_SECONDS):
            line, state = status_fn()
            send(status_args(line, state, {"halt_reason": halt_reason} if halted else None))
            self.last_status_at = now_ts
        return sent

    def loop_error(self, detail):
        self.loop_errors += 1
        if self.loop_errors == LOOP_ERROR_URGENT_COUNT:
            send(status_args(f"루프 예외 반복 · {detail}"[:200], "error",
                             {"consecutive_errors": self.loop_errors})
                 + ["--level", "urgent",
                    f"봇 루프 예외 {LOOP_ERROR_URGENT_COUNT}회 연속: {detail}"[:300]])
            return True
        return False
