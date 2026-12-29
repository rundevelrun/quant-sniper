import os
import threading
import time
import json
import urllib.request
import urllib.error
import urllib.parse

from strategy import calculate_rsi

def _number(value, default=0.0):
    try:
        return float(str(value).replace(",", "").strip() or 0)
    except (TypeError, ValueError):
        return default

def _market_name(value):
    """키움의 한글/영문 시장명을 전략용 KOSPI/KOSDAQ 값으로 정규화한다."""
    text = str(value or "").strip().upper()
    if "코스닥" in text or "KOSDAQ" in text:
        return "KOSDAQ"
    if "거래소" in text or "KOSPI" in text:
        return "KOSPI"
    return "미분류"

def _completed_daily_metrics(rows):
    """최신순 전일 일봉에서 RSI 및 VBO 사전 준비도를 계산한다."""
    ordered = sorted(rows, key=lambda row: str(row.get("dt", "")))
    closes = [abs(_number(row.get("cur_prc"))) for row in ordered]
    closes = [value for value in closes if value > 0]
    previous_rsi = calculate_rsi(closes) if len(closes) >= 15 else None
    trend_ready = False
    if len(closes) >= 21:
        ma20 = sum(closes[-20:]) / 20.0
        previous_ma20 = sum(closes[-21:-1]) / 20.0
        trend_ready = closes[-1] > ma20 > previous_ma20
    return previous_rsi, trend_ready

def _mixed_universe_candidates(candidates, top_n, preferred_max_price=None):
    """1주 매수 가능한 종목 중 RSI<=28과 VBO 후보만 선발한다."""
    if not candidates or top_n <= 0:
        return []

    if preferred_max_price and preferred_max_price > 0:
        candidates = [
            item for item in candidates
            if item[2]["previous_close"] <= preferred_max_price
        ]
    if not candidates:
        return []

    def rsi_key(item):
        rsi = item[2].get("previous_rsi")
        # 20~28 구간을 우선하고, 20 미만의 극단 과매도는 그다음으로 둔다.
        if 20.0 <= rsi <= 28.0:
            band, distance = 0, 28.0 - rsi
        else:
            band, distance = 1, 20.0 - rsi
        return (band, distance, -item[2]["previous_trading_value"])

    rsi_count = min(top_n, 15, round(top_n * 0.6))
    eligible_rsi = [
        item for item in candidates
        if item[2].get("previous_rsi") is not None
        and item[2]["previous_rsi"] <= 28.0
    ]
    rsi_selected = sorted(eligible_rsi, key=rsi_key)[:rsi_count]
    selected_codes = {item[1] for item in rsi_selected}
    for item in rsi_selected:
        item[2]["screening_bucket"] = "RSI 반등 대기"

    remaining = [item for item in candidates if item[1] not in selected_codes]
    remaining.sort(key=lambda item: (
        not item[2].get("vbo_trend_ready", False),
        -item[2]["previous_trading_value"],
    ))
    vbo_selected = remaining[:max(0, top_n - len(rsi_selected))]
    for item in vbo_selected:
        item[2]["screening_bucket"] = "VBO 준비"
    return rsi_selected + vbo_selected

