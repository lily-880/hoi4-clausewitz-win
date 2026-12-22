"""The campaign: who is attacked, who may join against us, the player's instructions. Everything else in the
commander is generic. tables/scenario.json is the campaign at hand; COMMANDER_SCENARIO (or `--scenario` of
commander_loop.py) names another one: a file, or a name in tables/scenarios/."""
from __future__ import annotations

import json
import os
from pathlib import Path

TABLES = Path(__file__).resolve().parent / "tables"
ENV = "COMMANDER_SCENARIO"


def path(name: str | None = None) -> Path:
    name = name or os.environ.get(ENV)
    if not name:
        return TABLES / "scenario.json"
    p = Path(name)
    return p if p.is_file() else TABLES / "scenarios" / f"{p.stem}.json"


def load(name: str | None = None) -> dict:
    """The parameters; empty when the default file cannot be read. A campaign asked for by name must exist:
    fighting the wrong war would be worse than stopping."""
    try:
        return json.loads(path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        if name or os.environ.get(ENV):
            raise
        return {}
