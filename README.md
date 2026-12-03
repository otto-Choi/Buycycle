# Buycycle

한국투자증권(KIS) Open API로 ISA 계좌의 ETF를 매달 초 목표 비중에 맞춰 자동 매수하는 시스템.

- 스택: Python, SQLite + SQLAlchemy, Streamlit, OS 스케줄러 (uv, pytest, ruff, pydantic-settings)
- 정기 매수는 월 150만원(1주 미만 잔액은 다음 달 이월), 여윳돈은 금액을 적어 임의 매수
- 매수는 목표 비중에 부족한 종목부터 채우는 방식(매도 없음)
- 매수 계획, 매수 직전, 체결을 텔레그램으로 알림
- 기본은 모의투자. 실전 전환은 명시적 설정으로만 가능
- 구현 단계는 [docs/plan.md](docs/plan.md) 참고

## 디렉토리 구조

```
Buycycle/
├── README.md, CLAUDE.md       소개, 에이전트 지침
├── pyproject.toml, uv.lock    uv 프로젝트 설정과 잠금 (패키지 buycycle, Python 3.13)
├── src/buycycle/              코드 (core, services, jobs, ui)
├── tests/                     테스트
├── config/                    환경 변수 파일 (.env, .env.paper, .env.live, .env.example)
├── data/                      DB와 백업
├── input/                     입력 파일 (targets.csv, market-holidays.txt)
├── output/                    산출물과 로그
├── docs/                      문서 (계획, 작업 로그, 의사결정 기록)
├── memory/                    프로젝트 기록 (memory.md가 목차)
├── .claude/, .github/         Claude Code 설정, CI
└── .cache/, .venv/            도구 캐시, 가상환경 (git 제외)
```

## 개발 명령

저장소 최상단에서 실행한다. [uv](https://docs.astral.sh/uv/)만 설치되어 있으면 된다.

| 명령 | 내용 |
|---|---|
| `uv sync` | 가상환경과 의존성 설치 |
| `uv run poe check` | 린트, 포맷 확인, 타입 검사, 테스트를 한 번에 실행 |
| `uv run poe format` | 코드 포맷 적용 |
| `uv run poe fix` | 자동 수정 가능한 린트 오류 수정 |

## 처음 실행

구현 코드는 D-051로 모두 삭제했다. [운영 안내](docs/operations.md)는 삭제 전 코드 기준이다.

## 문서

- [구현 계획](docs/plan.md): 단계별 구현 계획
- [운영 안내](docs/operations.md): 설정, 작업 명령, 작업 스케줄러 등록
- [완료 기준](docs/acceptance.md): 기능별로 무엇이 보이고 어떻게 동작하면 완료인지
- [작업 로그](docs/log.md): 수행한 모든 작업의 기록
- [의사결정 기록](docs/decisions.md): 결정의 근거
- [메모리 목차](memory/memory.md): 주제별 기록 모음

## 작업 규칙

문서화 규칙은 [.claude/rules/documentation.md](.claude/rules/documentation.md)를 따른다.
