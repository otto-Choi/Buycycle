# 작업 로그

수행한 모든 수정과 작업을 시간순으로 기록한다. 최신 항목을 맨 아래에 추가한다.

형식: `## YYYY-MM-DD` 아래에 `- 작업 내용` 한 줄씩.

## 2026-11-17
- GitHub 원격(`otto-Choi/Buycycle`, main) 연결, 로컬 git 초기화
- 디렉토리 구조 생성: docs, data, input, output, memory, .claude/{rules,skills}
- `.gitignore`, `.gitkeep` 추가
- `memory/memory.md` 인덱스 생성, `CLAUDE.md`에서 참조
- 프론트/백엔드 분리 구조로 개편: `frontend/src/components`, `backend/src/{api,models}`, `package/` 제거
- `docs/log.md`, `docs/decisions.md` 생성
- `.claude/rules/documentation.md` 생성 (log, decisions, memory 작성 규칙)
- `.claude/settings.json`(권한: .env 읽기 차단, Stop 훅), `.claude/hooks/check-log.sh` 추가
- `.claude/agents/code-reviewer.md`, `.mcp.json`(빈 설정), `.claude/rules/{frontend,backend}.md`(paths frontmatter) 추가
- `docs/decisions.md`에 D-003(Stop 훅으로 log 강제) 추가
- 불필요한 `docs/.gitkeep` 삭제, `README.md` 추가
- `docs/plan.md` 작성(구현 계획), `README.md`와 `CLAUDE.md`에 프로젝트 설명 추가
- Stop 훅을 Claude의 Edit/Write 기준으로 변경(mark-pending.sh, check-log.sh, settings.json), D-004 추가, plan.md의 ISA 결정 번호를 D-005로 조정
- mark-pending.sh의 stdin 처리 버그 수정
- mark-pending.sh를 stdin 직접 읽는 방식으로 재수정 후 테스트 통과
- 훅 테스트 입력 문제(echo의 백슬래시 처리)를 확인하고 printf로 재검증, 통과
- 훅 테스트를 python으로 생성한 JSON 입력으로 재검증
- 예시로 만든 `.claude/agents/code-reviewer.md` 삭제 (현재 불필요)
- `docs/claude-workflow.md` 작성(Sonnet/Opus 운영, compact·handoff 절차, 예정 훅), `docs/decisions.md`에 D-006 추가. 훅과 설정은 구현하지 않음
- `.claude/rules/coding-style.md`(주석 규칙) 작성, `docs/decisions.md`에 D-007 추가
- `.gitignore`에 `docs/reference/` 추가. `docs/plan.md` 개편(기술 스택·뼈대를 1단계로 앞당김, 매수 계산 알고리즘 구체화, 자동/수동 구분과 체결 기록, 미체결 재시도, 연간 납입한도는 추후 방향으로 이동). handoff 관련 내용 제거. `docs/decisions.md`에 D-005, D-008~D-010 추가
- 로그 훅과 `.claude/hooks/` 제거, `settings.json`은 권한 설정만 남김. `documentation.md`의 로그 규칙을 기능 단위 기록으로 변경. D-011 추가
- 매수량 계산을 1주씩 한계 개선 매수(절대금액 오차)로 변경: `docs/plan.md` 2단계 개편, D-012 추가
- 훅·하네스 잔여물 정리: `.claude/.log-pending`, 빈 `.mcp.json` 삭제, README의 .claude 설명 수정
- 기술 스택 확정(D-013)과 프로세스 분리·OS 스케줄러·LLM 미사용(D-014) 반영: `docs/plan.md`(1·7단계, 추후 방향), README, CLAUDE.md 갱신

## 2026-11-30
- 개발 도구 확정과 Streamlit 전환(D-015), 모듈 분리 구조(D-016), 구현은 명시적 요청 시에만(D-017) 반영: `docs/plan.md`(Context, 1·7·8·9단계, 추후 방향), README, CLAUDE.md 갱신
- `memory/working-rules.md` 추가, `memory/memory.md` 목록 갱신
- 구현 단계 조정(D-018): 서비스 정리 단계를 대시보드에 통합해 0∼9단계로 재구성, 5단계에 명령 기반 정지 추가, 단계별 결정 시점과 사용자 준비물 표 추가, 3·4단계 경로를 새 구조로 수정

