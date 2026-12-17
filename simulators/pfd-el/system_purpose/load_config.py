#!/usr/bin/env python3
"""Load versioned System Purpose config files from ``config/``.

Process engineers edit JSON under ``config/``; Python only interprets them.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
CONFIG_DIR = HERE / "config"


class ConfigError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def load_manifest() -> dict[str, Any]:
    path = CONFIG_DIR / "manifest.json"
    if not path.exists():
        raise ConfigError(f"Missing config manifest: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def config_path(name: str) -> Path:
    """Resolve a logical config name (manifest key) to a file path."""
    manifest = load_manifest()
    files = manifest.get("files") or {}
    if name not in files:
        raise ConfigError(
            f"Unknown config '{name}'. Known: {', '.join(sorted(files))}"
        )
    rel = files[name].get("path")
    if not rel:
        raise ConfigError(f"Config '{name}' has no path in manifest")
    path = CONFIG_DIR / rel
    if not path.exists():
        # Backward-compat: old flat location next to scripts
        legacy = HERE / Path(rel).name
        if legacy.exists():
            return legacy
        raise ConfigError(f"Config file missing: {path}")
    return path


def load_config(name: str) -> dict[str, Any]:
    path = config_path(name)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"Config '{name}' must be a JSON object: {path}")
    return data


def config_versions() -> dict[str, Any]:
    """Package + per-file schema versions (for audit / sheet footer)."""
    manifest = load_manifest()
    versions: dict[str, Any] = {
        "package_version": manifest.get("package_version"),
        "manifest_schema": manifest.get("schema_version"),
        "files": {},
    }
    for name in (manifest.get("files") or {}):
        try:
            doc = load_config(name)
            versions["files"][name] = {
                "schema_version": doc.get("schema_version"),
                "path": str(config_path(name).relative_to(HERE)),
            }
        except ConfigError as exc:
            versions["files"][name] = {"error": str(exc)}
    return versions


def default_config_arg(name: str) -> Path:
    """Path suitable as argparse default for ``--rules`` / ``--library`` etc."""
    return config_path(name)


def maybe_load(name: str) -> Optional[dict[str, Any]]:
    try:
        return load_config(name)
    except ConfigError:
        return None
