"""Config loading (JSON, stdlib only)."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def load_config(path: str | Path | None = None) -> dict:
    p = Path(path) if path else DEFAULT_CONFIG_PATH
    with p.open(encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["_config_path"] = str(p)
    cfg["_project_root"] = str(p.resolve().parent)
    return cfg


def db_path(cfg: dict) -> Path:
    p = Path(cfg["db_path"])
    if not p.is_absolute():
        p = Path(cfg["_project_root"]) / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p
