"""运行环境快照：解释器/平台/关键科学包版本（结果可复现性证据）。"""

from __future__ import annotations

import importlib.metadata
import platform
import sys

from mcp_servers.sandbox.schemas import EnvSnapshot

# 分布名（pip name）→ 展示名
INTERESTING_PACKAGES = {
    "numpy": "numpy",
    "scipy": "scipy",
    "pandas": "pandas",
    "statsmodels": "statsmodels",
    "matplotlib": "matplotlib",
    "gymnasium": "gymnasium",
    "minigrid": "minigrid",
    "stable-baselines3": "stable-baselines3",
    "torch": "torch",
    "pymupdf": "pymupdf",
    "pillow": "Pillow",
}


def installed_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for dist_name, label in INTERESTING_PACKAGES.items():
        try:
            versions[label] = importlib.metadata.version(dist_name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return versions


def make_snapshot(
    backend: str,
    *,
    image_digest: str | None = None,
    limits: dict | None = None,
) -> EnvSnapshot:
    return EnvSnapshot(
        backend=backend,
        python_version=platform.python_version(),
        platform=platform.platform(),
        executable=sys.executable,
        image_digest=image_digest,
        packages=installed_versions(),
        limits=limits or {},
    )
