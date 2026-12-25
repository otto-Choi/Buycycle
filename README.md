# Buycycle

한국투자증권(KIS) Open API로 ISA 계좌의 ETF를 매달 초 목표 비중에 맞춰 자동 매수하는 시스템.

- 스택: Python, SQLite + SQLAlchemy, FastAPI, React(Vite + TypeScript, Astryx), OS 스케줄러 (uv, pytest, ruff, pydantic-settings, pnpm)
- 정기 매수는 월 150만원(1주 미만 잔액은 다음 달 이월), 여윳돈은 금액을 적어 임의 매수
- 매수는 목표 비중에 부족한 종목부터 채우는 방식(매도 없음)
- 매수 계획, 매수 직전, 체결을 텔레그램으로 알림
- 기본은 모의투자. 실전은 `config/.env`에 `TRADING_MODE=live`를 적으면 조회만, `LIVE_ORDERS=true`를 더해야 주문한다. 실전 키는 `config/.env.live`(`KIS_LIVE_APP_KEY`, `KIS_LIVE_APP_SECRET`, `KIS_LIVE_ACCOUNT_NO`, `KIS_LIVE_ACCOUNT_PRODUCT_CODE` 기본 01)에 두고, 실전 DB는 `data/buycycle-live.db`로 따로 쓴다 (D-085, [체크리스트](docs/live-checklist.md))
- 구현 단계는 [docs/plan.md](docs/plan.md) 참고

## 디렉토리 구조

```
Buycycle/
├── README.md, CLAUDE.md       소개, 에이전트 지침
├── ui.bat, runner-on.bat      더블클릭 실행 파일 (화면 실행과 브라우저 열기, 예약 실행기 켜기)
├── pyproject.toml, uv.lock    uv 프로젝트 설정과 잠금 (패키지 buycycle, Python 3.13)
├── src/buycycle/              코드 (core, services, jobs, api)
├── frontend/                  화면 (React, Vite, Astryx). 타입은 API 명세 openapi.json에서 만든다
├── tests/                     테스트
├── config/                    환경 변수(.env, .env.paper, .env.live)와 입력 파일(targets.csv는 처음 한 번 DB로 가져옴, market-holidays.txt)
├── data/                      DB, 백업, 로그(logs/)
├── docs/                      문서 (계획, 작업 로그, 의사결정 기록)
├── memory/                    프로젝트 기록 (memory.md가 목차)
├── .claude/, .github/         Claude Code 설정, CI
└── .cache/, .venv/            도구 캐시, 가상환경 (git 제외)
```

## 개발 명령

