"""Both languages must say the same."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

FOLDER = Path(__file__).parent.parent / "custom_components/rustycast/translations"


def texts(name: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}

    def collect(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                collect(child, f"{path}.{key}")
        else:
            result[path] = sorted(set(re.findall(r"{\w+}", value)))

    collect(json.loads((FOLDER / name).read_text()), "")
    return result


def test_same_texts_and_placeholders() -> None:
    assert texts("en.json") == texts("es.json")
