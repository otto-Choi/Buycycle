import argparse
import ast
import inspect
import io
import json
import re
import subprocess
import textwrap
import tokenize
from datetime import date
from pathlib import Path
from typing import ClassVar, Protocol

from buycycle.config import (
    HOLIDAYS_FILE,
    LIVE_KEYS_ENV_FILE,
    PAPER_KEYS_ENV_FILE,
    SETTINGS_ENV_FILE,
    TARGETS_FILE,
    Settings,
)
from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.models import Broker
from buycycle.jobs.cli import build_parser

REPO = Path(__file__).resolve().parents[1]
DECISIONS = "docs/decisions.md"
BOM = b"\xef\xbb\xbf"
DECISION_HEADING = re.compile(r"^## D-(\d{3})\. ", re.MULTILINE)
BANNED_COMMENT = re.compile(r"추후|나중에|단순화|현재는|임시로|아직")
DOC_PATH = re.compile(r"`([\w.-]+)/[^`\n]*`")
HISTORY_DOCS = frozenset({"decisions.md", "log.md"})
DOC_COMMAND = re.compile(r"\b(?:buycycle|verify\.py cli --) ([a-z][a-z-]*)")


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
    base = "## D-001. a\n- 결정: x\n\n## D-002. b\n- 결정: y\n"
    rewritten = base.replace("결정: y", "결정: z")
    reordered = "## D-002. b\n- 결정: y\n\n## D-001. a\n- 결정: x\n"
    assert decision_violations(base, base + "\n## D-003. c\n") == []
    assert decision_violations(base, rewritten) == [
        "D-002가 바뀌었다. 고치지 말고 새 항목을 추가해 참조한다"
    ]
    assert decision_violations(base, reordered)[0].startswith("번호가")

    base = git("show", f"{base_ref()}:{DECISIONS}")
    current = (REPO / DECISIONS).read_text(encoding="utf-8")
    assert decision_violations(base, current) == []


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
    source = 'x = "추후"  # 추후 개선\ny = 1  # 외부 API 제약\n'
    assert banned_comments(source) == ["1: # 추후 개선"]

    found = {
        str(path.relative_to(REPO)): hits
        for folder in ("src", "tests")
        for path in (REPO / folder).rglob("*.py")
        if (hits := banned_comments(path.read_text(encoding="utf-8")))
    }
    assert found == {}, (
        "구현의 한계나 이후 작업은 주석이 아니라 docs/plan.md나 docs/decisions.md에 쓴다 "
        f"(.claude/rules/coding-style.md): {found}"
    )


def known_folders() -> set[str]:
    tracked = git("ls-files").split()
    top = {path.split("/")[0] for path in tracked if "/" in path}
    package = {p.name for p in (REPO / "src" / "buycycle").rglob("*") if p.is_dir()}
    return top | package


def missing_folder_paths(text: str, folders: set[str]) -> list[str]:
    return sorted({m.group(0) for m in DOC_PATH.finditer(text) if m.group(1) not in folders})


def test_docs_point_to_existing_folders() -> None:
    text = "`backend/`에서 실행한다. `src/buycycle/config.py`, `core/rebalance`, `/buy 금액`"
    assert missing_folder_paths(text, {"src", "core"}) == ["`backend/`"]

    folders = known_folders()
    docs = [REPO / "README.md", REPO / "CLAUDE.md"]
    docs += [p for p in (REPO / "docs").glob("*.md") if p.name not in HISTORY_DOCS]
    docs += [*(REPO / ".claude" / "rules").glob("*.md"), *(REPO / "memory").glob("*.md")]
    found = {
        str(path.relative_to(REPO)): hits
        for path in docs
        if (hits := missing_folder_paths(path.read_text(encoding="utf-8"), folders))
    }
    assert found == {}, (
        "문서가 없는 폴더를 가리킨다. 구조를 바꿨으면 같은 변경에서 문서 경로도 고친다 "
        f"(기록 문서 {sorted(HISTORY_DOCS)}는 제외): {found}"
    )


def current_docs() -> list[Path]:
    docs = [REPO / "README.md", REPO / "CLAUDE.md"]
    docs += [p for p in (REPO / "docs").glob("*.md") if p.name not in HISTORY_DOCS]
    docs += [*(REPO / ".claude" / "rules").glob("*.md"), *(REPO / "memory").glob("*.md")]
    return docs + list((REPO / ".claude" / "skills").rglob("*.md"))


def cli_commands() -> set[str]:
    parser = build_parser()
    commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return set(commands.choices)


