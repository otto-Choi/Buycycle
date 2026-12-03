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

## 모의 계좌 정리 예약 (모의 전용)

보유 종목을 모두 팔고 목표 비중대로 다시 사는 `buycycle reset-paper`를 정해진 시각에 한 번만 실행한다. 먼저 `uv run buycycle sell-all`로 목록과 확인 문자열을 본 뒤 등록한다.

    .\scripts\register-reset.ps1 -At "2026-12-04 09:40" -Confirm "<확인 문자열>"

보유 수량이 확인 문자열과 다르면 매도하지 않고 텔레그램으로 알린다. 해제는 `-Unregister`.
