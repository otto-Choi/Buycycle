MODE_LABELS = {"paper": "모의투자", "live": "실전투자"}


def mode_header(mode: str) -> str:
    return f"[{MODE_LABELS.get(mode, mode)}]"


def won(amount: int) -> str:
    return f"{amount:,}원"


def percent(basis_points: int) -> str:
    return f"{basis_points / 100:.2f}%"


def compose(mode: str, title: str, lines: list[str]) -> str:
    return "\n".join([f"{mode_header(mode)} {title}", *lines])