def unknown_commands(text: str, commands: set[str]) -> list[str]:
    return sorted({m.group(0) for m in DOC_COMMAND.finditer(text) if m.group(1) not in commands})


def test_docs_name_existing_cli_commands() -> None:
    text = "`uv run buycycle rebalance-sell`, `verify.py cli -- plan`, `buycycle sell 069500`"
    assert unknown_commands(text, {"sell", "rebalance"}) == [
        "buycycle rebalance-sell",
        "verify.py cli -- plan",
    ]

    commands = cli_commands()
    found = {
        str(path.relative_to(REPO)): hits
        for path in current_docs()
        if (hits := unknown_commands(path.read_text(encoding="utf-8"), commands))
    }
    assert found == {}, (
        f"문서가 없는 buycycle 명령을 안내한다. 명령은 {sorted(commands)}다 "
        f"(src/buycycle/jobs/cli.py). 명령을 바꿨으면 같은 변경에서 문서도 고친다: {found}"
    )


NPM_USE = re.compile(r"\bnpm\b|\bnpx\b|package-lock\.json")
NPM_ALLOWED = frozenset(
    {"docs/decisions.md", "docs/log.md", "frontend/pnpm-lock.yaml", "tests/test_repo_rules.py"}
)


def npm_uses(text: str) -> list[str]:
    return sorted({m.group(0) for m in NPM_USE.finditer(text)})


def test_frontend_uses_only_pnpm() -> None:
    assert npm_uses("`npm --prefix frontend ci`, `npx astryx`, pnpm, `pnpm exec`") == ["npm", "npx"]

    assert not (REPO / "frontend" / "package-lock.json").exists(), (
        "frontend/package-lock.json이 생겼다. 화면은 pnpm으로 설치한다(D-089): "
        "파일을 지우고 `pnpm --dir frontend install`"
    )
    found = {
        name: hits
        for name in git("ls-files").splitlines()
        if name not in NPM_ALLOWED
        and (path := REPO / name).is_file()
        and (hits := npm_uses(path.read_text(encoding="utf-8", errors="ignore")))
    }
    assert found == {}, (
        "화면 패키지 관리자는 pnpm이다(D-089). npm·npx 대신 `pnpm --dir frontend …`, "
        f"`pnpm exec`를 쓴다(기록 문서는 제외): {found}"
    )


def test_agent_shell_prints_korean_as_utf8() -> None:
    env = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))["env"]
    assert (env.get("PYTHONUTF8"), env.get("PYTHONIOENCODING")) == ("1", "utf-8"), (
        "Windows 기본 cp949로는 Python이 한글·기호 출력에서 UnicodeEncodeError를 내거나 깨진다. "
        ".claude/settings.json의 env에 PYTHONUTF8=1, PYTHONIOENCODING=utf-8을 둔다"
    )


SQLITE_SIDE_FILES = ("-journal", "-wal", "-shm")


def allowed_data_names() -> set[str]:
    names = {".gitkeep", "logs"}
    for mode in ("paper", "live"):
        settings = Settings(_env_file=None, trading_mode=mode)
        database = settings.database_path.name
        names |= {settings.backup_dir.name, database}
        names |= {database + suffix for suffix in SQLITE_SIDE_FILES}
    return names


def allowed_config_names() -> set[str]:
    examples = {Path(path).name for path in git("ls-files", "config").split()}
    names = {
        SETTINGS_ENV_FILE.name,
        PAPER_KEYS_ENV_FILE.name,
        LIVE_KEYS_ENV_FILE.name,
        TARGETS_FILE.name,
        HOLIDAYS_FILE.name,
    }
    return names | examples


def unknown_names(present: set[str], allowed: set[str]) -> list[str]:
    return sorted(present - allowed)


def test_data_and_config_hold_only_known_files() -> None:
    present = {"buycycle.db", "buycycle-mvp.db", "buycycle-before-mvp-20261204.db", "logs"}
    assert unknown_names(present, allowed_data_names()) == [
        "buycycle-before-mvp-20261204.db",
        "buycycle-mvp.db",
    ]

    found = {
        folder: hits
        for folder, allowed in (("data", allowed_data_names()), ("config", allowed_config_names()))
        if (hits := unknown_names({p.name for p in (REPO / folder).iterdir()}, allowed))
    }
    assert found == {}, (
        "data/, config/에는 코드가 가리키는 파일만 둔다. 기존 파일과 충돌하면 다른 이름의 사본을 "
        f"만들지 말고 같은 경로의 파일을 지우거나 옮길지 사용자에게 묻는다: {found}"
    )


