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
├── backend/                   uv 프로젝트 (패키지 buycycle: core, services, jobs, ui)
├── data/                      데이터
├── input/                     입력 파일 (targets.csv, market-holidays.txt)
├── scripts/                   작업 스케줄러 등록 스크립트
├── output/                    산출물
├── docs/                      문서 (작업 로그, 의사결정 기록)
├── memory/                    프로젝트 기록 (memory.md가 목차)
└── .claude/                   Claude Code 설정 (rules, skills)
```

## 개발 명령

`backend/`에서 실행한다. [uv](https://docs.astral.sh/uv/)만 설치되어 있으면 된다.

| 명령 | 내용 |
|---|---|
| `uv sync` | 가상환경과 의존성 설치 |
| `uv run poe check` | 린트, 포맷 확인, 타입 검사, 테스트를 한 번에 실행 |
| `uv run poe format` | 코드 포맷 적용 |
| `uv run poe fix` | 자동 수정 가능한 린트 오류 수정 |
| `uv run poe ui` | Streamlit 화면 실행 (DB는 처음 실행할 때 자동으로 만든다) |
| `uv run poe migrate` | DB 구조를 최신으로 올림 |
| `uv run buycycle --help` | 작업 명령 목록 (정기·임의 매수, 정지, 확인 처리 등) |

## 처음 실행

설정, 목표 비중 등록, 작업 명령, 작업 스케줄러 등록은 [운영 안내](docs/operations.md)를 따른다. 키가 없으면 `.env`에 `BROKER=fake`, `NOTIFIER=file`을 적어 흐름만 확인할 수 있다.

## 문서

- [구현 계획](docs/plan.md): 단계별 구현 계획
- [운영 안내](docs/operations.md): 설정, 작업 명령, 작업 스케줄러 등록
- [완료 기준](docs/acceptance.md): 기능별로 무엇이 보이고 어떻게 동작하면 완료인지
- [작업 로그](docs/log.md): 수행한 모든 작업의 기록
- [의사결정 기록](docs/decisions.md): 결정의 근거
- [메모리 목차](memory/memory.md): 주제별 기록 모음

## 작업 규칙

문서화 규칙은 [.claude/rules/documentation.md](.claude/rules/documentation.md)를 따른다.
