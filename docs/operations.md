# 운영 안내 (Windows PC, 모의투자)

## 1. 준비

1. [uv](https://docs.astral.sh/uv/)를 설치한다.
2. 저장소 최상단에서 `.env.example`을 참고해 `.env`와 `.env.paper`를 만든다.
   - 텔레그램: BotFather로 봇을 만들어 받은 토큰을 `TELEGRAM_BOT_TOKEN`에, 봇에게 말을 건 뒤 `https://api.telegram.org/bot<토큰>/getUpdates`에서 확인한 `chat.id`를 `TELEGRAM_CHAT_ID`에 적는다.
   - 텔레그램 없이 먼저 확인하려면 `NOTIFIER=file`로 두면 알림이 `output/notifications.log`에 쌓인다.
   - KIS 키 없이 흐름만 보려면 `BROKER=fake`.
3. `input/targets.example.csv`를 `input/targets.csv`로 복사하고 종목코드와 비중(만분율, 합계 10000)을 적는다.
4. `backend/`에서 다음을 실행한다.

| 명령 | 내용 |
|---|---|
| `uv sync` | 의존성 설치 |
| `uv run buycycle import-targets` | 목표 비중 CSV를 DB로 가져오기 (화면에서도 가능) |
| `uv run buycycle plan` | 다음 정기 매수 예상 계획 보기 |

## 2. 작업 명령

모두 `backend/`에서 `uv run buycycle <명령>`으로 실행한다. 실행 결과는 화면과 `output/jobs.log`에 남는다.

| 명령 | 언제 | 내용 |
|---|---|---|
| `notify-plan` | 매일 18시(스케줄러) | 다음 영업일이 정기 매수일이면 계획 알림. 이번 달 매수가 아직이면 매일 알림 |
| `run` | 매일 9시 35분, 13시, 로그인 3분 뒤(스케줄러) | 이번 달 정기 매수가 안 끝났으면 실행(따라잡기), 예약된 임의 매수 실행. 장중이 아니면 아무것도 하지 않음 |
| `buy 금액` | 필요할 때 | 임의 매수 요청. 장중이면 바로, 아니면 다음 영업일 장중으로 예약. 500만원 초과는 `--confirm-large` 필요 |
| `cancel 실행번호` | 필요할 때 | 임의 매수 예약 취소 |
| `stop` | 직전 알림을 받은 뒤 | 이번 실행 정지. 대기 중이면 주문하지 않고, 주문 중이면 미체결을 취소 |
| `resolve 실행번호 carry\|rebuy` | 실패-주문 후 알림 뒤 | 확인 처리. carry는 다음 달로 이월, rebuy는 이번 달 안에 못 산 금액만 다시 매수 |
| `status` | 필요할 때 | 최근 실행과 이월액 |
| `check` | 키를 넣은 뒤 | 시세, 잔고, 주문가능금액 조회와 테스트 알림으로 연결 확인 (주문하지 않음) |
| `notify-plan --month YYYY-MM`, `run --month YYYY-MM` | 월 사이클 빠른 검증 | 모의 전용. 정기 매수를 지정한 달의 실행으로 처리. 아래 "월 사이클 빠른 검증" 참고 |
| `sell-all` | 모의 계좌를 비울 때 | 모의 전용. 인자 없이 실행하면 매도 예정 목록만 보여 주고, 안내된 `--confirm ...`을 붙여야 시장가 전량 매도 |

## 3. 작업 스케줄러 등록

PowerShell에서 저장소 최상단으로 이동한 뒤 실행한다.

```powershell
.\scripts\register-tasks.ps1
```

- "Buycycle 계획 알림"(매일 18시)과 "Buycycle 장중 매수"(매일 9시 35분, 13시, 로그인 3분 뒤)가 등록된다.
- PC가 꺼져 있어 놓친 실행은 켜진 뒤 바로 실행되도록(`StartWhenAvailable`) 설정한다. 장중이 아니면 명령이 아무것도 하지 않으므로 여러 번 실행되어도 안전하다.
- 해제는 `.\scripts\register-tasks.ps1 -Unregister`.
- 실행 정책 오류가 나면 `powershell -ExecutionPolicy Bypass -File .\scripts\register-tasks.ps1`로 실행한다.

## 4. 화면

`backend/`에서 `uv run poe ui`. 현황(비중, 다음 계획, 정지 버튼, 확인 처리), 목표 비중 편집, 임의 매수와 예약 취소, 실행 이력, 단일 종목 시험 주문 탭이 있다. 자동 매수는 화면을 켜 두지 않아도 스케줄러로 동작한다.

## 5. 기록

- DB: `data/buycycle.db` (원본), 주문 전 백업 `data/backup/buycycle-YYYYMMDD.db`
- 실행별 요약: `output/runs/YYYYMMDD-run번호.txt`
- 작업 명령 로그: `output/jobs.log`, 화면에서 시작한 임의 매수 로그: `output/background-run.log`
- 휴장일: KRX 달력 라이브러리. 임시 휴장일은 `input/market-holidays.txt`에 추가 (`input/market-holidays.example.txt` 참고)

## 목표 비중으로 정리 (모의 전용)

목표보다 많은 종목은 초과분을 팔고, 매도 대금과 현금으로 모자란 종목을 산다. 목표에 없는 보유 종목은 전량 판다.

    uv run buycycle rebalance          # 예상 매도·매수 목록만 보기 (주문하지 않음)
    uv run buycycle rebalance --yes    # 실행 요청
    uv run buycycle rebalance --all --yes   # 차이분 대신 전량 매도 후 재매수

- 장중에 요청하면 바로 진행하고, 장외에 요청하면 다음 영업일 장중에 예약된다. 예약은 등록된 장중 매수 작업(`buycycle run`)이 실행한다. 취소는 `buycycle cancel <번호>`.
- 실행 시점 시세로 다시 계산한다. 매도 전에 텔레그램으로 목록을 보내고, 알림이 실패하면 매도하지 않는다.
- 매도 체결을 15분 안에 확인하지 못하면 매수하지 않고 멈춘다.
- 이번 달 정기 매수가 남아 있으면 그 금액은 남겨 두고, 나머지 현금의 99%를 임의 매수로 목표 비중에 맞춰 산다. 매수는 이력에 임의 매수 실행으로 따로 남는다.

## 월 사이클 빠른 검증 (모의 전용, D-051)

실전 전환 전 모의 월 사이클 2회 검증(D-030)을 하루이틀 안에 끝낸다. `--month`는 정기 매수를 어느 달의 실행으로 기록할지만 바꾸고, 장중 시간 확인과 모의 주문은 그대로다.

    uv run buycycle notify-plan --month 2099-01   # 장외에 계획 알림 확인
    uv run buycycle run --month 2099-01           # 장중에 1회차 실행
    uv run buycycle run --month 2099-02           # 같은 날 장중에 2회차 실행

- 실제로 다가올 달(예: 다음 달)을 지정하지 않는다. 그 달이 DB에 끝난 달로 남아 실제 그 달의 정기 매수가 실행되지 않는다. 겹치지 않는 먼 달(2099년)을 쓴다.
- 이번 달 정기 매수가 아직이면 1회차는 `--month` 없이 등록된 스케줄러(저녁 `notify-plan`, 다음 영업일 `run`)로 돌려 스케줄러 동작도 함께 확인한다.
- 확인할 것: 계획·직전·체결 알림, 직전 알림 뒤 10분 대기와 `stop`, 체결 확인과 재주문, 이월액이 다음 회차 투입 금액에 더해지는지, 같은 달로 다시 실행해도 주문하지 않는지(`status`로 확인).
- 실제 월말 전환(마지막 영업일 미실행 알림, 다음 달 따라잡기)은 이 방식으로 확인하지 않는다. 가짜 시계를 쓰는 테스트(`backend/tests/test_runs.py`)가 확인한다.