## 2026-12-03
- 기획서 검토 질문(구현 전 필수 14개, 추후 8개)을 사용자와 인터뷰로 확정해 D-019∼D-030 추가, `docs/plan.md`(결정 시점 표, 1·2·3·4·5·6·7·8·9단계, 추후 방향)와 README 갱신
- `decisions.md`의 D-005를 번호 순서에 맞게 D-004 다음으로 이동(내용 변경 없음)
- 빈 `frontend/`와 `.claude/rules/frontend.md` 삭제(D-020)
- 핵심 기능 13개의 완료 기준 문서 `docs/acceptance.md` 작성, 초안의 가정을 인터뷰로 확정해 D-031∼D-034 추가
- 1단계 프로젝트 뼈대 구성: `backend/` uv 프로젝트(패키지 `buycycle`, core/services/jobs/ui 골격), `TRADING_MODE` 설정 클래스와 테스트, ruff·mypy·pytest 설정, 통합 검사 명령 `uv run poe check` 추가(D-035∼D-037). 빈 `backend/src/api/`, `backend/src/models/` 삭제, `.gitignore`에 도구 캐시 추가, `.claude/rules/backend.md` 작성
- 한 종목 매수 세로 조각 구현(D-038∼D-040): KIS 모의투자 클라이언트(현재가, 시장가 매수, 일별 체결 조회, 토큰 DB 캐시), 가짜 증권사, 주문·토큰 테이블과 Alembic 첫 마이그레이션, 매수 서비스(시간 창, 중복 요청 방지, 주문 전 DB 백업), Streamlit 화면. requests, SQLAlchemy, Alembic, Streamlit, tzdata 추가. `.env.example`, `uv run poe ui`/`migrate` 작업, `.gitignore`와 Claude 읽기 금지에 `data/*.db` 추가
- 1.5단계 남은 항목: KRX 휴장일 판단(`holidays` 추가, D-041), 미체결 취소와 취소 수량 재주문, 텔레그램·파일 알림과 주문 직전 알림(D-042), 잔고·주문가능금액·당일 주문 목록 조회와 페이지 처리
- 2∼8단계 구현(D-043∼D-045): 매수 계획 계산(`build_plan`)과 목표 비중 CSV·DB(이력 포함), 계획·직전·체결 알림 메시지, 실행·주문·이월 장부 테이블과 주문 실행 엔진(정지, 부분 체결 재주문, 상태 불명 확인, 금액 상한, 이월), 임의 매수와 예약·취소, 작업 명령 `buycycle`(notify-plan, run, buy, cancel, stop, resolve, status 등)과 Windows 작업 스케줄러 등록 스크립트, Streamlit 대시보드(현황, 목표 비중, 임의 매수, 이력, 단일 종목 시험 주문). `docs/operations.md` 추가
- 모의 계좌 정리용 전량 매도 명령 `buycycle sell-all`(모의 전용, 목록 확인 후 확인 문자열로 실행, D-047)과 연결 확인 명령 `buycycle check` 추가
- 목표 비중 정리 명령 `buycycle rebalance`(차이분만 매매가 기본, `--all`은 전량 매도 후 재매수, 장외 요청은 다음 장 예약, D-048). 중간에 만든 `reset-paper`와 1회 예약 스크립트는 이 명령으로 대체해 삭제. PowerShell 스크립트를 BOM 포함 UTF-8로 저장

