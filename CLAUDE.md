@memory/memory.md

# Buycycle

한국투자증권(KIS) Open API로 ISA 계좌의 ETF를 매달 초 목표 비중에 맞춰 자동 매수하는 시스템.
Python, SQLite + SQLAlchemy, Streamlit, OS 스케줄러. uv, pytest, ruff, pydantic-settings. 핵심 로직(core), 서비스(services), 화면(ui)과 작업 명령(jobs)을 분리한다. 월 기본 150만원, 여윳돈 추가 납입 가능. 매수 계획/직전/체결을 텔레그램으로 알림.

- 계획과 단계: [docs/plan.md](docs/plan.md)
- 작업 로그: [docs/log.md](docs/log.md), 의사결정: [docs/decisions.md](docs/decisions.md)
- 주문 관련 코드는 기본값을 항상 모의투자/dry-run으로 둔다. 실전은 명시적 전환만 허용.
- 가장 작은 단위부터 구현하고 단계별로 확장한다.
- 구현은 사용자가 명시적으로 요청할 때만 한다. 그 외에는 의사결정과 문서화만 한다.

## 규칙과 강제 수단

같은 실수를 지적받으면 실수를 고치고 이 표에 규칙을 추가한다. 이미 있는 규칙인데 강제 수단이 없으면 같은 변경에서 검사로 만든다. 검사가 있는 규칙은 `backend/`에서 `uv run poe check`로 확인하며, CI(`.github/workflows/check.yml`)도 같은 명령을 실행한다.

| 규칙 | 강제 수단 |
|------|-----------|
| 거래 모드 기본값은 모의투자 | `backend/tests/test_config.py::test_trading_mode_defaults_to_paper` |
| `docs/decisions.md`의 기존 항목은 고치지 않고, 번호는 D-001부터 1씩 증가 | `backend/tests/test_repo_rules.py::test_decisions_are_append_only` |
| `.ps1`은 BOM 포함 UTF-8로 저장 | `backend/tests/test_repo_rules.py::test_powershell_scripts_are_utf8_with_bom` |
| 린트, 포맷, mypy strict, 테스트 통과 | `uv run poe check`, CI |
| 계층 import 방향 (`.claude/rules/backend.md`) | 규칙만. 위반 사례 없음 |
| 주석 규칙 (`.claude/rules/coding-style.md`) | 규칙만. 판단 사항 |
| 구현은 명시적 요청 시에만 | 규칙만. 판단 사항 |
| `docs/log.md`는 기능 단위로 기록 | 규칙만. 판단 사항 |
