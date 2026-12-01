"""Claude 재량 개입 지시(사용자 승인 후 실행).

지시 파일 ai_orders.json(로컬 전용)에 승인된 지시를 넣으면 봇이 장중에 한 번씩 처리한다.
직접 수동 매매하면 장부가 어긋나므로, 모든 개입은 이 경로로만 실행한다.

지시 형식(dict):
  id            고유 문자열
  action        "buy" | "sell" | "pause_rotation"
  code, name    종목 코드·이름 (buy/sell)
  alloc_pct     buy: 계좌 대비 목표 비중(0~AI_MAX_ALLOC_PCT)
  shares        sell: 매도 수량(생략 또는 "all"이면 전량)
  stop_loss_pct buy: 손절 비율(기본 0.05)
  exit_by       buy: 이 날짜(YYYY-MM-DD) 이후 첫 처리 때 청산(규칙으로 복귀)
  until         pause_rotation: 이 날짜까지 추세전환 신규 진입 중단
  reason        근거(기록용)
  approved      True여야 실행
  status        "pending" → "done" | "failed"
"""
import datetime
import json
import os

AI_STRATEGY = "AI 개입"
AI_MAX_ALLOC_PCT = 0.40     # 한 지시의 최대 비중(추세전환 몫 이내)
AI_MAX_STOCK_ALLOC_PCT = 0.10
AI_DEFAULT_STOP_PCT = 0.05
AI_START = (9, 5)
AI_END = (15, 10)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(path, orders):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def in_window(now):
    return AI_START <= (now.hour, now.minute) <= AI_END


def pending(orders):
    return [o for o in orders if o.get("approved") is True and o.get("status", "pending") == "pending"]


def rotation_paused(orders, today_str):
    """승인된 추세전환 중단 지시가 오늘을 포함하면 True."""
    return any(
        o.get("action") == "pause_rotation" and o.get("approved") is True
        and o.get("status") in ("pending", "done") and today_str <= str(o.get("until", ""))
        for o in orders
    )


def validate(order, positions, blocked_codes, is_etf):
    """실행 전 검사. 문제가 있으면 사유 문자열, 없으면 None."""
    action = order.get("action")
    if action not in ("buy", "sell", "pause_rotation"):
        return "알 수 없는 지시"
    if action == "pause_rotation":
        return None if order.get("until") else "until 없음"
    code = str(order.get("code") or "")
    if len(code) != 6:
        return "종목 코드 오류"
    held = [p for p in positions.values() if p.get("code") == code]
    if action == "sell":
        return None if held else "보유하지 않은 종목"
    if held or code in blocked_codes:
        return "이미 다른 전략이 보유·관리하는 종목"
    pct = float(order.get("alloc_pct") or 0)
    cap = AI_MAX_ALLOC_PCT if is_etf else AI_MAX_STOCK_ALLOC_PCT
    if not 0 < pct <= cap:
        return f"비중 범위 밖(0~{cap:.0%})"
    if not order.get("exit_by"):
        return "복귀 날짜(exit_by) 없음"
    return None


def buy_qty(total_assets, alloc_pct, price):
    if price <= 0 or total_assets <= 0:
        return 0
    return int(total_assets * float(alloc_pct) // price)


def new_position(order, qty, fill_price, today_str):
    return {
        "code": order["code"],
        "sector": "AI 개입",
        "shares": int(qty),
        "buy_price": float(fill_price),
        "stop_loss_pct": float(order.get("stop_loss_pct") or AI_DEFAULT_STOP_PCT),
        "take_profit_pct": 1.0,
        "days_held": 1,
        "entry_date": today_str,
        "last_held_date": today_str,
        "trailing_active": False,
        "highest_price": float(fill_price),
        "trailing_gap_pct": 0.03,
        "strategy": AI_STRATEGY,
        "roundtrip_cost_pct": 0.0013,
        "order_exchange": "KRX",
        "exit_by": str(order["exit_by"]),
        "ai_order_id": order.get("id"),
        "ai_reason": order.get("reason", ""),
    }


def exit_due(pos, today_str):
    """AI 개입 포지션의 복귀 날짜가 지났으면 사유, 아니면 None."""
    if pos.get("strategy") != AI_STRATEGY:
        return None
    exit_by = str(pos.get("exit_by") or "")
    if exit_by and today_str >= exit_by:
        return f"AI 개입 기간 종료({exit_by}) → 규칙 복귀"
    return None


def stamp(order, status, result):
    order["status"] = status
    order["result"] = result
    order["processed_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return order
