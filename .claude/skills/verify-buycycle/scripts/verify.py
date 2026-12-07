import argparse
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
ROOT = REPO / ".cache" / "verify-buycycle"
RUNS = ROOT / "runs"
EVIDENCE = ROOT / "evidence"
APP_FACTORY = "buycycle.api.app:create_app"
PNPM = shutil.which("pnpm") or "pnpm"
DEFAULT_PORT = 8599
READY_TIMEOUT_SECONDS = 90
CLI_ENTRY = "import sys; from buycycle.jobs.cli import main; sys.exit(main(sys.argv[1:]))"
WINDOWS = sys.platform == "win32"


class VerifyError(Exception):
    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="verify.py")
    commands = parser.add_subparsers(dest="command", required=True)
    launch = commands.add_parser("launch", help="격리된 DB로 화면 서버 시작")
    launch.add_argument("--broker", choices=["fake", "kis"], default="fake")
    launch.add_argument("--port", type=int, default=DEFAULT_PORT)
    launch.add_argument(
        "--targets", type=Path, help="새 DB가 처음 가져올 목표 비중 CSV (기본 config/targets.csv)"
    )
    launch.add_argument(
        "--holdings",
        type=holdings_arg,
        default={},
        help="fake 증권사의 처음 보유 수량 (예: 069500=1000,360750=20)",
    )
    for name in ("doctor", "db", "stop"):
        command = commands.add_parser(name)
        command.add_argument("--run", help="실행 ID (기본: 가장 최근)")
    cli = commands.add_parser("cli", help="같은 DB로 buycycle 명령 실행, 출력을 증거로 저장")
    cli.add_argument("--run", help="실행 ID (기본: 가장 최근)")
    cli.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.command == "launch":
            return do_launch(args.broker, args.port, args.targets, args.holdings)
        meta = load_run(args.run)
        if args.command == "doctor":
            return do_doctor(meta)
        if args.command == "cli":
            return do_cli(meta, [a for a in args.argv if a != "--"])
        if args.command == "db":
            return do_db(meta)
        return do_stop(meta)
    except VerifyError as error:
        print(f"실패: {error}", file=sys.stderr)
        return 1


def holdings_arg(text: str) -> dict[str, int]:
    pairs = [item.partition("=") for item in text.split(",")]
    if any(not quantity.isdigit() for _, _, quantity in pairs):
        raise argparse.ArgumentTypeError("종목코드=수량,... 꼴로 적어 주세요")
    return {code: int(quantity) for code, _, quantity in pairs}


