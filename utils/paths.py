"""Deployment paths shared by the server, adapter and standalone test entry."""

import os
from pathlib import Path


def deployment_directory(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    if value is None:
        return default
    path = Path(value)
    if not value or not path.is_absolute() or path == Path(path.anchor):
        raise ValueError(f"{name} must be an absolute non-root directory")
    if ".." in path.parts:
        raise ValueError(f"{name} must not contain parent traversal")
    if path.is_symlink():
        raise ValueError(f"{name} must not be a symlink")
    return path


def data_directory() -> Path:
    return deployment_directory("MIJIA_DATA_DIR", Path.home() / ".miot-mcp")


def log_directory() -> Path:
    return deployment_directory("MIJIA_LOG_DIR", Path.home() / ".miot-mcp")


def cache_directory() -> Path:
    return deployment_directory("MIJIA_CACHE_DIR", data_directory())