HARDCODED_TIME = re.compile(r"\d+\s*(?:시|분|초)")
TEXT_TOKENS = (tokenize.STRING, tokenize.FSTRING_MIDDLE)


def hardcoded_times(source: str) -> list[str]:
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        f"{tok.start[0]}: {tok.string}"
        for tok in tokens
        if tok.type in TEXT_TOKENS and HARDCODED_TIME.search(tok.string)
    ]


def hardcoded_screen_times(source: str) -> list[str]:
    lines = enumerate(source.splitlines(), start=1)
    return [f"{number}: {line.strip()}" for number, line in lines if HARDCODED_TIME.search(line)]


def test_texts_take_times_from_constants() -> None:
    screen = "a\n  {`최대 1분 대기`}\n{`최대 ${info.fill_wait_minutes}분`}"
    assert hardcoded_screen_times(screen) == ["2: {`최대 1분 대기`}"]
    before_fix = 'print(f"{describe_reservation(r)}. 전날 20시 계획 알림, 거래일 오전 주문")\n'
    assert hardcoded_times(before_fix) == ["1: . 전날 20시 계획 알림, 거래일 오전 주문"]
    assert hardcoded_times('x = f"전날 {clock_text(EVENING_START)} 뒤"\n') == []

    found = {
        str(path.relative_to(REPO)): hits
        for path in (REPO / "src").rglob("*.py")
        if (hits := hardcoded_times(path.read_text(encoding="utf-8")))
    }
    found |= {
        path: hits
        for path in git("ls-files", "frontend/src").split()
        if (hits := hardcoded_screen_times((REPO / path).read_text(encoding="utf-8")))
    }
    assert found == {}, (
        "문구에 시각이나 대기 시간을 숫자로 적으면 동작을 정하는 상수와 어긋난다(전날 20시 사례). "
        "services/trading_hours.py의 clock_text·ORDER_WINDOW_TEXT, services/reservations.py의 "
        "PLAN_ALERT_TEXT·ORDER_STEP_TEXT처럼 상수에서 만든다. 화면(frontend/)은 /api/info로 "
        f"받는다: {found}"
    )


def screen_purchase_reads(source: str) -> list[str]:
    lines = enumerate(source.splitlines(), start=1)
    return [f"{number}: {line.strip()}" for number, line in lines if "purchase_amount" in line]


def test_screen_takes_gains_from_the_api() -> None:
    before_fix = "const rateText = (l: WeightLine) => signedRate(l.value - l.purchase_amount, 1)"
    assert screen_purchase_reads(before_fix) == [f"1: {before_fix}"]
    assert screen_purchase_reads("const gain = summary.gains[r.stock_code]") == []

    found = {
        path: hits
        for path in git("ls-files", "frontend/src").split()
        if (hits := screen_purchase_reads((REPO / path).read_text(encoding="utf-8")))
    }
    assert found == {}, (
        "손익·수익률을 화면에서 매입금액으로 다시 계산하면 CLI와 반올림·부호가 어긋난다"
        "(-0.00%, +0원 사례). 서버 services/account.py의 gain_of가 계산한 "
        f"AccountSummary.gains·total_gain을 쓴다: {found}"
    )


SIGN_CHOICE = re.compile(r"""[<>]=?\s*0\s*\?\s*['"`]\+""")
SIGN_OWNER = "frontend/src/api.ts"


def screen_sign_choices(source: str) -> list[str]:
    lines = enumerate(source.splitlines(), start=1)
    return [f"{number}: {line.strip()}" for number, line in lines if SIGN_CHOICE.search(line)]


def test_screen_signs_numbers_only_in_api() -> None:
    before_fix = "  return `${gap > 0 ? '+' : ''}${percent(gap)}p`"
    assert screen_sign_choices(before_fix) == [f"1: {before_fix.strip()}"]
    assert screen_sign_choices("over: gapPct > 0 ? gapPct : null") == []

    found = {
        path: hits
        for path in git("ls-files", "frontend/src").split()
        if path != SIGN_OWNER
        and (hits := screen_sign_choices((REPO / path).read_text(encoding="utf-8")))
    }
    assert found == {}, (
        "반올림 전 값으로 '+'를 붙이면 -0.0%p·+0.0%p가 나온다(수익률 -0.00% 사례와 같음). "
        f"{SIGN_OWNER}의 signedPercent·signedWon을 쓴다: {found}"
    )