## 2026-12-04
- 반복된 실수를 검사로 강제(D-049): `docs/decisions.md` 추가 전용·번호 순서와 `.ps1` BOM 검사(`backend/tests/test_repo_rules.py`), GitHub Actions에서 `uv run poe check` 실행, `CLAUDE.md`에 규칙과 강제 수단 표 추가
- 문서 규칙을 검사로 전환(D-050): import-linter 계약(`uv run poe imports`, `poe check`에 포함), ruff `FIX`·`ERA`·`PGH` 규칙, 한계·이후 작업 주석 문구 금지 테스트. `CLAUDE.md` 규칙 표 갱신
- 구현 코드 전부 삭제(D-051): `backend/src/buycycle/` 구현과 테스트, `alembic.ini`, `scripts/register-tasks.ps1`, 런타임 의존성 제거. 검사 도구와 문서는 유지, import 계약용 빈 계층 패키지만 남김
- 구조 변경(D-052): `backend/`의 uv 프로젝트를 저장소 최상단으로 이동(`src/`, `tests/`, `pyproject.toml`), env 파일을 `config/`로 이동하고 읽기 금지 목록에 추가, CI·검사 테스트·문서 경로 갱신
- 최상단 정리(D-053): 도구 캐시를 `.cache/`로 모으고 `.python-version`을 `requires-python`으로 대체, README 구조도 갱신
- 폴더 정리(D-054): `input/` 파일을 `config/`로, `output/` 로그를 `data/logs/`로 옮기고 두 폴더 삭제, `.gitignore` 정리
- 구조·문서 정합성 점검: `docs/operations.md` 삭제(D-055), 실전 키 파일 미리 생성 허용(D-056), `docs/plan.md` 구현 현황과 README 갱신
- 문서 경로 검사 추가(D-057): 문서가 없는 폴더를 가리키면 `uv run poe check` 실패, `CLAUDE.md` 규칙 표 갱신
- 구현 요청 없는 코드 편집 차단 훅 추가(D-058): `.claude/hooks/implementation_gate.py`, `.claude/settings.json` 훅 설정, 판정 테스트, `CLAUDE.md` 규칙 표 갱신
- CI 액션 버전 갱신: `actions/checkout@v7`, `astral-sh/setup-uv@v10.4.2`(Node.js 24 기반, 이 액션은 주 버전 태그가 없어 전체 버전으로 지정)로 올려 Node.js 20 지원 종료 경고 해소
- 한 종목 매수 세로 조각 재구현(D-059): c6eb5f2의 시세 조회, 수량 계산, 시장가 매수, 체결 확인, DB 저장, Streamlit 화면을 `src/buycycle/`로 복원하고 env 경로를 `config/`로 변경, 런타임 의존성과 `uv run poe ui` 작업 추가, `CLAUDE.md` 모의투자 기본값 규칙을 테스트로 연결
- KIS 호출 간격 1초와 `EGW00201` 재호출(최대 5번, D-060), 거부·확인 필요 주문을 화면에서 오류·경고로 표시. 모의계좌 실시험: 069500 1주 시장가 매수가 접수, 체결 확인(89,402원), DB 저장까지 화면에서 동작. 30만원(3주) 주문은 모의 주문가능금액 부족(40250000)으로 거부
- 파일 사본·잔여 파일 검사 추가(D-061): `data/`·`config/`의 알 수 없는 파일과 최상단의 추적되지 않은 파일이 있으면 `uv run poe check` 실패, 모르는 버전 DB는 설정 오류로 안내, 구현 차단 훅이 `/pstack:correct`를 요청으로 인정. `CLAUDE.md` 규칙 표 갱신
- 조회(잔고, 주문가능금액, 매도가능수량)와 매도(종목 지정, 리밸런싱 매도, 전량 매도) 모듈 범위 결정(D-062)
- 조회와 매도 구현(D-062, D-063): KIS 잔고·주문가능금액 조회와 시장가 매도, 리밸런싱 매도 수량 계산(`core/rebalance/sells.py`), 매도 서비스와 목표 비중 파일 읽기, 주문 테이블을 `orders`로 바꾸고 매수·매도 구분 추가, 화면에 잔고와 매도(종목 지정, 리밸런싱, 전량) 추가, `buycycle` 명령(balance, sell, rebalance-sell, sell-all, fill), 조회 연결 끊김 1회 재전송. 모의계좌 실시험: 잔고 조회, 069500 1주 지정 매도 체결, 리밸런싱 매도 2종목(411060 45주 체결, 453850 318주 부분 체결), 전량 매도 4종목 접수(3종목 체결, 453850 부분 체결), 이미 쓴 확인 문자열 재사용 거부
- 화면과 명령의 기능 맞춤(D-064): `buycycle buy`, `buycycle orders` 추가, 주문(POST)은 새 연결로 보냄. 모의계좌 실시험: 명령 매수 3종목 체결, 금액 지정 매도(360750 12주) 체결, 명령 리밸런싱 매도(069500 3주) 체결, 화면 전량 매도 2종목. 첫 시도에서 278530 주문이 쉬던 연결로 나가 응답 없이 끊겼고(확인 필요, 증권사 미도달), 고친 뒤 30초 쉬고 다시 내 체결
- 토큰 발급도 `_send`로 보내고, `KisPaperClient`에서 `_session`을 `_send` 밖에서 쓰면 검사 실패. 쉬던 연결 끊김이 조회(D-063)와 주문(D-064)에서 따로 터진 뒤 마지막 우회 경로를 막음
- 검증 스킬 `.claude/skills/verify-buycycle/` 추가: `scripts/verify.py`(launch, doctor, cli, db, stop)로 격리된 DB의 화면 서버와 명령을 띄우고 증거를 `.cache/verify-buycycle/evidence/`에 남김, 기능 지도 5개(잔고, 매수, 종목 지정 매도, 리밸런싱·전량 매도, 주문과 체결). fake 증권사로 매수 기능을 화면과 명령에서 실행해 증명
- 리밸런싱 옵션과 수량 계산 모듈 결정(D-065): 매수만, 매도만(금액 지정), 매수+매도(± 금액)를 한 계산의 옵션으로 두고 수량 계산을 `core/rebalance/quantity.py` 한 파일로 합치기로 함. 서비스 전체 흐름을 TLA+ 상태도로 검토(장 마감까지 일부만 팔리면 판 돈이 남는 경로, 정기 매수의 장 마감 뒤 주문 확인 빈칸 발견)
- 리밸런싱 세 옵션 구현(D-065, D-066): `core/rebalance/quantity.py`에 매수만·매도만·매수+매도 계산(`sells.py` 합침), `services/rebalance.py`에 목록(지금·주문 뒤·목표 비중)과 확인 뒤 주문, 매수+매도는 매도 체결을 기다렸다가 새 잔고로 매수. 화면 `리밸런싱` 구역과 `buycycle rebalance` 명령 추가, `rebalance-sell`과 매도의 리밸런싱 탭 삭제. 모의계좌 목록 확인(장 마감 뒤): 매수+매도로 5종목 모두 목표 비중 ±0.5%p 안
- 1.5단계 나머지와 3단계, 예약 거래 구현(D-067, D-068): KRX 휴장일 판단(`holidays`, `config/market-holidays.txt`), 텔레그램·파일 알림을 모든 주문 경로에 연결(직전 알림 실패 시 주문 안 함, 결과·체결 변경 알림), 미체결 취소(KIS VTTC0013U)와 취소 수량 1회 재주문, 계획 알림(`buycycle plan`, 화면 버튼), 리밸런싱 예약 거래(`reserve`, `reservations`, `cancel-reservation`, `run-reservations`, 화면 `예약 거래` 구역, DB 0003). 테스트는 알림을 파일로 보내고, 검증 스킬도 실행 폴더의 `notifications.log`로 보내 증거로 남김
- 월 정기 매수와 자동 체결 확인 구현(D-069): `run-reservations`가 그 달 정기 예약(`MONTHLY_AMOUNT`, 매수만)을 만들고, 주문 전 실패는 같은 달 다음 영업일로 미룸. 예약 주문 뒤 30초 간격 체결 확인, 5분 뒤 미체결 취소와 재주문(최대 2번), 체결 결과 알림. 결과·체결 알림을 주문 한 줄씩(아이콘, 종목, 수량, 상태, 체결 금액)과 체결 합계로 바꿈. DB 0004(`reservations.monthly_key`)

