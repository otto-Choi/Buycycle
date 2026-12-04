import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GATE = REPO / ".claude" / "hooks" / "implementation_gate.py"
spec = importlib.util.spec_from_file_location("implementation_gate", GATE)
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def run_hook(event: Mapping[str, object], state_dir: Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(GATE)],
        input=json.dumps(event, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env={**os.environ, "BUYCYCLE_GATE_DIR": str(state_dir)},
    )


def edit(path: str) -> dict[str, object]:
    return {
        "session_id": "s",
        "cwd": str(REPO),
        "tool_name": "Edit",
        "tool_input": {"file_path": path},
    }


@pytest.mark.parametrize(
    "prompt",
    [
        "아니 테스트 오늘 내로 수행되도록",
        "테스트 준비 끝?",
        "매도계획 기록되어있는거 있을텐데",
        "그건 일단 두고 / 지금 구현된 코드들 전부 설명해줘봐",
    ],
)
def test_questions_and_goals_are_not_requests(prompt: str) -> None:
    assert not gate.is_request(prompt)


@pytest.mark.parametrize(
    "prompt",
    [
        "지금 구현",
        "지금 추가",
        "우선 구현된거 싹 지워",
        "env파일들은 폴더로 옮겨 줘",
        "아니 일단 잠시만\n/pstack:correct",
    ],
)
def test_explicit_requests_unlock(prompt: str) -> None:
    assert gate.is_request(prompt)


def test_blocks_unrequested_code_fix_from_past_session(tmp_path: Path) -> None:
    prompt = {"session_id": "s", "cwd": str(REPO), "prompt": "아니 테스트 오늘 내로 수행되도록"}
    assert run_hook(prompt, tmp_path).returncode == 0

    blocked = run_hook(
        edit(str(REPO / "src" / "buycycle" / "core" / "broker" / "kis.py")), tmp_path
    )

    assert blocked.returncode == 2
    assert "구현 요청이 없어" in blocked.stderr.decode("utf-8")
    assert run_hook(edit(str(REPO / "docs" / "plan.md")), tmp_path).returncode == 0


def test_allows_code_edit_after_explicit_request(tmp_path: Path) -> None:
    run_hook({"session_id": "s", "cwd": str(REPO), "prompt": "지금 구현"}, tmp_path)

    assert run_hook(edit("tests/test_runs.py"), tmp_path).returncode == 0


def test_blocks_code_edit_before_any_prompt_is_recorded(tmp_path: Path) -> None:
    assert run_hook(edit("src/buycycle/config.py"), tmp_path).returncode == 2
