"""提交前密钥扫描（T20/TR-20.1）：检查仓库是否泄漏 API Key / 私钥。

用法：python scripts/check_secrets.py [--path .]
退出码：0 干净；1 发现疑似密钥。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SKIP_DIRS = {".venv", ".git", "__pycache__", "node_modules", "data", ".pytest_cache",
             ".ruff_cache", ".mypy_cache", "dist", "build", ".trae"}
SKIP_EXT = {".png", ".jpg", ".jpeg", ".pdf", ".zip", ".pyc", ".sqlite3", ".mp4", ".gif"}
#: 本地配置不参与分发（.env 已在 .gitignore；.env.example 会被扫描）
SKIP_FILES = {".env"}

PATTERNS = [
    ("书生 API Key", re.compile(r"\bsk-[A-Za-z0-9]{24,}\b")),
    ("通用 bearer", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]{24,}")),
    ("私钥块", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("AWS AK", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("疑似硬编码 Key 变量", re.compile(
        r"(?:INTERN_API_KEY|OPENAI_API_KEY|SEMANTIC_SCHOLAR_API_KEY)\s*=\s*['\"]?"
        r"(?!请填入|your|xxx|$)[A-Za-z0-9\-_.]{16,}")),
]
ALLOW = re.compile(r"(example|placeholder|请填入|your[_-]?key|<your|xxx|\*\*\*|dev-token)")


def scan(root: Path) -> list[tuple[Path, int, str, str]]:
    hits: list[tuple[Path, int, str, str]] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_EXT:
            continue
        if path.name in SKIP_FILES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if ALLOW.search(line):
                continue
            for label, pattern in PATTERNS:
                if pattern.search(line):
                    hits.append((path, lineno, label, line.strip()[:100]))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=".")
    args = ap.parse_args()
    root = Path(args.path).resolve()
    hits = scan(root)
    if not hits:
        print(f"✓ 未发现疑似密钥（扫描根目录：{root}）")
        return 0
    print(f"✗ 发现 {len(hits)} 处疑似密钥：")
    for path, lineno, label, snippet in hits:
        print(f"  {path.relative_to(root)}:{lineno}  [{label}]  {snippet}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