## 2026-12-05
- 금액 상한 경고와 오류 보고 구현(D-070): 1회 상한(`MAX_SINGLE_RUN_AMOUNT`)을 넘는 주문은 막지 않고 직전·계획 알림에 경고, 매수만 예약의 체결 금액이 예약 금액을 넘으면 체결 결과에 경고. 모든 직전 알림이 예상 금액을 받도록 `Alerts.before_order`에 금액 인자 필수. 명령 실패 원인을 stderr와 `data/logs/buycycle.log`에 남기고, `run-reservations` 실패는 알림. 예약의 예상하지 못한 오류는 단계와 원인을 적어 실패로 닫음
- 나머지 자금 관리 구현(D-071): 정기 매수 이월 장부(DB 0005 `carry_entries`, 투입 금액 = 월 금액 + 이월액, 취소한 달은 월 금액 이월), 현금 부족 알림을 "이체 확인"으로 시작, 거래정지·시세 없는 종목을 리밸런싱에서 빼고 비중 재계산, 응답 끊긴 주문을 KIS 당일 주문 내역(종목·매수매도별)과 대조해 이어 가거나 `주문 없음 확인`으로 바꿔 재주문(예약 실행은 자동)
- 전체 코드 리뷰 지적 10건 수정: 정기 매수에서 체결이 확인되지 않은 주문이 남으면 이월을 기록하지 않음, 2분 넘게 `주문 중`으로 남은 주문을 당일 주문 내역과 대조, 매수+매도의 매도 뒤 조회 실패는 매수 없이 결과 알림으로 끝냄, KIS 당일 주문 내역을 모든 쪽 읽음, 토큰 만료 시각을 못 읽으면 증권사 오류로 처리, 가짜 증권사 주문 내역을 날짜로 거름, 결과 알림 실패를 로그에 남김, 4096자 넘는 알림 줄을 나눠 보냄, pstack 플러그인 설정을 개인 설정(`.claude/settings.local.json`)으로 옮김
- 반복 실수 2종을 검사로 막음: 문구의 시각을 숫자로 적어 상수와 어긋남(전날 20시)은 `src/` 문자열의 `N시`·`N분`·`N초` 금지와 상수 기반 문구(`clock_text`, `ORDER_WINDOW_TEXT`, `PLAN_ALERT_TEXT`, `ORDER_STEP_TEXT`)로, 가짜 증권사가 `Broker` 인자를 무시함(find_orders의 매수·매도, 날짜)은 모든 인자 사용 검사로. 가짜 증권사는 `today`가 있으면 체결 조회도 날짜로 거르고, 지점이 다르면 취소를 거부
- 테스트 정리와 주문 상태 전이표: 서비스 테스트와 겹치는 화면·명령 테스트 3개, 라이브러리가 보장하는 설정 테스트 2개, 가치 낮은 테스트 2개 삭제, 규칙 검사의 자체 확인 테스트 7개를 각 검사에 합침(177 → 163). 주문 상태별 복구 방법과 다음 상태를 `status_rule` 한 곳에 두고(새 상태를 분류하지 않으면 mypy 실패), 체결 확인·취소·재주문 가능 여부와 리밸런싱 체결 대기를 표에서 꺼내 씀. 상태 변경은 `set_status`가 표에 없는 전이를 거부
- 화면을 FastAPI + React(Astryx)로 이전(D-072): `src/buycycle/api/`(서비스를 그대로 부르는 HTTP API, 127.0.0.1·JSON 전용), `frontend/`(Vite + TypeScript, 메뉴 6개: 잔고, 매수, 매도, 리밸런싱, 예약 거래, 주문과 체결), API 명세 `frontend/openapi.json`에서 화면 타입 생성과 최신 여부 검사, Astryx 규칙·`tsc`·`oxlint`를 `uv run poe check`와 CI에 추가, Streamlit 화면과 의존성 삭제, 로그 시작 함수를 `services/logs.py`로 옮김, 검증 스킬을 새 화면에 맞춤(netstat 출력 해석 오류 수정). fake 증권사로 화면에서 잔고 조회, 시세 조회, 리밸런싱 목록, 예약과 취소를 확인(토요일이라 주문은 시간 밖 거부까지만)
- 화면 2단계(D-073): 첫 화면 `현황`(금액 타일, 지금·목표 비중 차트, 자산 구성 도넛, 정기 매수·이월·예약, 종목별 비중 표, 최근 주문)과 API `GET /api/overview`(서비스 `RebalanceService.weights`, 보유와 목표의 합집합), 리밸런싱 목록에 지금·주문 뒤·목표 비중 차트, 주문·예약 표의 상태를 색 점과 이름으로, 입력 줄을 카드로 묶음, 주문 표의 열 합침(주문 `수량 × 조회가`, 체결 `수량 · 금액`)과 늘 모의투자인 모드 열 삭제. `astryx-themes.ts`를 LF로 고정(`.gitattributes`, Windows 체크아웃의 CRLF가 Astryx 검사를 깨뜨림). 보유 종목을 넣은 fake 증권사로 현황·리밸런싱 차트, 툴팁, 라이트·다크 모드, 주문 표를 화면에서 확인
- 예금 비교와 표 줄바꿈 정리(D-074): 자산 구성을 도넛으로, 증권사에 일별 종가 조회(`get_daily_closes`, KIS 기간별시세 130일씩, fake는 평일 가격), `PerformanceService`(체결 기록 → 날짜별 보유·투입 원금·평가금액, 잔고와 다르면 경고)와 `GET /api/performance`, 현황의 예금 비교 카드(연이율·세후 선택, 투입 원금·지금 평가·예금이었다면·차이, 선 그래프). 모든 표를 `FitTable`(열 너비 = 글자 실제 폭)로 바꾸고 `Table` 직접 사용을 린트로 막음. 6개월 체결 기록을 넣은 fake로 그래프·연이율·세후 전환, 1100px·1400px에서 모든 표의 줄바꿈 없음을 확인
- 반복 실수 2종을 검사로 막음: 화면 표 머리글·라벨·제목이 검증 기능 파일에 없으면 실패(`test_screen_labels_are_in_feature_map`, 주문 표 `주문 시각` 열 누락 사례), 추적되지 않은 파일 검사를 `.claude/` 바로 아래까지 넓힘(`.claude/launch.json` 사례)
- 텔레그램 `/cancel 예약번호`로 예약 거래 멈춤(D-075): `TelegramInbox`(getUpdates, 내 chat id만), 예약 실행기가 시작할 때와 직전 알림 뒤 대기 중 15초마다 명령을 읽어 취소하고 답함, 직전 알림에 멈추는 방법 추가. Windows 작업 스케줄러에 `Buycycle run-reservations` 등록(매일 20시, 평일 9시 20분)
- 실전 전환 합격 체크리스트(`docs/live-checklist.md`, D-030): 모의 월 사이클 2회, 실전 준비, 실전 1주 매수, 자동 매수 켜기. 구현 현황을 2026-12-05 기준으로 갱신
- 예약 실행기를 로그온 2분 뒤에도 돌림(D-076): README 스케줄러 등록 명령에 로그온 트리거, `uv` 전체 경로, 배터리에서도 실행을 넣고 이 PC의 작업을 같은 명령으로 다시 등록
- 놓친 예약 알림(D-077): 그날 주문할 수 없는 시각의 `run-reservations`가 거래일이 지난 대기 예약을 다음 영업일로 옮기고 알림, 정기 예약은 말일까지 못 하면 실패와 그 달 금액 이월. 기능 파일 `reservations.md`에 `missed` 추가
- 모르는 텔레그램 명령에 쓸 수 있는 명령으로 답함(D-078): `/`로 시작하는 다른 글(`/cancle`, `/start`)에 사용법 답장
- 정기 계획 알림의 연속 미매수 종목과 같은 날 정기 매수 먼저(D-079): `OrderService.bought_codes`로 지난 정기 매수 체결 종목을 읽어 `⏸ 연속 미매수: 종목 N번째`, 예약 실행기는 정기 예약을 임의 예약보다 먼저 주문
- 주문 뒤 실패 확인(D-080): `run-reservations`가 2시간 넘게 `주문 중`인 예약을 끊긴 실행으로 닫음(주문 없던 정기 예약은 다음 영업일, 나머지는 실패), 주문이 나간 뒤 실패한 예약을 `ReservationService.resolve`로 확인(주문·재주문 체결을 다시 조회하고 이월 또는 다음 영업일 다시 매수 예약, `일부 완료`로 닫음). `buycycle resolve-reservation N --carry|--rebuy`, `POST /api/reservations/{번호}/resolve`, 예약 거래 표의 확인 버튼과 배너, 실패 알림과 예약 목록의 확인 안내. 기능 파일 `reservations.md`에 `stale-ordering`, `resolve` 추가
- 목표 비중 DB와 편집(D-081): DB 0006(`target_sets`, `target_weights`, 저장마다 새 묶음), 표가 비면 `config/targets.csv`를 한 번 가져오고 그 뒤로 읽지 않음, `TargetService`(검사 한 곳, `load_targets` 대신), `GET`·`PUT /api/targets`, 화면 메뉴 `목표 비중`(% 편집, 줄 추가·삭제, 합계와 남은 비중, 100%일 때만 저장, 저장 토스트, 서버 오류 띠)과 현황 `종목별 비중`의 `목표 비중 편집` 링크, `buycycle targets`와 `set-targets`. 매수+매도의 매도 뒤 매수 계산도 시작할 때 읽은 비중을 씀. fake 증권사로 화면 편집·합계 100% 아닐 때 저장 꺼짐·중복 종목 거부·저장·새로 고침 뒤 유지·리밸런싱 목록 반영과 명령을 확인. 기능 파일 `targets.md` 추가
- 매수+매도 리밸런싱 제안(D-082): 비중이 목표와 5%p(`SUGGEST_BOTH_GAP`) 이상 다르면 현황 `비중: 지금과 목표` 카드에 안내 띠(`GET /api/overview`의 `rebalance_suggestion`, 지금 비중), 매수만 계획 알림에 `⚖️` 한 줄(이번 매수 뒤 비중, 주식이 없던 계좌는 뺌). 검증용 fake 보유 설정 `FAKE_HOLDINGS`와 `verify.py launch --holdings`. fake 증권사로 제안이 뜨는 보유와 뜨지 않는 보유의 현황을 화면에서 확인
- 매수량 오차 기준 측정(D-083): 저장소 목표·가격 1만∼10만원·매수 50만∼500만원·보유 세 가지 600건에서 상대 오차가 매수 뒤 가장 큰 비중 차이를 키움(137 대 83건, 평균 1.839 대 1.918%p)을 확인하고 절대 오차를 유지. 비교를 `tests/test_quantity.py`에 남김
- 텔레그램 `/buy 금액`(D-084): 예약 실행기가 다음 영업일 매수만 예약을 만들고 `멈추려면 /cancel N`으로 답함, 금액이 잘못되면 사용법 답장, 모르는 명령 답에 `/buy` 추가
- PR #19~#26 리뷰 지적 수정: 이월은 예약을 `주문 중`에서 옮기는 데 성공한 실행만 기록(끊긴 실행 정리와 원래 실행이 겹쳐도 한 번), 연속 미매수가 재주문 체결을 산 것으로 보고 실패한 달도 세며 목표에 나중에 넣은 종목은 넣은 날부터 셈(`TargetService.targeted_since`), 종목코드 검사를 전체 일치로(끝 줄바꿈 거부)
- 반복 실수 2종 정리: 이월 장부를 예약 상태 변경과 같은 트랜잭션에서만 쓰게 구조로 막음(`CarryRepository.add` 삭제, `ReservationRepository.move(carry=...)`), PR #19~#27이 모두 CI 완료 전에 병합되어 main 브랜치 보호(필수 검사 `check`, 관리자 포함)와 자동 병합 허용을 켬

