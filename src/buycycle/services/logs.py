import logging
from pathlib import Path

log = logging.getLogger("buycycle")


def start_log(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    for old in log.handlers:
        old.close()
    log.handlers = [handler]
    log.setLevel(logging.INFO)
