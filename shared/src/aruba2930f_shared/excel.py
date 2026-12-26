"""Convert a single untrusted value for an Excel cell without performing I/O."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

_FORMULA_PREFIXES = ("=", "+", "-", "@")
_CONTROL_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def neutralize_excel_text(value: Any) -> Any:
    """Preserve numeric types and prevent device text from becoming a formula."""
    if isinstance(value, Enum):
        value = value.value
    elif isinstance(value, Path):
        value = str(value)
    if isinstance(value, datetime) and value.tzinfo is not None:
        # Excel stores local wall time, without the offset.
        return value.astimezone().replace(tzinfo=None)
    if not isinstance(value, str):
        return value
    value = _CONTROL_TEXT.sub("", value)
    if value.lstrip().startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value