## 2026-12-06

- 화면 실행 파일 `scripts/ui.bat`: `uv run poe ui`를 실행하고 서버가 응답하면 브라우저로 화면을 한 번 연다(5분 동안 응답이 없으면 열지 않음)
- 화면 문구와 금액 칸: 예약 표 버튼은 `예약 취소`·`남은 금액 이월`처럼 번호 없이 보이고(접근성 이름은 `예약 N번 …`), 리밸런싱·예약의 금액 칸은 입력을 마치면 천 단위 쉼표로 표시(`AmountInput`)
- 화면 차트: 현황 `비중: 목표와의 차이`를 목표 대비 차이(%p) 막대로 바꿈(많이 든 종목은 오른쪽 주황, 적게 든 종목은 왼쪽 파랑, 옆에 지금·목표), 목표 비중 화면에 입력대로 바뀌는 `비중 구성` 도넛(가운데 합계, 모자란 몫은 `남은 비중`)
- 잔고 화면: 마지막 조회 잔고를 DB(`account_snapshots`, 마이그레이션 0007)에 저장해 탭을 열면 바로 보여 주고 `새로 조회`로만 증권사에 묻는다. 매수·매도 메뉴를 없애고 잔고 표의 종목(보유+목표)마다 `매수`·`매도` 창을 두었으며 주문 뒤 잔고를 새로 조회한다. 전량 매도는 잔고 화면 아래로 옮김
- 종목명: KIS 종목정보파일(`kospi_code.mst.zip`, 키 없이 받음)을 증권사의 종목 목록으로 쓰고, 저장된 잔고 이름을 먼저 쓰는 `StockNameService` 한 곳에서 이름을 찾는다. 잔고·현황·리밸런싱·알림과 주문 표(`이름` 열), 목표 비중 화면(`종목명` 열, 도넛)에 이름이 나온다
- 실전 준비(D-085): KIS 클라이언트를 모의·실전 환경 값으로 나눠 한 클래스(`KisClient`)로, `TRADING_MODE=live`는 `config/.env.live` 키로 실전 조회만, `LIVE_ORDERS=true`까지 있어야 주문(꺼지면 직전 알림 단계와 클라이언트에서 거부), 실전 DB·백업 분리(`data/buycycle-live.db`, `data/backup-live/`), 화면 띠 `실전투자 (조회만, 주문 꺼짐)`
- RP 표시(D-086): 실전 계좌의 원화 RP 평가금액을 투자계좌자산현황(`CTRP6548R`)에서 읽어 잔고 화면(`RP 평가금액`), 현황 `자산 구성` 도넛, `buycycle balance`에 표시하고 잔고 저장본에 저장(마이그레이션 0008). RP 매도 주문 API가 없어 매수 전 RP 매도는 사용자가 직접 한다
- 주문 목록 체결 따라잡기: 화면·명령에서 바로 낸 매수는 접수 뒤 체결 확인이 없어 `접수(미체결)`·`부분 체결`로 남았다(12-04 주문 21번이 사흘간 부분 체결). 주문 목록을 읽을 때 끝나지 않은 주문의 체결을 먼저 다시 조회한다(조회 실패는 저장 상태 그대로)
- KIS 원장 초당 거래건수 초과(`EGW00215`): 같은 모의계좌를 여러 프로세스가 함께 조회하면 나와 정기 예약 주문 단계가 실패했다(12-07 시험). 조회(GET)는 `EGW00201`처럼 다시 보내고, 주문은 원장까지 간 요청이라 다시 보내지 않는다

