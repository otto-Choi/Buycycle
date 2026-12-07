---
paths:
  - "frontend/**"
  - "src/buycycle/api/**"
---

# 화면 규칙

- 화면(`frontend/`)은 Astryx 컴포넌트로만 만든다. 컴포넌트 사용법과 금지 사항은 `frontend/AGENTS.md`를 따르고, props는 `pnpm exec astryx component <이름>`으로 읽는다.
- 화면은 `src/buycycle/api/app.py`의 HTTP API만 부른다. 요청과 응답 타입은 `frontend/src/api.ts`의 `api`(openapi-fetch)와 `Schemas`를 쓰고 손으로 쓰지 않는다.
- API를 바꾸면 `uv run poe api-schema`로 `frontend/openapi.json`을 다시 쓴다. 화면 타입(`frontend/src/schema.d.ts`, git 제외)은 `pnpm run types`, `check`, `build`, `dev`가 이 파일에서 만든다.
- 표는 `src/table.tsx`의 `FitTable`로 만든다. 열 너비를 직접 정하지 않는다. 글자가 아닌 셀(상태 점, 버튼)은 `fit`으로 보이는 글자를, `fitAs`로 `status`·`button`을 준다.
- 시각·대기 시간·방식 이름 같은 문구는 화면에 숫자로 적지 않고 `GET /api/info`에서 받는다.
- 화면 검사: `pnpm --dir frontend run check`(타입 생성, `tsc`, `oxlint`, Astryx 규칙). `uv run poe check`에 포함된다.
