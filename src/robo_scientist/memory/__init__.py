"""长周期记忆与证据链（T14）：统一记忆库 + 可插拔向量索引。"""

from __future__ import annotations

from pathlib import Path

from robo_scientist.memory.store import ResearchMemory
from robo_scientist.memory.vector import (
    ChromaVectorIndex,
    NumpyVectorIndex,
    VectorIndex,
    get_vector_index,
)

__all__ = [
    "ChromaVectorIndex",
    "NumpyVectorIndex",
    "ResearchMemory",
    "VectorIndex",
    "get_vector_index",
    "open_memory",
]


def open_memory(
    db_path: str | Path | None = None, *, vector_kind: str = "numpy"
) -> ResearchMemory:
    """按配置打开记忆库（默认 data/db/memory.sqlite3）。"""
    if db_path is None:
        from robo_scientist.config import get_settings

        settings = get_settings()
        settings.ensure_dirs()
        db_path = settings.robo_data_dir / "db" / "memory.sqlite3"
    return ResearchMemory(db_path, vector_kind=vector_kind)