## 2026-12-07

- 실전 미체결 취소: 실전 일별 체결 조회는 취소를 원주문 줄의 취소 수량이 아니라 별도 줄(`orgn_odno`)로 알려, 취소한 주문이 `접수`로 남았다. 원주문 줄에서 주문 수량 − 체결 − 잔량 − 거부를 취소 수량으로 본다(실전 하한가 지정가 1주 매수→취소로 확인)
- 예약 실행기 스위치(D-087): 화면 `예약 거래`의 `예약 실행기`와 `buycycle runner [on|off]`, `GET`/`PUT /api/runner`. 모드별 DB에 저장(마이그레이션 0009)하고 처음 값은 모의 켜짐, 실전 꺼짐. 꺼지면 텔레그램 명령만 처리하고, 직전 알림 뒤 대기 중에 끄면 주문하지 않는다
- 실전 전환 체크리스트(D-088): 실제 12월 사이클과 압축 6달 시험으로 1단계를 채우고, 실전 조회·1주 매수·매도·취소 결과를 2·3단계에 적음
- 구현 요청 확인 훅(`implementation_gate`) 제거: 훅과 테스트, 규칙 표 줄, `memory/working-rules.md`를 지우고 mypy 대상에서 `.claude/hooks`를 뺌
- 화면 패키지 관리자 pnpm 전환(D-089): `pnpm-lock.yaml`(버전 그대로 가져옴), `packageManager`, `pnpm-workspace.yaml`(esbuild만 설치 스크립트 허용), poe·검증 스크립트·CI·문서의 명령을 pnpm으로. npm·npx·`package-lock.json`이 다시 생기면 `test_frontend_uses_only_pnpm`이 실패
- 더블클릭 실행 파일을 최상단으로: `scripts/ui.bat`을 `ui.bat`으로 옮기고(`scripts/` 삭제), 예약 실행기를 켜는 `runner-on.bat` 추가. `.bat`은 `.gitattributes`로 CRLF 고정
- 예약 실행기 탭(D-090): 화면 `예약 실행기`(`#runner`)에 스위치(예약 거래 화면에서 옮김), 모드·상태, 마지막 실행 시각과 출력, 정기 매수 요약, 진행 중인 예약 표. `run-reservations`가 끝날 때 마지막 실행을 DB에 남기고(마이그레이션 0010) `buycycle runner`도 보여 줌
- 예약 수정(D-091): 거래 전 예약의 방식·금액·거래일을 같은 번호로 고치고 `예약됨`으로 되돌림(계획 알림 다시). `buycycle edit-reservation`, `PUT /api/reservations/{id}`, 화면 `예약 거래`·`예약 실행기` 표의 `수정` 창. 정기 예약은 매수만으로 그 달 안에서만
- 예약 탭 통합(D-092): `예약 실행기` 탭을 없애고 `예약 거래` 맨 위에 실행기·정기 매수 카드, 그 아래 `새 예약`, `진행 중인 예약` 표, 맨 아래 접힌 `끝난 예약 (N건)`
- 주문 예정 시각과 모드 표시(D-093): 예약 화면 `진행 중인 예약` 위에 주문 예정 시각 안내(`ORDER_TIME_TEXT`), 맨 위 모드 띠를 없애고 왼쪽 메뉴 위에 모드 표시(실전 주문 켜짐 초록·깜빡임, 조회만 노랑, 모의 회색)
- 잔고 수익률(D-094): KIS 매입금액(`pchs_amt`)을 읽어 잔고 저장본에 남기고(마이그레이션 0011) 잔고 화면 표·요약과 `buycycle balance`에 매입금액, 평가손익, 수익률(이익 빨강, 손실 파랑)
- 현황에 평가손익 타일(수익률 칩, 매입금액)과 종목별 비중 표의 수익률 열 (D-094)
- 현황 프라이빗 모드(D-095): 스위치를 켜면 금액·수량을 감추고 수익률과 비중만 보인다. 성과 카드는 수익률 타일과 그래프로 바뀐다
- 수익률·프라이빗 모드 리뷰 수정: 프라이빗 모드의 성과 경고에서 주식 수를 감춤(`mismatch_codes`), 저장소가 막혀도 현황이 뜸, % 축 눈금 반올림, 수익률 부호·색을 반올림 값으로, 0은 부호 없이(화면·CLI 같게), CLI 합계 줄에 매입금액을 모르는 종목 제외를 표시
- 손익 계산 한 곳으로(D-096): 서버 `gain_of`가 종목별·합계 손익과 수익률을 계산하고 잔고 응답의 `gains`·`total_gain`으로 화면과 명령이 같이 쓴다. 화면의 매입금액 계산을 막는 저장소 검사 추가

