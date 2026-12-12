"""Configuration loading. Every threshold lives in YAML; code only reads it."""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


@dataclass
class Config:
    raw: dict
    symbols: dict
    strategies: dict
    root: Path = field(default=ROOT)

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def path(self, dotted: str) -> Path:
        p = Path(self.get(dotted))
        return p if p.is_absolute() else self.root / p

    @property
    def hash(self) -> str:
        blob = json.dumps(
            {"default": self.raw, "symbols": self.symbols, "strategies": self.strategies},
            sort_keys=True, default=str,
        )
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    # ---- symbol helpers -------------------------------------------------
    def symbol_info(self, symbol: str) -> dict:
        info = dict(self.symbols.get("defaults", {}))
        info.update((self.symbols.get("symbols") or {}).get(symbol, {}) or {})
        return info

    def symbol_class(self, symbol: str) -> str:
        return self.symbol_info(symbol).get("symbol_class", "fx")

    def correlation_group(self, symbol: str) -> str | None:
        for name, members in (self.symbols.get("correlation_groups") or {}).items():
            if symbol in members:
                return name
        return None

    def rollover_window(self, symbol: str, session_windows: dict | None = None) -> tuple[time, time]:
        over = (self.symbols.get("rollover_overrides") or {}).get(symbol)
        if over:
            return parse_hhmm(over[0]), parse_hhmm(over[1])
        if session_windows and symbol in session_windows:
            return session_windows[symbol]
        win = self.symbol_info(symbol).get("rollover_window") or self.get("filters.rollover.default_window")
        return parse_hhmm(win[0]), parse_hhmm(win[1])


def load_config(path: str | Path | None = None, overrides: dict | None = None,
                config_dir: Path = CONFIG_DIR) -> Config:
    with open(path or config_dir / "default.yaml", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    raw = _deep_merge(raw, overrides or {})
    with open(config_dir / "symbols.yaml", encoding="utf-8") as f:
        symbols = yaml.safe_load(f) or {}
    with open(config_dir / "strategies.yaml", encoding="utf-8") as f:
        strategies = (yaml.safe_load(f) or {}).get("strategies", {})
    return Config(raw=raw, symbols=symbols, strategies=strategies)
