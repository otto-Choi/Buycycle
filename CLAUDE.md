@memory/memory.md

# Buycycle

한국투자증권(KIS) Open API로 ISA 계좌의 ETF를 매달 초 목표 비중에 맞춰 자동 매수하는 시스템.
Python, SQLite + SQLAlchemy, FastAPI, React(Vite + TypeScript, Astryx), OS 스케줄러. uv, pytest, ruff, pydantic-settings, pnpm. 핵심 로직(core), 서비스(services), API(api)와 화면(`frontend/`), 작업 명령(jobs)을 분리한다. 월 기본 150만원, 여윳돈 추가 납입 가능. 매수 계획/직전/체결을 텔레그램으로 알림.

- 계획과 단계: [docs/plan.md](docs/plan.md)
- 작업 로그: [docs/log.md](docs/log.md), 의사결정: [docs/decisions.md](docs/decisions.md)
- 주문 관련 코드는 기본값을 항상 모의투자/dry-run으로 둔다. 실전은 명시적 전환만 허용.
- 가장 작은 단위부터 구현하고 단계별로 확장한다.

## 규칙과 강제 수단

같은 실수를 지적받으면 실수를 고치고 이 표에 규칙을 추가한다. 이미 있는 규칙인데 강제 수단이 없으면 같은 변경에서 검사로 만든다. 강제 수단은 위에서부터 가능한 것을 고른다: 구조(잘못된 방법이 아예 없게), mypy 타입, ruff 등 린트 규칙, 테스트. 문서 규칙만 두는 것은 사람의 판단이 필요해 검사로 만들 수 없을 때뿐이다. 검사가 있는 규칙은 저장소 최상단에서 `uv run poe check`로 확인하며, CI(`.github/workflows/check.yml`)도 같은 명령을 실행한다.

