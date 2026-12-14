"""backend/.env 파일을 자동으로 읽어 환경변수로 등록한다 (이미 설정된 값은 덮어쓰지 않음)."""
import os
from pathlib import Path


def _load_env() -> None:
    path = Path(__file__).resolve().parent.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()