## 2026-12-09
- 전체 범위 재점검: 주석 0건 삭제, 전체 코드 리뷰 10건 보고. 반복 실수 두 가지를 검사로 막음: 화면의 부호 붙이기를 `signedPercent` 한 곳으로(`-0.0%p` 수정), 예약 상태 분류를 `stage_of` 한 곳으로 모으고 API 상태를 enum 타입으로 내보냄

## 2026-12-12
- 예약 리뷰 수정: 수정할 때 거래일을 비우면 그대로 둠, 계획 알림 사이 취소·수정된 예약은 직전 알림과 주문을 하지 않음, 다른 실행이 끝낸 예약에 실패 알림을 또 보내지 않음, 정기 예약 동시 생성은 하나만 만들고 계속함, 실행기가 돌지 않아 건너뛴 달을 실패로 남기고 알림(D-097)
- 응답이 끊긴 주문 대조 수정(D-098): 예전 날짜의 같은 주문번호 때문에 나간 주문을 없다고 보던 것을 그날 주문끼리만 비교하도록 고침, 짝이 여럿이면 `확인 필요`로 두고 후보 번호를 메모에 적음

## 2026-12-23
- 텔레그램 `/retry 예약번호`(D-099): 주문 전에 실패한 임의 예약을 같은 번호로 되살려 장중이면 그 실행에서 주문. 스케줄러를 장중 5분마다로 바꿈(README 등록 명령)
- 매수 수량 맞추기(D-100): 매수 주문을 급한 종목부터 내고, 주문 직전 증권사 주문가능 수량에 맞춰 줄임. 가짜 증권사도 매수하면 현금이 줄고 넘치는 매수를 거부