class KiwoomRestAPI:
    """
    키움증권 최신 공식 REST API 클라이언트
    - REST 구간은 파이썬 표준 라이브러리(urllib, json) 사용
    - 지원 환경: Linux, macOS, Windows 완벽 호환
    - 엔드포인트:
      * 토큰 발급: POST /oauth2/token (au10001)
      * 주식 주문: POST /api/dostk/ordr (kt10000: 매수, kt10001: 매도)
      * 예수금 조회: POST /api/dostk/acnt (kt00001)
    """
    def __init__(self, app_key=None, app_secret=None, account_no=None):
        from config import LIVE_TRADING_ENABLED, READ_ONLY
        self.read_only = READ_ONLY
        self.app_key = (os.getenv("KIWOOM_APP_KEY", "") if app_key is None else app_key).strip()
        self.app_secret = (os.getenv("KIWOOM_APP_SECRET", "") if app_secret is None else app_secret).strip()
        self.account_no = (os.getenv("KIWOOM_ACCOUNT_NO", "") if account_no is None else account_no).strip()
        self.live_trading_enabled = LIVE_TRADING_ENABLED
        self.base_url = "https://api.kiwoom.com"
        self.token = None
        self.token_expiry = 0
        # 웹소켓 스레드와 메인 루프가 동시에 발급하면 먼저 받은 토큰이 무효(8005)가 된다.
        self._token_lock = threading.Lock()
        self.withdrawable = None
        self.withdrawable_d1 = None
        self.cash_detail = {}
        self.last_universe_metadata = {}
        self.last_intraday_metadata = {}
        self.cash_balance_cache = None
        self.cash_balance_cache_at = 0.0
        self.cash_balance_cache_ttl = 60.0

        missing = [name for name, value in (
            ("KIWOOM_APP_KEY", self.app_key),
            ("KIWOOM_APP_SECRET", self.app_secret),
            ("KIWOOM_ACCOUNT_NO", self.account_no),
        ) if not value or value.startswith("your_")]
        if missing:
            raise RuntimeError(f"실전 필수 설정 누락: {', '.join(missing)}")
        if not self.live_trading_enabled and not self.read_only:
            raise RuntimeError("실전 주문이 잠겨 있습니다. LIVE_TRADING_ENABLED=true가 필요합니다.")

    def invalidate_token(self, bad_token=None):
        """8005(토큰 무효)를 받으면 캐시를 버려 다음 호출에서 새로 발급받게 한다."""
        with self._token_lock:
            if bad_token is None or self.token == bad_token:
                self.token = None
                self.token_expiry = 0

    def _drop_token_if_invalid(self, data, token):
        """응답이 8005(토큰 무효: 다른 곳에서 같은 키로 새 토큰을 받음)면 캐시를 버린다.
        계좌·주문 TR도 조회 TR처럼 처리해야 다음 루프에서 바로 새 토큰으로 회복한다."""
        if "8005" in str((data or {}).get("return_msg", "")):
            self.invalidate_token(token)
            return True
        return False

    def get_token(self):
        """OAuth 2.0 접근 토큰 발급 (au10001) 및 캐싱. 동시에 두 번 발급하지 않도록 잠근다."""
        with self._token_lock:
            return self._get_token_locked()

    def _get_token_locked(self):
        if self.token and time.time() < self.token_expiry - 60:
            return self.token

        url = f"{self.base_url}/oauth2/token"
        headers = {"Content-Type": "application/json;charset=UTF-8"}
        body = {
            "grant_type": "client_credentials",
            "appkey": self.app_key,
            "secretkey": self.app_secret
        }

        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
                self.token = data.get("token")
                # 기본 만료시간 (보통 86400초/24시간)
                expires_in = int(data.get("expires_in", 86400))
                self.token_expiry = time.time() + expires_in
                print(f"[AUTH] 키움 REST API 접근 토큰 발급 성공 (만료: {expires_in}초)")
                return self.token
        except Exception as e:
            print(f"[ERR] 토큰 발급 실패: {e}")
            return None

    def get_cash_balance(self, force_refresh=False):
        """계좌 예수금 조회. 반복 감시 중에는 캐시로 kt00001 호출을 제한한다."""
        now = time.time()
        if (
            not force_refresh
            and self.cash_balance_cache is not None
            and now - self.cash_balance_cache_at < self.cash_balance_cache_ttl
        ):
            return self.cash_balance_cache
        token = self.get_token()
        if not token:
            return 0.0

        url = f"{self.base_url}/api/dostk/acnt"
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "kt00001"
        }
        body = {"qry_tp": "3"}
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    data = json.loads(r.read().decode("utf-8"))
                    if self._drop_token_if_invalid(data, token):
                        print(f"[ERR] 예수금 조회 실패: {data.get('return_msg')}")
                        break
                    # ETF·우량주는 증거금 100%라 당일 매도대금(D+2 결제 전)도 바로 매수에 쓸 수 있다.
                    # ord_alow_amt는 이를 빼고 계산해 매도 당일·다음 날 매수 여력을 과소평가한다.
                    balance = _number(data.get(
                        "100stk_ord_alow_amt", data.get("ord_alow_amt", data.get("entr", 0.0))
                    ))
                    # 계좌 간 이체 안내용: 실제 출금 가능 금액(오늘·D+1)
                    self.withdrawable = _number(data.get("pymn_alow_amt"))
                    self.withdrawable_d1 = _number(data.get("d1_pymn_alow_amt"))
                    # 점검용: 예수금·D+2 추정 예수금(매도대금 반영 여부 확인)
                    self.cash_detail = {k: _number(data.get(k)) for k in (
                        "entr", "d2_entra", "ord_alow_amt", "100stk_ord_alow_amt", "pymn_alow_amt")}
                    self.cash_balance_cache = balance
                    self.cash_balance_cache_at = now
                    return balance
            except urllib.error.HTTPError as e:
                # 주문 직후 연속 조회 시 키움이 429(요청 과다)를 돌려준다. 잠시 쉬고 재시도.
                if e.code in (429, 502, 503, 504) and attempt < 2:
                    time.sleep(1.0 + attempt)
                    continue
                print(f"[ERR] 예수금 조회 실패: {e}")
                break
            except Exception as e:
                print(f"[ERR] 예수금 조회 실패: {e}")
                break
        return self.cash_balance_cache if self.cash_balance_cache is not None else 0.0

    def _post_domestic(self, path, api_id, body):
        """국내주식 조회 TR 공통 호출. 실패 시 원인을 포함한 dict를 반환한다."""
        token = self.get_token()
        if not token:
            return {"return_code": -1, "return_msg": "토큰 발급 실패"}
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": api_id,
        }
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST"
        )
        # 조회 전용 TR이라 게이트웨이 일시 오류(429·502·503·504)는 잠시 쉬고 두 번까지 다시 묻는다.
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    data = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 502, 503, 504) and attempt < 2:
                    time.sleep(1.0 + attempt)
                    continue
                return {"return_code": -1, "return_msg": str(exc)}
            except Exception as exc:
                return {"return_code": -1, "return_msg": str(exc)}
        self._drop_token_if_invalid(data, token)  # 다음 호출에서 새 토큰 발급
        return data

    def get_previous_day_universe(self, top_n, min_market_cap, max_market_cap,
                                  preferred_max_price=None, rank_pool=100):
        """전일 확정 데이터로 RSI 반등 대기와 VBO 준비 종목을 혼합 선발한다."""
        ranking_items = []
        ranges = [(0, 100)]
        ranges.extend((start, start + 99) for start in range(101, rank_pool, 100))
        for start, end in ranges:
            ranking = self._post_domestic(
                "/api/dostk/rkinfo", "ka10031",
                {"mrkt_tp": "000", "qry_tp": "2", "rank_strt": str(start),
                 "rank_end": str(min(end, rank_pool)), "stex_tp": "1"},
            )
            if ranking.get("return_code") != 0:
                print(f"[SCREENER ERR] 키움 전일 거래량 순위 실패: {ranking.get('return_msg')}")
                return {}
            ranking_items.extend(ranking.get("pred_trde_qty_upper", []))

        deduplicated = []
        seen_codes = set()
        for item in ranking_items:
            code = str(item.get("stk_cd", "")).lstrip("AJQ")[-6:]
            if code and code not in seen_codes:
                seen_codes.add(code)
                deduplicated.append(item)

        candidates = []
        today = time.strftime("%Y%m%d")
        for rank, item in enumerate(deduplicated):
            code = str(item.get("stk_cd", "")).lstrip("AJQ")[-6:]
            name = str(item.get("stk_nm", "")).strip()
            if not code or not name:
                continue
            info = self._post_domestic(
                "/api/dostk/stkinfo", "ka10100", {"stk_cd": code}
            )
            time.sleep(0.22)
            if info.get("return_code") != 0:
                continue
            # ka10100의 전일종가와 상장주식수만 사용해 장중 가격 혼입을 막는다.
            previous_close = abs(_number(info.get("lastPrice")))
            listed_shares = abs(_number(info.get("listCount")))
            previous_market_cap = previous_close * listed_shares
            unsafe_name = (
                name.endswith("우") or "우B" in name or "스팩" in name
                or "ETN" in name or "ETF" in str(info.get("marketName", "")).upper()
            )
            audit_info = str(info.get("auditInfo", "")).strip()
            unsafe_state = audit_info not in {"", "정상"} or str(
                info.get("orderWarning", "0")
            ).strip() not in {"", "0"}
            if unsafe_name or unsafe_state:
                continue
            if min_market_cap <= previous_market_cap <= max_market_cap:
                daily = self._post_domestic(
                    "/api/dostk/chart", "ka10081",
                    {"stk_cd": code, "base_dt": today, "upd_stkpc_tp": "1"},
                )
                time.sleep(0.22)
                completed_rows = [
                    row for row in daily.get("stk_dt_pole_chart_qry", [])
                    if str(row.get("dt", "")) < today
                ]
                previous_trading_value = abs(_number(
                    completed_rows[0].get("trde_prica")
                    if completed_rows else 0
                ))
                if previous_trading_value <= 0:
                    previous_trading_value = previous_close * abs(
                        _number(item.get("trde_qty"))
                    )
                previous_rsi, vbo_trend_ready = _completed_daily_metrics(
                    completed_rows
                )
                candidates.append((name, code, {
                    "code": code,
                    "market": _market_name(info.get("marketName")),
                    "sector": str(info.get("upName", "")).strip() or "미분류",
                    "previous_close": previous_close,
                    "previous_market_cap": previous_market_cap,
                    "previous_trading_value": previous_trading_value,
                    "trading_value_rank": rank + 1,
                    "previous_rsi": (
                        round(previous_rsi, 1) if previous_rsi is not None else None
                    ),
                    "vbo_trend_ready": vbo_trend_ready,
                }))

        mixed = _mixed_universe_candidates(
            candidates, top_n, preferred_max_price
        )
        selected = {name: code for name, code, _ in mixed}
        metadata = {name: meta for name, _, meta in mixed}
        self.last_universe_metadata = metadata
        return selected

    def get_intraday_surge_universe(
        self, limit, min_market_cap, max_market_cap, preferred_max_price,
        min_day_return=0.01, max_day_return=0.08, min_volume_rate=50.0,
    ):
        """당일 거래량 급증·거래대금 상위에서 안전 필터를 통과한 후보를 고른다."""
        surge = self._post_domestic(
            "/api/dostk/rkinfo", "ka10023",
            {"mrkt_tp": "000", "sort_tp": "2", "tm_tp": "1",
             "trde_qty_tp": "100", "stk_cnd": "1", "pric_tp": "0",
             "stex_tp": "1", "tm": "30"},
        )
        value = self._post_domestic(
            "/api/dostk/rkinfo", "ka10032",
            {"mrkt_tp": "000", "mang_stk_incls": "0", "stex_tp": "1"},
        )
        if surge.get("return_code") != 0 or value.get("return_code") != 0:
            print("[INTRADAY SCREENER ERR] 키움 당일 순위 조회 실패")
            self.last_intraday_metadata = {}
            return {}

        ranked = {}
        for rank, item in enumerate(surge.get("trde_qty_sdnin", [])):
            if abs(_number(item.get("sdnin_rt"))) < min_volume_rate:
                continue
            code = str(item.get("stk_cd", "")).lstrip("AJQ")[-6:]
            if len(code) == 6 and code.isdigit():
                ranked[code] = (rank, item, abs(_number(item.get("sdnin_rt"))))
        value_offset = len(ranked) + 100
        for rank, item in enumerate(value.get("trde_prica_upper", [])):
            code = str(item.get("stk_cd", "")).lstrip("AJQ")[-6:]
            if len(code) == 6 and code.isdigit() and code not in ranked:
                ranked[code] = (value_offset + rank, item, 0.0)

        candidates = []
        validation_attempts = 0
        for code, (rank, item, surge_rate) in sorted(
            ranked.items(), key=lambda pair: pair[1][0]
        ):
            name = str(item.get("stk_nm", "")).strip()
            current_price = abs(_number(item.get("cur_prc")))
            day_return = _number(item.get("flu_rt")) / 100.0
            unsafe_name = (
                name.endswith("우") or "우B" in name or "스팩" in name
                or "ETF" in name or "ETN" in name
            )
            if (
                unsafe_name or current_price <= 0
                or not min_day_return <= day_return <= max_day_return
                or (preferred_max_price and current_price > preferred_max_price)
            ):
                continue
            # 5분마다 도는 보조 스캐너가 종목 상세 TR을 과도하게 호출하지 않게 제한한다.
            if validation_attempts >= 20:
                break
            validation_attempts += 1
            info = self._post_domestic(
                "/api/dostk/stkinfo", "ka10100", {"stk_cd": code}
            )
            time.sleep(0.22)
            if info.get("return_code") != 0:
                continue
            previous_close = abs(_number(info.get("lastPrice")))
            listed_shares = abs(_number(info.get("listCount")))
            market_cap = previous_close * listed_shares
            audit_info = str(info.get("auditInfo", "")).strip()
            unsafe_state = audit_info not in {"", "정상"} or str(
                info.get("orderWarning", "0")
            ).strip() not in {"", "0"}
            is_exchange_traded_product = str(
                info.get("marketName", "")
            ).strip().upper() in {"ETF", "ETN"}
            if (
                unsafe_state or is_exchange_traded_product
                or not min_market_cap <= market_cap <= max_market_cap
            ):
                continue
            candidates.append((name, code, {
                "code": code,
                "market": _market_name(info.get("marketName")),
                "sector": str(info.get("upName", "")).strip() or "미분류",
                "previous_close": previous_close,
                "previous_market_cap": market_cap,
                "intraday_surge": True,
                "intraday_day_return_pct": round(day_return * 100, 2),
                "intraday_volume_surge_pct": round(surge_rate, 2),
                "screening_bucket": "당일 거래량 급증",
            }))
            if len(candidates) >= limit:
                break

        selected = {name: code for name, code, _ in candidates}
        self.last_intraday_metadata = {
            name: meta for name, _, meta in candidates
        }
        return selected

    def get_cash_flows(self, date_str, start_str=None):
        """kt00015(tp=1 입출금)로 입출금 내역을 조회한다. 실패 시 None.

        반환: [{"id", "amount"(입금 +, 출금 -), "memo"}]
        """
        ymd = str(date_str).replace("-", "")
        start = str(start_str or date_str).replace("-", "")
        data = self._post_domestic("/api/dostk/acnt", "kt00015", {
            "strt_dt": start, "end_dt": ymd, "tp": "1", "gds_tp": "0",
            "dmst_stex_tp": "%", "stk_cd": "", "crnc_cd": "", "frgn_stex_code": "",
            "qry_sort_tp": "2",
        })
        if str(data.get("return_code")) != "0":
            print(f"[ERR] 입출금 내역 조회 실패: {data.get('return_msg')}")
            return None
        flows = []
        for row in data.get("trst_ovrl_trde_prps_array") or []:
            amount = abs(_number(row.get("trde_amt")) or _number(row.get("exct_amt")))
            if not amount:
                continue
            # 거래종류명은 "입출금"이라 방향 판단에 쓰지 않는다. 적요·입출구분명으로 판단.
            direction = f"{row.get('io_tp_nm', '')} {row.get('rmrk_nm', '')}"
            sign = -1 if ("출금" in direction and "입금" not in direction) else 1
            flows.append({
                "id": f"{row.get('trde_dt', ymd)}-{row.get('trde_no', '')}-{row.get('proc_tm', '')}",
                "amount": sign * amount,
                "memo": f"{row.get('rmrk_nm', '')} {row.get('io_tp_nm', '')}".strip(),
            })
        return flows

    def get_account_snapshot(self):
        """kt00018 기준 실계좌 보유수량/평균매입가/평가자산을 조회한다."""
        token = self.get_token()
        if not token:
            return {"ok": False, "error": "토큰 발급 실패"}
        url = f"{self.base_url}/api/dostk/acnt"
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "kt00018",
        }
        body = {"qry_tp": "1", "dmst_stex_tp": "KRX"}
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers=headers, method="POST")
        try:
            # 키움 게이트웨이의 일시 502/503/504·429는 잠시 쉬고 두 번까지 다시 묻는다(조회 전용이라 재시도 안전).
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=10) as response:
                        data = json.loads(response.read().decode("utf-8"))
                    break
                except urllib.error.HTTPError as e:
                    if e.code in (429, 502, 503, 504) and attempt < 2:
                        time.sleep(1.0 + attempt)
                        continue
                    raise
            self._drop_token_if_invalid(data, token)
            if data.get("return_code") != 0:
                return {"ok": False, "error": data.get("return_msg", "잔고 조회 실패")}
            positions = {}
            for item in data.get("acnt_evlt_remn_indv_tot", []):
                code = str(item.get("stk_cd", "")).lstrip("AJQ")[-6:]
                qty = int(_number(item.get("rmnd_qty")))
                if code and qty > 0:
                    positions[code] = {
                        "code": code,
                        "name": str(item.get("stk_nm", "")).strip(),
                        "shares": qty,
                        "available_shares": int(_number(item.get("trde_able_qty"))),
                        "buy_price": abs(_number(item.get("pur_pric"))),
                        "current_price": abs(_number(item.get("cur_prc"))),
                        "evaluation_pnl": _number(item.get("evltv_prft")),
                    }
            return {
                "ok": True,
                "positions": positions,
                "total_assets": _number(data.get("prsm_dpst_aset_amt")),
                "total_pnl": _number(data.get("tot_evlt_pl")),
                "cash": self.get_cash_balance(),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_order_execution(self, order_id, code=""):
        """kt00009에서 주문번호별 실제 체결수량과 가중평균 체결가를 조회한다."""
        token = self.get_token()
        if not token:
            return {"ok": False, "error": "토큰 발급 실패"}
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "kt00009",
        }
        body = {
            "ord_dt": time.strftime("%Y%m%d"),
            "stk_bond_tp": "1", "mrkt_tp": "0", "sell_tp": "0",
            "qry_tp": "1", "stk_cd": code, "fr_ord_no": str(order_id),
            "dmst_stex_tp": "%",
        }
        req = urllib.request.Request(
            f"{self.base_url}/api/dostk/acnt",
            data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
            self._drop_token_if_invalid(data, token)
            if data.get("return_code") != 0:
                return {"ok": False, "error": data.get("return_msg", "체결 조회 실패")}
            fills = [
                item for item in data.get("acnt_ord_cntr_prst_array", [])
                if str(item.get("ord_no", "")).lstrip("0") == str(order_id).lstrip("0")
                and int(_number(item.get("cntr_qty"))) > 0
            ]
            qty = sum(int(_number(item.get("cntr_qty"))) for item in fills)
            amount = sum(
                int(_number(item.get("cntr_qty"))) * abs(_number(item.get("cntr_uv")))
                for item in fills
            )
            return {"ok": True, "filled_qty": qty,
                    "fill_price": amount / qty if qty else 0.0}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_daily_candles(self, code, count=30):
        """키움 ka10081 일봉 조회. 최신순 응답을 과거→현재 순으로 변환한다."""
        data = self._post_domestic(
            "/api/dostk/chart", "ka10081",
            {"stk_cd": str(code)[-6:], "base_dt": time.strftime("%Y%m%d"),
             "upd_stkpc_tp": "1"},
        )
        if data.get("return_code") != 0:
            print(f"[ERR] {code} 키움 일봉 조회 실패: {data.get('return_msg')}")
            return []
        candles = []
        for item in reversed(data.get("stk_dt_pole_chart_qry", [])[:count]):
            candles.append({
                "date": str(item.get("dt", "")),
                "open": abs(_number(item.get("open_pric"))),
                "high": abs(_number(item.get("high_pric"))),
                "low": abs(_number(item.get("low_pric"))),
                "close": abs(_number(item.get("cur_prc"))),
                "vol": abs(_number(item.get("trde_qty"))),
            })
        return candles

    def send_buy_order(self, code, name, qty, price=0, trade_type="3",
                       exchange="SOR"):
        """
        주식 매수 주문 집행 (kt10000)
        - trade_type: "0" 보통(지정가), "3" 시장가 (기본값: 체결 지연 방지용 시장가)
        - dmst_stex_tp: "SOR" (최선주문집행) 또는 "KRX"
        """
        if self.read_only or not self.live_trading_enabled:
            print(f"[READ-ONLY] 매수 주문 보내지 않음: {name}({code}) {qty}주")
            return {"status": "error", "message": "조회 전용 모드: 주문 차단"}
        token = self.get_token()
        if not token:
            return {"status": "error", "message": "토큰 없음"}

        url = f"{self.base_url}/api/dostk/ordr"
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "kt10000"
        }
        body = {
            "dmst_stex_tp": exchange,
            "stk_cd": code,
            "ord_qty": str(qty),
            "ord_uv": str(int(price)) if trade_type == "0" else "",
            "trde_tp": trade_type
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                res = json.loads(r.read().decode("utf-8"))
                self._drop_token_if_invalid(res, token)
                ret_code = res.get("return_code", -1)
                if ret_code == 0:
                    ord_no = res.get("ord_no", "")
                    print(f"✅ [실전 매수 완료] {name}({code}) {qty}주 | 주문번호: {ord_no}")
                    return {
                        "status": "accepted",
                        "order_id": ord_no,
                        "code": code,
                        "name": name,
                        "qty": qty,
                        "price": price
                    }
                else:
                    err_msg = res.get("return_msg", "주문 실패")
                    print(f"❌ [매수 거절] {name}({code}): {err_msg}")
                    return {"status": "error", "message": err_msg}
        except Exception as e:
            print(f"[ERR] 매수 주문 예외 발생: {e}")
            return {"status": "error", "message": str(e)}

    def send_sell_order(self, code, name, qty, price=0, reason="손절/익절",
                        trade_type="3", exchange="SOR"):
        """
        주식 매도 주문 집행 (kt10001)
        - 칼손절 및 이익 보존을 위해 기본 '3' 시장가로 즉시 청산
        """
        if self.read_only or not self.live_trading_enabled:
            print(f"[READ-ONLY] 매도 주문 보내지 않음: {name}({code}) {qty}주")
            return {"status": "error", "message": "조회 전용 모드: 주문 차단"}
        token = self.get_token()
        if not token:
            return {"status": "error", "message": "토큰 없음"}

        url = f"{self.base_url}/api/dostk/ordr"
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "kt10001"
        }
        body = {
            "dmst_stex_tp": exchange,
            "stk_cd": code,
            "ord_qty": str(qty),
            "ord_uv": str(int(price)) if trade_type == "0" else "",
            "trde_tp": trade_type
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                res = json.loads(r.read().decode("utf-8"))
                self._drop_token_if_invalid(res, token)
                ret_code = res.get("return_code", -1)
                if ret_code == 0:
                    ord_no = res.get("ord_no", "")
                    print(f"🚨 [실전 매도 완료] {name}({code}) {qty}주 | {reason} | 주문번호: {ord_no}")
                    return {
                        "status": "accepted",
                        "order_id": ord_no,
                        "code": code,
                        "name": name,
                        "qty": qty,
                        "price": price,
                        "reason": reason
                    }
                else:
                    err_msg = res.get("return_msg", "매도 실패")
                    print(f"❌ [매도 거절] {name}({code}): {err_msg}")
                    return {"status": "error", "message": err_msg}
        except Exception as e:
            print(f"[ERR] 매도 주문 예외 발생: {e}")
            return {"status": "error", "message": str(e)}
