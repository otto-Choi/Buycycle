---
name: verify-buycycle
description: Buycycle(KIS ISA ETF 자동매수)의 실제 웹 화면(React)과 `buycycle` 명령을 격리된 DB로 띄워 조회·매수·매도·체결 확인을 사용자처럼 실행하고 증거를 남긴다. 화면이나 명령, 서비스, 증권사 연결을 바꾼 뒤 "실제로 되는지" 보여야 할 때 쓴다. 단위 테스트만으로 끝내지 않을 때.
---

# Buycycle 검증

사용자가 만지는 면은 두 가지다. 주 화면은 `frontend/`의 React 화면이 `src/buycycle/api/app.py`의 API를 부르는 구조이고, 같은 기능을 명령줄 `buycycle`(`src/buycycle/jobs/cli.py`)로도 쓴다. API와 명령 둘 다 `services`만 부르므로 같은 DB를 쓰면 한쪽에서 낸 주문이 다른 쪽에 보인다.

모든 조작은 `.claude/skills/verify-buycycle/scripts/verify.py` 한 스크립트로 한다. 저장소 최상단에서 `uv run python`으로 실행한다(가상환경의 uvicorn과 buycycle을 쓴다). 화면 빌드에 pnpm이 필요하다(`pnpm --dir frontend install`을 한 번 해 둔다). 기능별 절차는 [features/README.md](features/README.md)에 있다.

## 안전 규칙
- 항상 모의투자다. 스크립트가 `TRADING_MODE=paper`를 강제한다. 실전(`TRADING_MODE=live`, D-085)은 이 스킬로 띄우지 않는다. 실전 조회·주문 확인은 사용자가 [실전 전환 체크리스트](../../../docs/live-checklist.md)대로 한다.
- 증권사는 둘 중 하나다.
  - `--broker fake`(기본): 키도 네트워크도 쓰지 않는 가짜 증권사다. 현금 1,000만원에 보유 종목이 없고(`--holdings`로 처음 보유를 줄 수 있다), 매수해도 보유가 늘지 않는다.
  - `--broker kis`: 사용자의 KIS 모의계좌다. 매도와 리밸런싱은 이 계좌로만 확인할 수 있다. 사용자가 모의계좌 매매 시험을 허락했지만, 주문이 실제 모의 잔고를 바꾼다.
- 사용자가 띄운 화면(`uv run poe ui`, 포트 8501)과 `data/buycycle.db`는 건드리지 않는다. 이 스크립트가 띄운 실행만 조작한다.
- `config/.env*`과 `data/` 파일은 읽지 않는다(권한 설정이 막는다). 키는 앱이 `config/.env.paper`에서 직접 읽는다.

## Launch
```
uv run python .claude/skills/verify-buycycle/scripts/verify.py launch --broker fake
uv run python .claude/skills/verify-buycycle/scripts/verify.py launch --broker kis --port 8598
```
- `pnpm --dir frontend run build`로 화면을 빌드한 뒤 빈 실행 폴더 `.cache/verify-buycycle/runs/<실행ID>/`에 새 DB와 백업 폴더를 만든다. DB 마이그레이션은 앱이 시작할 때 코드에서 적용한다.
- `--holdings 069500=1000,360750=20`으로 fake 증권사의 처음 보유 수량을 준다(fake 전용, 앱에는 `FAKE_HOLDINGS`로 넘어가 화면 서버와 `cli`가 같은 보유로 시작한다). 비중이 벗어난 현황이나 매도할 보유가 필요할 때 쓴다.
- `--targets 경로`로 새 DB가 처음 가져올 목표 비중 CSV를 고른다. 기본은 `config/targets.csv`다. 그 뒤로는 DB가 원본이라 화면 `목표 비중`이나 `cli -- set-targets`로 바꾼다.
- 포트(기본 8599)에 이미 무언가 떠 있으면 거부한다.
- 준비 기준은 두 가지이고, 둘 다 통과해야 `준비됨: http://127.0.0.1:<포트>`가 출력된다.
  - `GET /api/info`가 200이다(서비스 조립까지 된 것).
  - 같은 DB로 `buycycle balance`가 exit 0이다. 이것으로 DB 생성, 서비스 조립, 증권사 연결(kis면 토큰 발급)을 확인한다.
- 실패하면 원인 로그 경로와 정리 명령을 출력한다. 그 명령으로 꼭 정리한다.
- 여러 실행이 동시에 떠 있을 수 있다. `--port`와 실행 ID가 다르면 된다.
- 단, 같은 KIS 모의계좌를 두 실행이 동시에 매매하면 안 된다. 리밸런싱·전량 매도의 확인 문자열이 서로의 주문 때문에 어긋난다.

## Doctor
```
uv run python .claude/skills/verify-buycycle/scripts/verify.py doctor [--run 실행ID]
```
- 다섯 항목을 읽기만 하고 확인한다.
  - 띄운 프로세스가 살아 있는가
  - health가 ok인가
  - 포트 주인이 이 실행의 자손 프로세스인가
  - DB 파일이 있는가
  - 실행할 때와 같은 커밋인가
- 하나라도 `NO`면 exit 1이다. 화면이 이상하면 먼저 이것을 돌린다.
- 커밋하지 않은 코드 수정은 이 검사로 알 수 없다. `src/`를 고쳤으면 stop한 뒤 다시 launch한다(서버는 코드를 다시 읽지 않고 서비스를 프로세스에 캐시한다). `frontend/`만 고쳤으면 `pnpm --dir frontend run build` 뒤 페이지를 새로 고치면 된다.