| 규칙 | 강제 수단 |
|------|-----------|
| 거래 모드 기본값은 모의투자. 실전(`TRADING_MODE=live`)은 조회만 하고, 주문은 `LIVE_ORDERS=true`까지 있어야 나간다. 실전은 DB·백업을 따로 쓰고 가짜 증권사를 쓰지 않는다 (D-085) | `tests/test_config.py::test_trading_mode_defaults_to_paper`, `test_live_mode_keeps_its_own_database_and_backups`, `tests/test_factory.py::test_live_mode_queries_only_until_live_orders_is_on`, `test_live_mode_refuses_the_fake_broker`. 구조: 주문이 꺼지면 `Alerts.before_order`(모든 주문 경로)와 `KisClient`의 주문·취소가 거부한다(`tests/test_order_alerts.py::test_live_query_only_mode_refuses_orders_before_anything_is_sent`, `tests/test_kis_client.py::test_query_only_client_never_sends_orders_or_cancels`) |
| `docs/decisions.md`의 기존 항목은 고치지 않고, 번호는 D-001부터 1씩 증가 | `tests/test_repo_rules.py::test_decisions_are_append_only` |
| `.ps1`은 BOM 포함 UTF-8로 저장 | `tests/test_repo_rules.py::test_powershell_scripts_are_utf8_with_bom` |
| 린트, 포맷, mypy strict, 테스트, 화면 `tsc`(strict)·`oxlint` 통과 | `uv run poe check`, CI |
| 계층 import 방향: `api`/`jobs` → `services` → `core`, `api`/`jobs`의 `core` 직접 import 금지, `core/rebalance`의 `config` import 금지 | import-linter 계약 (`pyproject.toml`의 `[tool.importlinter]`, `uv run poe imports`) |
| `TODO`·`FIXME`·`XXX`·`HACK` 주석, 주석 처리한 코드 금지 | ruff `FIX`, `ERA` |
| 문서(`README.md`, `CLAUDE.md`, `docs/`, `.claude/rules/`, `memory/`)의 경로는 있는 폴더를 가리킨다. 구조를 바꾸면 같은 변경에서 문서도 고친다 (`decisions.md`, `log.md` 제외) | `tests/test_repo_rules.py::test_docs_point_to_existing_folders` |
| 문서의 `buycycle <명령>`, `verify.py cli -- <명령>`은 `src/buycycle/jobs/cli.py`에 있는 명령이다. 명령을 바꾸면 같은 변경에서 문서도 고친다 (`decisions.md`, `log.md` 제외) | `tests/test_repo_rules.py::test_docs_name_existing_cli_commands` |
| 화면·명령의 출력 문구나 동작을 바꾸면 같은 변경에서 `.claude/skills/verify-buycycle/features/`의 해당 기능 파일도 고친다 | 화면 페이지의 표 머리글·라벨·제목이 그 페이지의 기능 파일에 있어야 한다: `tests/test_repo_rules.py::test_screen_labels_are_in_feature_map`(페이지 → 기능 파일은 `PAGE_FEATURES`, 새 페이지는 거기 없으면 실패). 바뀐 동작·지운 문구는 판단 사항(인용 문구 검사는 f-string 조합 때문에 66건 오탐)이라 주기 점검 `/pstack:maintain-verification-skill` |
| 화면·명령·알림 문구의 시각과 대기 시간은 동작을 정하는 상수에서 만든다 (`services/trading_hours.py`의 `clock_text`·`ORDER_WINDOW_TEXT`, `services/reservations.py`의 `PLAN_ALERT_TEXT`·`ORDER_STEP_TEXT`). 화면(`frontend/`)은 `GET /api/info`로 받는다 | `tests/test_repo_rules.py::test_texts_take_times_from_constants`(`src/` 문자열과 `frontend/src/` 줄의 `N시`·`N분`·`N초` 금지) |
| 보유 종목의 손익·수익률(반올림 포함)과 합계는 서버 `services/account.py`의 `gain_of`가 한 번 계산하고, 화면은 `AccountSummary.gains`·`total_gain`을, 명령은 같은 값을 쓴다. 화면에서 매입금액으로 다시 계산하지 않는다 (D-096) | 구조: 화면 응답에 계산된 `Gain`이 들어 있다. `tests/test_repo_rules.py::test_screen_takes_gains_from_the_api`(`frontend/src/`에 `purchase_amount`가 나오면 실패) |
| 화면에서 숫자에 `+` 부호를 붙이는 일은 `frontend/src/api.ts`의 `signedPercent`·`signedWon`만 한다. 반올림한 뒤 부호를 정해 `-0.0%`·`+0.0%p`가 나오지 않게 한다 | `tests/test_repo_rules.py::test_screen_signs_numbers_only_in_api`(`api.ts` 밖에서 `> 0 ? '+'` 꼴이 나오면 실패) |
| 화면의 API 요청·응답 타입은 손으로 쓰지 않고 API 명세에서 만든다 (D-072) | 구조: `frontend/src/schema.d.ts`를 `frontend/openapi.json`에서 생성하고 `openapi-fetch`가 경로·본문·응답을 `tsc`로 검사. `tests/test_api.py::test_frontend_schema_is_current`(API를 바꾸고 `uv run poe api-schema`를 안 하면 실패) |
| 화면은 Astryx 컴포넌트와 토큰으로만 만든다(원시 `<div>`·`<span>`, 인라인 스타일, 직접 쓴 색·px 금지, `frontend/AGENTS.md`) | `frontend/scripts/astryx-purity.mjs`(`astryx doctor --built .`의 경고를 실패로), `pnpm --dir frontend run check` |
| 화면 패키지는 pnpm으로 설치·실행한다(`pnpm --dir frontend …`, `pnpm exec`). 다른 패키지 관리자의 명령과 잠금 파일을 쓰지 않는다 (D-089) | `tests/test_repo_rules.py::test_frontend_uses_only_pnpm`(추적 파일에 다른 패키지 관리자의 명령·잠금 파일이 나오면 실패, 기록 문서 제외). 구조: `frontend/package.json`의 `packageManager`, CI는 `pnpm install --frozen-lockfile` |
| 화면의 표는 `frontend/src/table.tsx`의 `FitTable`로 만든다. 열 최소 너비를 머리글·셀 글자의 실제 폭으로 잡아 한두 글자가 다음 줄로 넘어가지 않게 하고, 좁으면 표가 옆으로 스크롤된다 | 구조 + 린트: `frontend/.oxlintrc.json`의 `no-restricted-imports`(`@astryxdesign/core/Table`의 `Table`·`pixel`·`proportional`은 `table.tsx`에서만) |
| 주문 API는 이 PC에서만 받는다: 127.0.0.1에 붙이고, 다른 `Host`와 JSON 아닌 본문은 거부 (D-072) | `tests/test_api.py::test_only_local_hosts_are_served`, `test_form_posts_are_not_read_as_json` |
| `FakeBroker`는 `Broker`의 모든 인자를 KIS처럼 쓴다(날짜, 매수·매도, 지점). 날짜를 쓰려면 `today`를 넘긴다(앱은 넘기고, 없으면 하루짜리 가짜) | `tests/test_repo_rules.py::test_fake_broker_uses_every_broker_argument` |
| 주문 상태마다 복구 방법(체결 확인, 주문 내역 대조, 종료)과 다음 상태는 `services/orders.py`의 `status_rule` 한 곳에서 정하고, 상태 변경은 `set_status`로 한다 | mypy: `status_rule`의 `assert_never`(새 상태를 분류하지 않으면 실패), 끝나지 않은 상태는 `Open(recovery, ...)`라 복구 방법 없이 쓸 수 없음. `set_status`가 표에 없는 전이를 거부 |
| 사용자에게 하는 답과 보고는 한국어로 쓴다 | `.claude/settings.json`의 `"language": "korean"` |
| 에이전트 셸의 Python은 UTF-8로 입출력한다. 명령마다 `PYTHONIOENCODING`을 붙이지 않는다 | `.claude/settings.json`의 `env`(`PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`), `tests/test_repo_rules.py::test_agent_shell_prints_korean_as_utf8` |
| `# type: ignore`는 오류 코드를 지정 | ruff `PGH003`, mypy strict(쓸모없는 ignore) |
| 구현의 한계나 이후 작업을 말하는 주석(추후, 나중에, 단순화, 현재는, 임시로, 아직) 금지 | `tests/test_repo_rules.py::test_comments_do_not_describe_limits_or_future_work` |
| 코드가 하는 일을 반복하는 주석 금지, `type: ignore`의 이유 주석 (`.claude/rules/coding-style.md`, `backend.md`) | 규칙만. 판단 사항 |
| KIS HTTP 요청(토큰 발급 포함)은 `KisClient._send`로만 보낸다. 쉬던 연결이 끊기는 처리가 거기에만 있다 (D-063, D-064) | `tests/test_kis_client.py::test_only_send_touches_the_http_session` |
| 예약 상태마다 대기·실행 중·끝남·취소를 `services/reservations.py`의 `stage_of` 한 곳에서 정하고, 상태 목록(`PENDING`, 끝난 정기 매수 등)은 `statuses_in`으로 만든다. 화면은 API의 `ReservationStatus`·`OrderStatus` 타입으로 상태별 표시를 정한다 | mypy: `stage_of`의 `assert_never`(새 상태를 분류하지 않으면 실패, 모듈을 불러올 때도 실패). `tsc`: `frontend/src/status.ts`의 `Record<Schemas['ReservationStatus'], …>`·`Record<Schemas['OrderStatus'], Tone>`(화면이 새 상태를 빠뜨리면 실패) |
| 이월 장부(`carry_entries`)는 예약 상태를 옮긴 쪽만 쓴다. 상태 변경에 실패한 실행(끊긴 실행 정리와 겹친 원래 실행 등)은 이월을 남기지 않는다 | 구조: `ReservationRepository.move(carry=Carry(...))`가 상태 변경과 같은 트랜잭션에서만 쓰고, `CarryRepository`에는 읽기(`balance`)만 있다. 직접 쓰면 mypy 실패 |
| PR은 CI(`check.yml`)가 통과한 뒤 main에 병합한다. 병합은 `gh pr merge N --merge --auto`로 건다 | GitHub main 브랜치 보호: 필수 검사 `check`, 관리자 포함. 통과 전 병합과 main 직접 푸시는 GitHub가 거부 |
| 모든 주문 경로는 직전 알림에 예상 주문 금액을 넘긴다. 1회 상한 경고가 거기서 붙는다 (D-070) | mypy: `Alerts.before_order`의 `amount`가 필수 인자 |
| `docs/log.md`는 기능 단위로 기록 | 규칙만. 판단 사항 |
| 파일은 정해진 자리에 하나만. 기존 파일과 충돌하면 다른 이름의 사본(예: 새 DB 파일)을 만들지 않고 같은 경로의 파일을 어떻게 할지 묻는다. 최상단과 `.claude/` 바로 아래에 흩어진 파일을 남기지 않는다(예: `.claude/launch.json`) | `tests/test_repo_rules.py::test_data_and_config_hold_only_known_files`(허용 이름은 `src/buycycle/config.py`에서 가져온다), `test_root_has_no_untracked_files`. 코드가 모르는 버전의 DB는 `services/factory.py`가 같은 경로에서 처리하라는 오류로 멈춘다 (`tests/test_factory.py`) |
