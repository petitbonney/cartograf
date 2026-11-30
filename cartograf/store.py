"""Load/save the JSON state file, deterministically.

Keys are sorted and the indentation is fixed, so the same data always gives
the same bytes and the file diffs cleanly in git. The web UI writes its
download with the same formatting (see web/src/lib/download.ts).
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_OUTPUT = "cartography.json"


def plain(obj: Any) -> Any:
    """Normalize to plain dict/list/scalars (sets become sorted lists)."""
    if isinstance(obj, dict):
        return {str(k): plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [plain(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(plain(v) for v in obj)
    return obj


def dumps(data: dict) -> str:
    return json.dumps(plain(data), sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def loads(text: str) -> dict:
    if not text.strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("state file does not contain a JSON object")
    return data


def load(path: Path) -> dict | None:
    if not path.exists():
        return None
    return loads(path.read_text(encoding="utf-8"))


def save(path: Path, data: dict) -> None:
    text = dumps(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