def do_launch(broker: str, port: int, targets: Path | None, holdings: dict[str, int]) -> int:
    if holdings and broker != "fake":
        raise VerifyError("--holdings는 fake 증권사에만 씁니다")
    if listener_pid(port) is not None or health(port):
        raise VerifyError(
            f"포트 {port}를 이미 다른 프로세스가 씁니다. 남이 띄운 인스턴스는 조작하지 않습니다. "
            "--port로 빈 포트를 고르세요"
        )
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True)
    (EVIDENCE / run_id).mkdir(parents=True)
    meta: dict[str, object] = {
        "run_id": run_id,
        "port": port,
        "broker": broker,
        "targets": str(targets.resolve()) if targets else "",
        "holdings": holdings,
        "head": git_head(),
        "started": datetime.now().isoformat(timespec="seconds"),
    }
    log = (run_dir / "server.log").open("wb")
    built = subprocess.run(
        [PNPM, "--dir", "frontend", "run", "build"],
        cwd=REPO,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if built.returncode != 0:
        raise VerifyError(f"화면 빌드 실패. {run_dir / 'server.log'}를 보세요")
    process = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "--factory", APP_FACTORY,
            "--host", "127.0.0.1",
            "--port", str(port),
        ],
        cwd=REPO,
        env=run_env(meta),
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
        start_new_session=not WINDOWS,
    )  # fmt: skip
    meta["pid"] = process.pid
    (run_dir / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")

    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while not health(port):
        if process.poll() is not None or time.monotonic() > deadline:
            raise VerifyError(
                f"화면 서버가 준비되지 않았습니다. {run_dir / 'server.log'}를 보고 "
                f"verify.py stop --run {run_id}로 정리하세요"
            )
        time.sleep(1)
    print(f"실행 ID {run_id}: 화면 서버 응답. DB와 증권사 연결을 잔고 조회로 확인합니다")
    if do_cli(meta, ["balance"]) != 0:
        raise VerifyError(
            "잔고 조회가 실패해 쓸 수 있는 상태가 아닙니다. "
            f"verify.py stop --run {run_id}로 정리하세요"
        )
    print(f"준비됨: http://127.0.0.1:{port}  (증권사 {broker}, 증거 {EVIDENCE / run_id})")
    return 0


def do_doctor(meta: dict[str, object]) -> int:
    port = int(str(meta["port"]))
    pid = int(str(meta["pid"]))
    owner = listener_pid(port)
    checks = {
        "프로세스 살아 있음": pid_alive(pid),
        "화면 서버 health ok": health(port),
        "포트를 이 실행이 소유": owner is None if not WINDOWS else owner in descendants(pid),
        "DB 파일 있음": Path(run_env(meta)["DATABASE_PATH"]).exists(),
        "코드가 실행 때와 같은 커밋": git_head() == meta["head"],
    }
    print(f"실행 {meta['run_id']}: http://127.0.0.1:{port}, 증권사 {meta['broker']}, PID {pid}")
    for name, ok in checks.items():
        print(f"  {'OK ' if ok else 'NO '} {name}")
    if not checks["코드가 실행 때와 같은 커밋"]:
        print(
            "  (커밋이 바뀌었으면 stop 뒤 다시 launch. 커밋 안 한 수정은 이 검사로 알 수 없습니다)"
        )
    return 0 if all(checks.values()) else 1


def do_cli(meta: dict[str, object], argv: list[str]) -> int:
    if not argv:
        raise VerifyError("실행할 buycycle 인자가 없습니다. 예: verify.py cli -- balance")
    result = subprocess.run(
        [sys.executable, "-c", CLI_ENTRY, *argv],
        cwd=REPO,
        env=run_env(meta),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    text = (
        f"$ buycycle {' '.join(argv)}\n"
        f"exit {result.returncode}\n--- stdout\n{result.stdout}--- stderr\n{result.stderr}"
    )
    path = save_evidence(meta, f"cli-{argv[0]}", text)
    print(text, end="")
    print(f"증거: {path}")
    return result.returncode


def do_db(meta: dict[str, object]) -> int:
    database = Path(run_env(meta)["DATABASE_PATH"])
    if not database.exists():
        raise VerifyError(f"{database}가 없습니다")
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        rows = connection.execute(
            "SELECT id, side, stock_code, requested_amount, quoted_price, quantity, status,"
            " order_no, filled_quantity, filled_amount, message FROM orders ORDER BY id"
        ).fetchall()
    header = "id side code amount quoted qty status order_no filled_qty filled_amount message"
    text = "\n".join([header, *(" ".join(str(v) for v in row) for row in rows)]) + "\n"
    path = save_evidence(meta, "db-orders", text)
    print(text, end="")
    print(f"증거: {path}")
    return 0


def do_stop(meta: dict[str, object]) -> int:
    run_id = str(meta["run_id"])
    pid = int(str(meta["pid"]))
    if pid_alive(pid):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(pid, signal.SIGTERM)
    run_dir = RUNS / run_id
    evidence = EVIDENCE / run_id
    for name in ("server.log", "notifications.log", "buycycle.log"):
        if (run_dir / name).exists():
            shutil.copy(run_dir / name, evidence / name)
    for _ in range(10):
        try:
            shutil.rmtree(run_dir)
            break
        except PermissionError:
            time.sleep(1)
    print(f"정리함: 실행 {run_id} (PID {pid}, DB, 백업). 증거는 남김: {evidence}")
    for item in sorted(evidence.iterdir()):
        print(f"  {item.name}")
    return 0


def load_run(run_id: str | None) -> dict[str, object]:
    runs = sorted(p for p in RUNS.glob("*") if (p / "run.json").exists()) if RUNS.exists() else []
    if run_id is not None:
        runs = [p for p in runs if p.name == run_id]
    if not runs:
        raise VerifyError("이 검사기로 띄운 실행이 없습니다. 먼저 verify.py launch")
    meta: dict[str, object] = json.loads((runs[-1] / "run.json").read_text("utf-8"))
    return meta


def run_env(meta: dict[str, object]) -> dict[str, str]:
    run_dir = RUNS / str(meta["run_id"])
    env = dict(os.environ)
    env.update(
        TRADING_MODE="paper",
        BROKER=str(meta["broker"]),
        DATABASE_PATH=str(run_dir / "buycycle.db"),
        BACKUP_DIR=str(run_dir / "backup"),
        NOTIFIER="file",
        NOTIFICATIONS_PATH=str(run_dir / "notifications.log"),
        LOG_PATH=str(run_dir / "buycycle.log"),
        PYTHONIOENCODING="utf-8",
    )
    if meta["targets"]:
        env["TARGETS_PATH"] = str(meta["targets"])
    if meta.get("holdings"):
        env["FAKE_HOLDINGS"] = json.dumps(meta["holdings"])
    return env


def save_evidence(meta: dict[str, object], name: str, text: str) -> Path:
    folder = EVIDENCE / str(meta["run_id"])
    path = folder / f"{len(list(folder.glob('*'))) + 1:02d}-{name}.txt"
    path.write_text(text, "utf-8")
    return path


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=2) as r:
            return bool(r.status == 200)
    except (urllib.error.URLError, OSError):
        return False


def git_head() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True
    )
    return result.stdout.strip()


def pid_alive(pid: int) -> bool:
    if WINDOWS:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
        )
        return f'"{pid}"' in result.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def listener_pid(port: int) -> int | None:
    if not WINDOWS:
        return None
    result = subprocess.run(
        ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace"
    )
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{port}"):
            return int(parts[4])
    return None


def descendants(pid: int) -> set[int]:
    # Windows venv의 python.exe는 실제 인터프리터를 자식으로 띄우므로 포트 주인은 자손이다.
    listing = 'Get-CimInstance Win32_Process | % { "$($_.ParentProcessId),$($_.ProcessId)" }'
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", listing], capture_output=True, text=True
    )
    children: dict[int, list[int]] = {}
    for line in result.stdout.splitlines():
        parent, _, process = line.strip().partition(",")
        if parent.isdigit() and process.isdigit():
            children.setdefault(int(parent), []).append(int(process))
    found, stack = {pid}, [pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


if __name__ == "__main__":
    sys.exit(main())