## Drive
**화면**은 Claude Code 내장 브라우저 도구(`mcp__Claude_Browser__*`)로 조작한다.
1. `tabs_create`로 새 탭을 열고 `navigate`로 `http://127.0.0.1:<포트>`를 연다. 왼쪽 메뉴 위에 `모의투자` 표시(회색 점)가 보이면 준비된 것이다. 메뉴는 `#account`처럼 주소로 바로 연다.
2. `find "<보이는 글자>"`로 ref를 얻는다. 버튼, 탭, 입력칸의 이름이 그대로 핸들이다(예: `잔고 조회`, `시세 조회`, `매도 미리보기`, `목록대로 전량 매도`, `주문 1번 체결 확인`). 좌표 대신 ref를 쓴다.
3. 입력칸은 `read_page filter=interactive`로 ref를 얻어(`textbox`, 숫자 칸은 `spinbutton`) `triple_click` 뒤 `type`으로 채우고, 버튼은 `computer left_click ref`로 누른다. 숫자 칸은 칸을 벗어날 때 값이 반영되므로 `form_input`을 쓰지 않는다.
4. 누른 뒤에는 결과 글자(`주문 N번:` 등)가 나올 때까지 `find`를 되풀이한다. 정해진 시간만큼 sleep하지 않는다.

**명령**은 같은 DB로 돌리고 출력을 증거로 남긴다. 명령 목록은 `README.md`에 있다.
```
uv run python .claude/skills/verify-buycycle/scripts/verify.py cli -- balance
uv run python .claude/skills/verify-buycycle/scripts/verify.py cli -- buy 069500 --amount 300000
uv run python .claude/skills/verify-buycycle/scripts/verify.py cli -- fill 1
```
`cli`는 buycycle의 exit 코드를 그대로 돌려준다. Git Bash에서는 한글 출력이 깨지므로 PowerShell로 실행하거나 앞에 `PYTHONIOENCODING=utf-8`을 붙인다. 증거 파일은 어느 쪽이든 UTF-8이다.

화면의 표는 일반 HTML 표라 `get_page_text`와 `find`에 행이 나온다. 표 전체 내용은 `db`와 `cli -- orders`, `cli -- reservations`로도 대조한다.

선택지(`매수만`/`매도만`/`매수+매도`, 매도 창의 `수량`/`금액`)는 라디오 버튼이다. 고르지 않은 쪽의 버튼은 그려지지 않으므로 `find`에도 나오지 않는다.

## Evidence
- 증거는 `.cache/verify-buycycle/evidence/<실행ID>/`에 번호를 붙여 쌓는다.
  - `cli`: 명령, exit 코드, stdout, stderr를 저장한다.
  - `db`: `orders` 테이블을 읽기 전용으로 덤프한다.
  - `stop`: `server.log`, `notifications.log`, `buycycle.log`(명령 실패 원인과 `run-reservations` 실행 줄)를 복사해 둔다.
  - 알림은 텔레그램 대신 실행 폴더의 `notifications.log`로 간다(`NOTIFIER=file`). 실행 중에는 `.cache/verify-buycycle/runs/<실행ID>/notifications.log`를 읽는다.
- 화면 증거는 직접 저장한다. 행동 전후로 `get_page_text`를 실행해 그 내용을 Write 도구로 같은 폴더의 `NN-screen-<기능>-<before|after>.txt`에 쓴다. `NN`은 그 순간 폴더의 파일 수 + 1이다(`cli`, `db`와 같은 규칙이라 번호가 겹치지 않는다).
  - 스크린샷(`computer screenshot`)은 대화에만 남고 파일로 남지 않으므로 보조 자료다.
- 증명 기준:
  - 실제 사용자 경로로 한다. 화면 버튼이나 `buycycle` 명령을 쓰고, 서비스 함수나 `/api/...`를 직접 부르지 않는다.
  - 행동과 결과 상태를 둘 다 남긴다.
  - 부수효과를 다른 경로로 확인한다. 화면에서 낸 주문은 `db`와 `cli -- orders`로, 매도는 `cli -- balance`의 보유·매도가능수량 변화로 확인한다.
  - fake 증권사는 증권사 경계 대신 쓰는 가짜다. 화면, 서비스, DB, 주문 규칙(시간, 중복 방지, 확인 문자열)은 진짜로 돈다. 하지만 KIS 요청과 응답 형식은 확인하지 못한다. 증권사 연결을 바꿨으면 `--broker kis`로 확인한다.

## Cleanup
```
uv run python .claude/skills/verify-buycycle/scripts/verify.py stop [--run 실행ID]
```
- 기록한 PID와 그 자식만 끝낸다(`taskkill /T`). 프로세스 이름으로 죽이지 않는다.
- 실행 폴더(DB, 백업)를 지우고 증거 폴더는 남긴 채 그 목록을 출력한다.
- 실패한 시도 뒤에도 매번 실행한다.
- KIS 모의계좌의 주문은 되돌릴 수 없다. 검증으로 산 종목이 남으면 그렇다고 보고한다.

## Helpers
- `scripts/verify.py`: 하위 명령은 `launch`, `doctor`, `cli`, `db`, `stop`이다. `uv run python .claude/skills/verify-buycycle/scripts/verify.py <하위명령> --help`로 인자를 본다.
- `.cache/`는 git에서 무시되므로 실행 폴더와 증거가 저장소를 더럽히지 않는다.