저장소 최상단에서 실행한다. [uv](https://docs.astral.sh/uv/)와 Node.js(버전은 `frontend/.nvmrc`)와 [pnpm](https://pnpm.io/)(버전은 `frontend/package.json`의 `packageManager`)가 필요하다.

| 명령 | 내용 |
|---|---|
| `uv sync` | 가상환경과 의존성 설치 |
| `pnpm --dir frontend install` | 화면 의존성 설치 |
| `uv run poe check` | 린트, 포맷 확인, 타입 검사, import 방향, 테스트, 화면 검사를 한 번에 실행 |
| `uv run poe format` | 코드 포맷 적용 |
| `uv run poe fix` | 자동 수정 가능한 린트 오류 수정 |
| `uv run poe ui` | 화면을 빌드하고 http://127.0.0.1:8501 에서 실행 |
| `ui.bat` (탐색기에서 더블클릭) | `uv run poe ui`를 실행하고, 서버가 뜨면 브라우저로 http://127.0.0.1:8501 을 한 번 연다. 끄려면 그 창에서 `Ctrl+C` |
| `runner-on.bat` (탐색기에서 더블클릭) | `uv run buycycle runner on`으로 지금 모드(`config/.env`의 `TRADING_MODE`)의 예약 실행기를 켜고 결과를 보여 준다. 끄기는 `uv run buycycle runner off`나 화면 스위치 |
| `uv run poe api-schema` | API를 바꾼 뒤 화면용 명세(`frontend/openapi.json`)를 다시 씀 |
| `pnpm --dir frontend run dev` | 화면 개발 서버(바뀐 화면 코드를 바로 반영, API는 `uv run poe ui`의 8501로 넘김) |

## 처음 실행

모의투자 전용으로 잔고 조회, 한 종목 매수, 목표 비중 편집, 리밸런싱(매수만·매도만·매수+매도), 종목 지정·전량 매도, 미체결 취소와 재주문, 텔레그램 알림, 예약 거래, 월 정기 매수가 있다 (D-059, D-062, D-065∼D-069). 현재 상태는 [구현 계획](docs/plan.md)의 "구현 현황"을 본다.

1. `config/.env.example`을 참고해 `config/.env.paper`에 모의투자 키(`KIS_PAPER_APP_KEY`, `KIS_PAPER_APP_SECRET`, `KIS_PAPER_ACCOUNT_NO`)를 적는다. 키 없이 화면만 보려면 `config/.env`에 `BROKER=fake`를 적는다. fake 증권사는 현금 1,000만원에 보유가 없고, `FAKE_HOLDINGS={"069500": 100}`(JSON)로 처음 보유를 줄 수 있다.
   - 알림은 텔레그램으로 간다. `config/.env`에 `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`를 적는다. 텔레그램 없이 쓰려면 `NOTIFIER=file`을 적는다(알림이 `data/logs/notifications.log`에 쌓인다).
2. `pnpm --dir frontend install`로 화면 의존성을 설치하고 `uv run poe ui`로 화면을 연다(http://127.0.0.1:8501, 이 PC에서만 열린다). 처음 화면 `현황`에 금액 요약, 목표와의 비중 차이 차트, 자산 구성, 정기 매수와 예약, 최근 주문, 같은 돈을 연 n% 예금에 넣었을 때와의 비교 그래프가 보인다. 어떤 종목의 비중이 목표와 5%p 이상 다르면 비중 차트 위에 매수+매도 리밸런싱 제안이 뜬다(D-082). 왼쪽 메뉴에 현황, 잔고, 목표 비중, 리밸런싱, 예약 거래, 주문과 체결이 있다. `잔고`는 마지막으로 조회한 잔고를 DB에서 바로 보여 주고 `새로 조회`를 누를 때만 증권사에 묻는다. 잔고 표의 종목(보유 종목과 목표 종목)마다 `매수`·`매도` 버튼이 있고, 아래에 전량 매도가 있다. DB(`data/buycycle.db`)는 처음 실행할 때 만들어진다.
3. 잔고 표에서 종목의 `매수`를 눌러 금액으로 시세를 조회하고, 매수 주문을 낸 뒤 "체결 확인"으로 체결을 저장한다. 주문은 영업일 9시 30분∼15시(새해 첫 거래일은 장이 10시에 열려 10시 30분부터, D-101)에만 낼 수 있다. 휴장일은 KRX 달력으로 판단하고, 달력에 없는 휴장일은 `config/market-holidays.txt`에 한 줄에 하나씩(`2026-12-31`) 적는다(`market-holidays.example.txt` 참고).
   - 모든 주문은 직전 알림과 결과 알림을 보낸다. 직전 알림을 못 보내면 주문하지 않는다. 예상 주문 금액이 1회 상한(`MAX_SINGLE_RUN_AMOUNT`, 기본 5000000)을 넘으면 막지 않고 직전·계획 알림 맨 위에 경고를 붙인다. 미체결 주문은 "미체결 취소" 뒤 "재주문"으로 취소된 수량을 한 번 다시 낼 수 있다.
4. 리밸런싱은 목표 비중에 맞추는 수량을 매수만, 매도만, 매수+매도 중 하나로 계산한다. 매수+매도는 매도가 모두 체결된 뒤 판 돈으로 매수한다.
   - 매수만은 목표보다 많은 종목을 줄이지 못한다. 매수만 계획 알림은 이번 매수 뒤에도 비중이 목표와 5%p 이상 다른 종목이 있으면 `⚖️ 목표 비중과 5.0%p 이상 차이: …` 줄로 매수+매도 리밸런싱(화면 `리밸런싱`의 매수+매도, `buycycle rebalance --mode both`)을 제안한다(D-082).
   - 목표 비중은 DB가 원본이다. 처음 읽을 때 DB가 비어 있으면 `config/targets.csv`(`종목코드,비중` 열, 비중은 만분율 합계 10000, `targets.example.csv` 참고)를 한 번 가져오고, 그 뒤에는 이 파일을 읽지 않는다. 바꾸려면 화면 `목표 비중`(%로 적고 합계 100%일 때 저장)이나 `buycycle set-targets`를 쓴다. 전체를 한 번에 바꾸고, 바꾼 이력은 DB에 남는다. 바꾼 비중은 다음 계획(리밸런싱 목록, 계획 알림, 예약 주문)부터 쓰이고, 이미 주문 중인 리밸런싱은 시작할 때의 비중으로 끝난다(D-081).
5. 매도는 종목 지정(수량 또는 금액)과 전량 중에서 고른다. 리밸런싱과 전량 매도는 목록을 먼저 보고 확인해야 주문한다.
6. 예약 거래는 리밸런싱 방식, 금액, 거래일을 저장해 둔다. `buycycle run-reservations`가 전날 18시 뒤에는 계획 알림을, 거래일 오전에는 직전 알림 뒤 10분 기다렸다가 주문하고 결과를 알린다. 예약 주문 뒤에는 30초마다 체결을 확인하고, 5분 안에 다 체결되지 않으면 남은 수량을 취소하고 다시 주문한다(최대 2번). 매수만 예약에서 증권사의 주문가능 수량에 맞춰 줄여 샀고 낸 주문이 모두 체결되면, 남은 돈으로 한 번 더 산다(D-104). 끝나면 체결 결과를 알린다. 이 명령을 OS 스케줄러에 등록해야 돈다(아래).
   - 화면 `예약 거래` 탭 한 곳에서 실행기, 정기 매수 요약, 새 예약, 진행 중인 예약을 보고, 끝난 예약(완료·취소 등)은 맨 아래 `끝난 예약`에 접어 둔다(D-092).
   - 실행기 켜기·끄기: `예약 거래` 탭의 `실행기` 카드 스위치나 `buycycle runner on`·`off`(최상단 `runner-on.bat`). 같은 카드에 마지막 실행 시각과 출력이 보인다(D-090). 꺼져 있으면 `run-reservations`는 텔레그램 명령만 처리하고 예약을 실행하지 않는다(직전 알림 뒤 대기 중에 끄면 주문하지 않는다). 모드마다 따로 저장하고 실전은 처음에 꺼져 있다(D-087).
   - 고치기: 거래 전(`예약됨`, `계획 알림 보냄`) 예약은 화면 `예약 거래`의 `진행 중인 예약` 표의 `수정`이나 `buycycle edit-reservation 예약번호 --mode buy --amount N [--date YYYY-MM-DD]`로 방식·금액·거래일을 바꾼다. `--date`를 빼면 거래일은 그대로다. 같은 번호로 `예약됨`으로 돌아가 계획 알림을 다시 보낸 뒤 주문하고, 직전 알림 뒤 대기 중에 고치면 그 실행은 주문하지 않는다. 정기 예약은 매수만으로 그 달 안에서만 옮긴다(D-091).
   - 멈추기: 화면의 예약 취소, `buycycle cancel-reservation 예약번호`, 또는 봇에게 텔레그램 `/cancel 예약번호`. 텔레그램 명령은 `TELEGRAM_CHAT_ID` 대화에서 온 것만 받고, 실행기가 돌 때(시작할 때와 직전 알림 뒤 대기 중 15초마다) 읽어 처리한 뒤 결과를 답한다. 전날 밤에 보낸 `/cancel`은 거래일 아침 실행이 시작할 때 처리된다. 모르는 `/` 명령(오타 등)에는 쓸 수 있는 명령을 답한다(D-078).
   - 추가매수: 봇에게 텔레그램 `/buy 금액`(예: `/buy 1000000`)을 보내면 실행기가 처리할 때 다음 영업일 매수만 예약을 만들고 예약 번호와 `멈추려면 /cancel N`을 답한다. 확인 버튼 대신 예약의 계획 알림과 직전 알림, 10분 기다림이 확인 단계다. 거래일은 실행기가 처리한 날의 다음 영업일이다(예: 평일 20시 실행 뒤에 보내면 다음 날 아침 실행이 처리해 그다음 영업일에 산다)(D-084).
   - 다시 하기: 현금 부족 등으로 주문 전에 실패한 임의 예약은 이체한 뒤 봇에게 텔레그램 `/retry 예약번호`를 보내면 같은 번호가 `예약됨`으로 돌아간다. 장중이면 그 실행에서 계획·직전 알림 뒤 주문하고, 장이 끝났으면 다음 영업일에 한다. 주문이 나간 뒤 실패한 예약과 정기 예약은 받지 않는다(정기 예약은 주문 전 실패를 스스로 다시 한다)(D-099).
7. 정기 매수: `run-reservations`가 매달 첫 영업일에 매수만 리밸런싱 예약을 스스로 만든다. 금액은 `config/.env`의 `MONTHLY_AMOUNT`(기본 1500000, 0이면 끔)다. 정기 예약을 취소하면 그 달은 건너뛰고 그 달 금액을 이월한다. 주문이 나가기 전에 실패하거나 주문이 모두 거부·취소되어 한 주도 사지 못하면 같은 달 안에서 다음 영업일에 다시 한다(D-102). 거래일에 주문하지 못한 예약은 다음 실행이 그날 더 주문할 수 없는 시각이면 다음 영업일로 옮기고 알리며, 아직 주문할 수 있으면 바로 늦게 실행한다. 정기 예약을 말일까지 못 하면 실패로 끝내고 그 달 금액을 이월한다(D-077). 현금이 모자라면 알림이 "이체 확인"으로 시작한다.
   - 계획 알림 끝의 `⏸ 연속 미매수: 종목 N번째`는 이번까지 N번의 정기 매수에서 이어서 사지 않은 종목이다(목표보다 많이 들고 있는 종목). 실패한 달도 세고, 목표에 나중에 넣은 종목은 넣은 날 뒤부터 센다. 같은 날 임의 예약은 정기 매수 뒤에 주문한다(D-079).
   - 이월: 정기 매수가 끝나면 "월 금액 − 매수 체결 금액"을 이월 장부(DB `carry_entries`)에 남기고, 다음 정기 매수는 월 금액에 이월액을 더해 산다. 알림에 둘을 나눠 적는다(D-071).
   - 거래정지이거나 시세를 받지 못한 종목은 리밸런싱에서 빼고 나머지 종목의 목표 비중을 늘려 다시 계산한다. 뺀 종목과 이유를 계획과 알림에 적는다.
   - 응답이 끊겨 "확인 필요"가 된 주문은 체결 확인 때 그날 주문 내역과 대조한다. 찾으면 그 주문번호로 이어 가고, 같은 종목·수량의 모르는 주문이 여럿이면 고르지 않고 "확인 필요"로 두며(D-098), 25초가 지나도 없으면 "주문 없음 확인"으로 바꿔 재주문할 수 있게 한다. 예약 실행은 이 재주문을 스스로 한다.
   - 주문 뒤 실패: 주문이 나간 뒤 실패한 예약은 확인할 때까지 멈춘다. 체결을 다시 조회한 뒤 남은 금액을 이월할지(`buycycle resolve-reservation 예약번호 --carry`, 임의 예약은 그대로 끝냄) 다음 영업일 매수만 예약으로 다시 살지(`--rebuy`) 고른다. 화면 예약 거래 표의 확인 버튼도 같다. 실패 알림과 `buycycle reservations`에 방법이 나온다. 실행이 끊겨 `주문 중`으로 10분 넘게 멈춘 예약은 다음 실행이 이어받는다. 산 것이 없으면 다시 예약하고, 같은 날 낸 주문이 있으면 체결 확인과 재주문을 이어서 하며, 지난 날의 주문이 끝나지 않았으면 실패로 닫아 확인을 기다린다(D-080, D-103).
8. 오류: 명령이 실패하면 stderr에 원인을 출력하고 `data/logs/buycycle.log`(`LOG_PATH`)에 남긴다. 예상하지 못한 오류는 오류 종류와 추적 정보까지 남긴다. 스케줄러가 부르는 `run-reservations`는 실행 줄도 로그에 남기고, 실패하면 알림을 보낸다. 실패한 예약은 멈춘 단계(계획 알림, 직전 알림, 주문, 체결 확인)와 원인을 `buycycle reservations`와 화면 예약 표에 남긴다.

명령줄에서도 같은 일을 한다 (`uv run buycycle --help`).

| 명령 | 내용 |
|---|---|
| `uv run buycycle balance` | 잔고, 예수금(D+2), 주문가능금액, 매도가능수량, 종목별·합계 매입금액과 평가손익·수익률 |
| `uv run buycycle buy 069500 --amount 300000` | 금액으로 시장가 매수 (내림 수량) |
| `uv run buycycle sell 069500 --quantity 3` | 종목 지정 매도 (`--amount 금액`도 가능) |
| `uv run buycycle targets` | 목표 비중 (%와 만분율) |
| `uv run buycycle set-targets 069500=6000 360750=4000` | 목표 비중 전체를 바꿈. 비중은 만분율, 합계 10000. 다음 계획부터 반영 |
| `uv run buycycle rebalance --mode both` | 리밸런싱 목록(지금·주문 뒤·목표 비중)과 확인 문자열 출력. `--mode buy --amount 금액`(매수만), `--mode sell [--amount 금액]`(매도만), `--mode both [--amount ±금액]`(매수+매도). `--confirm 문자열`을 붙이면 주문 |
| `uv run buycycle sell-all` | 전량 매도 목록과 확인 문자열 출력. `--confirm 문자열`을 붙이면 주문 |
| `uv run buycycle orders` | 최근 주문과 체결 목록 |
| `uv run buycycle fill 주문번호` | 체결 확인 |
| `uv run buycycle cancel 주문번호` | 미체결 수량 전부 취소 |
| `uv run buycycle reorder 주문번호` | 취소된 수량을 한 번 다시 시장가 주문 |
| `uv run buycycle plan --amount 1500000` | 매수만 리밸런싱 계획을 출력하고 알림으로 보냄 (주문 없음) |
| `uv run buycycle reserve --mode buy --amount 1500000` | 예약 거래 등록. `--date YYYY-MM-DD`(기본 다음 영업일), `--mode`와 `--amount`는 `rebalance`와 같다 |
| `uv run buycycle reservations` | 예약 거래 목록 |
| `uv run buycycle edit-reservation 예약번호 --mode buy --amount 2000000` | 거래 전 예약의 방식·금액·거래일(`--date`) 수정. 계획 알림을 다시 보냄 |
| `uv run buycycle cancel-reservation 예약번호` | 대기 중 예약 취소 |
| `uv run buycycle resolve-reservation 예약번호 --carry` | 주문 뒤 실패한 예약 확인. `--carry`는 남은 금액 이월(임의 예약은 그대로 끝냄), `--rebuy`는 못 산 금액을 다음 영업일에 다시 매수 |
| `uv run buycycle runner [on\|off]` | 예약 실행기 상태 보기, 켜고 끄기 (처음 값: 모의 켜짐, 실전 꺼짐) |
| `uv run buycycle run-reservations` | 예약 실행 (스케줄러용) |

예약 거래 스케줄러 등록 (Windows, 매일 20시, 평일 9시부터 15시까지 20분마다, 로그온 2분 뒤, 놓친 실행은 켜진 뒤 실행, D-076·D-099·D-105). 장중 간격은 텔레그램 명령(`/retry` 등)을 읽고 끊긴 실행을 이어받기 위해서다. `uvw`는 콘솔 창 없이 실행하므로 출력은 `data/logs/buycycle.log`나 화면 `예약 거래`의 `실행기` 카드에서 본다. 이미 등록했으면 아래를 다시 실행하면 바뀐다:

```powershell
$action = New-ScheduledTaskAction -Execute (Get-Command uvw).Source -Argument "run buycycle run-reservations" -WorkingDirectory "C:\_wb\Buycycle"
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$logon.Delay = "PT2M"
$market = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 09:00
$market.Repetition = (New-ScheduledTaskTrigger -Once -At 09:00 -RepetitionInterval (New-TimeSpan -Minutes 20) -RepetitionDuration (New-TimeSpan -Hours 6)).Repetition
$market.Repetition.StopAtDurationEnd = $false
$triggers = @(New-ScheduledTaskTrigger -Daily -At 20:00; $market; $logon)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "Buycycle run-reservations" -Action $action -Trigger $triggers -Settings $settings -Force
```

## 문서

- [구현 계획](docs/plan.md): 단계별 구현 계획
- [완료 기준](docs/acceptance.md): 기능별로 무엇이 보이고 어떻게 동작하면 완료인지
- [실전 전환 체크리스트](docs/live-checklist.md): 실전 주문을 켜기 전에 채울 합격 조건 (D-030)
- [작업 로그](docs/log.md): 수행한 모든 작업의 기록
- [의사결정 기록](docs/decisions.md): 결정의 근거
- [메모리 목차](memory/memory.md): 주제별 기록 모음

## 작업 규칙

문서화 규칙은 [.claude/rules/documentation.md](.claude/rules/documentation.md)를 따른다.
