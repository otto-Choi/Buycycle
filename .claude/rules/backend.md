---
paths:
  - "src/**"
  - "tests/**"
  - "pyproject.toml"
---

# 백엔드 규칙

## 의존 방향
- `ui`, `jobs` → `services` → `core` 한쪽으로만 import한다. `config`는 어디서든 import할 수 있다.
- `core`는 `services`, `jobs`, `ui`를 import하지 않는다. `ui`와 `jobs`는 `core`를 직접 import하지 않는다.
- `core/rebalance`는 순수 함수만 두고 `config`도 import하지 않는다.
- 서비스 함수는 Streamlit 객체가 아니라 Python 기본 타입이나 데이터 클래스를 주고받는다.

## 검사
- 작업을 마치기 전에 저장소 최상단에서 `uv run poe check`를 실행해 통과시킨다.
- 포맷 오류는 `uv run poe format`, 자동 수정 가능한 린트 오류는 `uv run poe fix`로 고친다.
- mypy는 strict 모드다. `# type: ignore`와 `Any`는 외부 라이브러리 타입이 없을 때만 쓰고 이유를 주석으로 남긴다.

## 의존성
- 패키지는 그 기능을 쓰는 단계에서 `uv add`로 추가하고 `uv.lock`을 함께 커밋한다.
