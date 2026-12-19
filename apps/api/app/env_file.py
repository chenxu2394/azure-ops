"""Read literal dotenv values shared by the API and local Azure launcher."""

from __future__ import annotations

import re
from pathlib import Path


def read_env_file(path: Path, encoding: str = "utf-8") -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding=encoding).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError(f"Expected KEY=value lines in {path}.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            quote = value[0]
            value = value[1:-1]
            escapes = r"\\([\\'])" if quote == "'" else r'\\([\\$"])'
            value = re.sub(escapes, r"\1", value)
        values[key.strip()] = value
    return values