## 2026-12-25
- 새해 첫 거래일 주문 시각(D-101): KRX가 10시에 여는 새해 첫 거래일에는 예약 실행을 10시부터, 주문을 10시 30분부터 한다. 9시 30분에 내면 개장 전에 세 번 취소되고 1월 정기 매수가 2월로 밀렸다
- 한 주도 못 산 정기 매수 다시 하기(D-102): 주문이 모두 거부되거나 미체결로 취소된 정기 매수는 이월하지 않고 같은 달 다음 영업일에 다시 한다. 한 주도 체결되지 않고 끝난 주문만 있는 실패는 주문 전 실패로 다룬다
- 끊긴 실행 이어받기(D-103): `주문 중`에 멈춘 예약을 10분 뒤 다음 실행이 이어받아 체결 확인·재주문을 끝내고 이월까지 남긴다. 잠들었다 깬 실행은 주문을 더 내지 않는다
- 남은 돈으로 추가 매수(D-104): 매수만 예약이 주문가능 수량에 맞춰 줄여 샀고 모두 체결되면, 예약에서 남은 돈으로 한 번 더 산다
- 스케줄러 장중 간격을 5분에서 20분으로, 콘솔 창 없이 실행(D-105): README 등록 명령을 `uvw`와 20분 간격으로 바꿈