def ignored_protocol_args(implementation: type, protocol: type) -> list[str]:
    ignored = []
    methods = sorted(name for name in vars(protocol) if not name.startswith("_"))
    for name in methods:
        source = textwrap.dedent(inspect.getsource(getattr(implementation, name)))
        function = ast.parse(source).body[0]
        assert isinstance(function, ast.FunctionDef)
        used = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
        params = [*function.args.args[1:], *function.args.kwonlyargs]
        ignored += [f"{name}.{p.arg}" for p in params if p.arg not in used]
    return ignored


def test_fake_broker_uses_every_broker_argument() -> None:
    class PastFake:
        orders: ClassVar[dict[str, tuple[str, int, int]]] = {}

        def find_orders(self, order_date: date, stock_code: str, *, buy: bool) -> list[str]:
            return [no for no, (code, _, _) in self.orders.items() if code == stock_code]

    assert ignored_protocol_args(PastFake, OnlyFindOrders) == [
        "find_orders.order_date",
        "find_orders.buy",
    ]

    assert ignored_protocol_args(FakeBroker, Broker) == [], (
        "FakeBroker가 Broker 메서드 인자를 무시하면 KIS와 다르게 동작해 테스트가 버그를 놓친다"
        "(find_orders의 buy, order_date 사례). 인자로 결과를 거르거나 검증한다"
    )


class OnlyFindOrders(Protocol):
    def find_orders(self, order_date: date, stock_code: str, *, buy: bool) -> list[str]: ...


def stray_files(untracked: list[str]) -> list[str]:
    return [path for path in untracked if Path(path).parent in (Path(), Path(".claude"))]


def test_root_has_no_untracked_files() -> None:
    assert stray_files([".claude/launch.json", ".claude/skills/new/SKILL.md", "src/x.py"]) == [
        ".claude/launch.json"
    ]

    stray = stray_files(git("ls-files", "--others", "--exclude-standard").split())
    assert stray == [], (
        "저장소 최상단이나 .claude/ 바로 아래에 추적되지 않은 파일이 있다(.claude/launch.json "
        "사례). 쓰지 않으면 지우고, 필요하면 알맞은 폴더(config/, data/, docs/, .claude/skills/)로 "
        f"옮기거나 README 구조도에 넣어 커밋한다: {stray}"
    )


SCREEN_LABEL = re.compile(
    r"""\b(?:header|label|title|placeholder)\s*[:=]\s*\{?\s*(['"])([^'"{}$`]*[가-힣][^'"{}$`]*)\1"""
)
FEATURES = REPO / ".claude/skills/verify-buycycle/features"
PAGE_FEATURES = {
    "Account.tsx": ["balance.md", "sell-plan.md"],
    "Home.tsx": ["home.md"],
    "Orders.tsx": ["orders-fill.md"],
    "Performance.tsx": ["home.md"],
    "Rebalance.tsx": ["sell-plan.md", "reservations.md"],
    "Reservations.tsx": ["reservations.md", "runner.md", "home.md"],
    "Targets.tsx": ["targets.md"],
    "Trade.tsx": ["buy.md", "sell-one.md"],
}


def undocumented_labels(source: str, feature_text: str) -> list[str]:
    return [m.group(2) for m in SCREEN_LABEL.finditer(source) if m.group(2) not in feature_text]


def test_screen_labels_are_in_feature_map() -> None:
    before_fix = "{ key: 'created_at', header: '주문 시각' },\n{ key: 'id', header: '번호' },"
    assert undocumented_labels(before_fix, "표에 번호, 구분, 종목") == ["주문 시각"]

    pages = sorted((REPO / "frontend/src/pages").glob("*.tsx"))
    assert sorted(PAGE_FEATURES) == [page.name for page in pages], (
        "화면 페이지를 추가하거나 지우면 tests/test_repo_rules.py의 PAGE_FEATURES에 "
        "그 페이지를 설명하는 .claude/skills/verify-buycycle/features/ 파일을 적는다"
    )
    missing = {}
    for page in pages:
        docs = "".join(
            (FEATURES / name).read_text(encoding="utf-8") for name in PAGE_FEATURES[page.name]
        )
        if labels := undocumented_labels(page.read_text(encoding="utf-8"), docs):
            missing[page.name] = labels
    assert missing == {}, (
        "화면의 표 머리글·라벨·제목이 검증 기능 파일에 없다(주문 표 `주문 시각` 열 사례). "
        "PAGE_FEATURES가 가리키는 .claude/skills/verify-buycycle/features/ 파일에 "
        f"적는다: {missing}"
    )
