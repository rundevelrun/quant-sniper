# quant-sniper

## 상태 보고 (status-hub)

사용법: `~/status-hub/README.md`. 프로젝트 이름은 `quant` (projects.yml 등록 완료, scope: all).
알림은 꼭 필요한 것만 보낸다. 진행 상황·정상 동작은 알림이 아니라 상태로만 남긴다.

### 봇이 자동으로 보내는 것 (`status_notify.py`, `watchdog.py`)

| 구분 | 상황 |
|---|---|
| 상태 (5분마다, 20분 끊기면 보고에 '갱신 끊김') | 항목은 " · "로 구분: `장중 · 인버스 68주 +9.46% · 오늘 +0.59% · TWR -0.47% · 원금 634,039원`. 문제가 있으면 README의 JSON 형식으로 state(warn/error)를 함께 보냄 (거래 중단 = warn + `· 신규주문 중단(사유)`, 루프 예외 3회 연속 = error) |
| urgent | 신규 주문 중단으로 전환(전환 시 1번) · 루프 예외 3회 연속 · 워치독이 장중 heartbeat 끊김으로 강제 재시작 |
| info | 매수·매도 체결 · 봇 프로세스 시작(재시작 확인용) · 루프 예외 복구 |

시장 급변 감시는 systemd --user `quant-market-watch.service` (`~/.local/share/quant-sniper-watch/market_watch.py`)가 직접 보낸다: 코스피200 ±2% info, ±3%·±4% urgent / 보유 종목 전일 대비 -3% info, -5% urgent. Claude 세션은 장중 Monitor를 돌리지 않는다.

봇 코드에서 알림을 늘릴 때도 위 기준을 지킨다. 테스트에서는 `status_notify.ENABLED`가 False라 아무것도 보내지 않는다.

### Claude(이 세션)가 보내는 것

- urgent (지금 사람이 결정해야 하는 일만):
  - 급변 시 축소·갈아타기 제안처럼 사용자 승인이 필요한 개입 제안
    `notify --project quant --level urgent "코스피200 -4% 급락 · 인버스 외 보유 없음 → 축소 제안 1건, 승인 필요"`
  - 봇이 스스로 복구 못 하는 이상(장 시작 미감지, 계좌 수량 불일치, 재시작 승인 필요 등)
- info (하루 2번, 무음):
  - 08:40 장전 점검 한 줄: `notify --project quant --level info "장전: 미국 S&P -1.3% · 원/달러 1,340 · 시가 소폭 하락 예상"`
  - 장 마감 요약 한 줄: `notify --project quant --level info "마감: K200 -2.5% · 계좌 오늘 +0.6% · TWR -0.5% · 매매 없음"`
- 보내지 않는 것: 감시 재시작, "이상 없음", 키움 일시 지연처럼 봇이 몇 초 안에 복구한 오류, 입금 반영(정기 보고 원금에 나옴).
- 메시지에 키·토큰·계좌번호를 넣지 않는다.
