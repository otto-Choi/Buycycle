import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARDED = ("src/", "tests/")
REQUEST = re.compile(
    r"구현(?!된|한|되|돼)|고쳐|고치|수정(?!된|한|되)|추가(?!된|한|되)|만들어|바꿔|지워"
    r"|삭제(?!된|한|되)|옮겨|정리(?!된|한|되)|적용(?!된|한|되)"
    r"|\b(?:implement|fix|add|remove|refactor)\b"
    r"|/pstack:correct\b",
    re.IGNORECASE,
)
MESSAGE = (
    "이번 사용자 메시지에 구현 요청이 없어 src/, tests/ 수정을 막았다 "
    "(CLAUDE.md, memory/working-rules.md: 구현은 명시적 요청 시에만). "
    "찾은 문제는 고치지 말고 보고한 뒤 고칠지 물어본다. "
    "사용자가 메시지에서 구현, 수정, 추가, 삭제 등을 직접 요청하면 그 턴에는 허용된다.\n"
)


def is_request(prompt: str) -> bool:
    return REQUEST.search(prompt) is not None


def is_guarded(file_path: str, cwd: Path) -> bool:
    path = Path(file_path)
    if not path.is_absolute():
        path = cwd / path
    try:
        relative = path.resolve().relative_to(ROOT)
    except ValueError:
        return False
    return relative.as_posix().lower().startswith(GUARDED)


def state_file(session_id: str) -> Path:
    base = os.environ.get("BUYCYCLE_GATE_DIR") or ROOT / ".cache" / "implementation-gate"
    return Path(base) / f"{session_id}.txt"


def main() -> int:
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    state = state_file(str(event.get("session_id", "unknown")))
    if "prompt" in event:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text("allow" if is_request(str(event["prompt"])) else "deny", encoding="utf-8")
        return 0
    tool_input = event.get("tool_input", {})
    target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    if not target or not is_guarded(target, Path(str(event.get("cwd", ROOT)))):
        return 0
    if state.exists() and state.read_text(encoding="utf-8") == "allow":
        return 0
    sys.stderr.buffer.write(MESSAGE.encode("utf-8"))
    return 2


if __name__ == "__main__":
    sys.exit(main())
