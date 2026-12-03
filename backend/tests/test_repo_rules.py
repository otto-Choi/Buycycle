import io
import re
import subprocess
import tokenize
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DECISIONS = "docs/decisions.md"
BOM = b"\xef\xbb\xbf"
DECISION_HEADING = re.compile(r"^## D-(\d{3})\. ", re.MULTILINE)
BANNED_COMMENT = re.compile(r"추후|나중에|단순화|현재는|임시로")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def decision_entries(text: str) -> list[tuple[int, str]]:
    starts = list(DECISION_HEADING.finditer(text))
    ends = [m.start() for m in starts[1:]] + [len(text)]
    return [
        (int(m.group(1)), text[m.start() : end].strip())
        for m, end in zip(starts, ends, strict=True)
    ]


def decision_violations(base: str, current: str) -> list[str]:
    old, new = decision_entries(base), decision_entries(current)
    errors = []
    numbers = [n for n, _ in new]
    if numbers != list(range(1, len(new) + 1)):
        errors.append(f"번호가 D-001부터 1씩 증가하지 않는다: {numbers}")
    for number, body in old:
        match = next((b for n, b in new if n == number), None)
        if match != body:
            errors.append(f"D-{number:03d}가 바뀌었다. 고치지 말고 새 항목을 추가해 참조한다")
    return errors


def base_ref() -> str:
    has_origin = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "origin/main"], cwd=REPO, capture_output=True
    )
    return "origin/main" if has_origin.returncode == 0 else "HEAD"


def test_decisions_are_append_only() -> None:
    base = git("show", f"{base_ref()}:{DECISIONS}")
    current = (REPO / DECISIONS).read_text(encoding="utf-8")
    assert decision_violations(base, current) == []


def test_decision_check_catches_rewrite_and_reorder() -> None:
    base = "## D-001. a\n- 결정: x\n\n## D-002. b\n- 결정: y\n"
    rewritten = base.replace("결정: y", "결정: z")
    reordered = "## D-002. b\n- 결정: y\n\n## D-001. a\n- 결정: x\n"
    assert decision_violations(base, base + "\n## D-003. c\n") == []
    assert decision_violations(base, rewritten) == [
        "D-002가 바뀌었다. 고치지 말고 새 항목을 추가해 참조한다"
    ]
    assert decision_violations(base, reordered)[0].startswith("번호가")


def test_powershell_scripts_are_utf8_with_bom() -> None:
    scripts = git("ls-files", "--", "*.ps1").split()
    missing = [s for s in scripts if not (REPO / s).read_bytes().startswith(BOM)]
    assert missing == [], (
        f"BOM 포함 UTF-8로 저장해야 Windows PowerShell 5.1에서 한글이 깨지지 않는다: {missing}"
    )


def banned_comments(source: str) -> list[str]:
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        f"{tok.start[0]}: {tok.string}"
        for tok in tokens
        if tok.type == tokenize.COMMENT and BANNED_COMMENT.search(tok.string)
    ]


def test_comments_do_not_describe_limits_or_future_work() -> None:
    found = {
        str(path.relative_to(REPO)): hits
        for folder in ("src", "tests")
        for path in (REPO / "backend" / folder).rglob("*.py")
        if (hits := banned_comments(path.read_text(encoding="utf-8")))
    }
    assert found == {}, (
        "구현의 한계나 이후 작업은 주석이 아니라 docs/plan.md나 docs/decisions.md에 쓴다 "
        f"(.claude/rules/coding-style.md): {found}"
    )


def test_banned_comment_check_ignores_strings() -> None:
    source = 'x = "추후"  # 추후 개선\ny = 1  # 외부 API 제약\n'
    assert banned_comments(source) == ["1: # 추후 개선"]
