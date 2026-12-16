from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_metrics(path: str = "ml/artifacts/metrics.json") -> dict[str, Any] | None:
    """Load a metrics JSON artifact if it exists and is valid JSON."""
    p = Path(path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None
