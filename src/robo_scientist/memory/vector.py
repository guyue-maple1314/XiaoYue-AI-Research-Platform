"""可插拔向量索引（T14）：默认 numpy 哈希嵌入（零新依赖），可选 Chroma 后端。

设计：`VectorIndex` 协议 + 两个实现。默认 `NumpyVectorIndex` 用确定性哈希 n-gram 嵌入
（md5 保证跨进程稳定）+ SQLite 持久化，避免引入数百 MB 的 chromadb/onnxruntime；
需要更强语义检索时，安装 memory extra 后传 `kind="chroma"` 即可切换（接口不变）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Protocol

DIM = 256
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")


def _tokens(text: str) -> list[str]:
    """中文按字切 2/3-gram，英文按词（小写）——无需分词依赖。"""
    raw = _TOKEN_RE.findall(text.lower())
    out: list[str] = []
    cjk = [t for t in raw if len(t) == 1 and "\u4e00" <= t <= "\u9fff"]
    words = [t for t in raw if len(t) > 1]
    out.extend(words)
    out.extend(cjk)
    out.extend("".join(cjk[i : i + 2]) for i in range(len(cjk) - 1))
    out.extend("".join(cjk[i : i + 3]) for i in range(len(cjk) - 2))
    return out


def embed(text: str) -> list[float]:
    """确定性哈希嵌入：md5(token) → 维度桶 + 符号，L2 归一化。"""
    vec = [0.0] * DIM
    for tok in _tokens(text):
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest()[:12], 16)
        vec[h % DIM] += 1.0 if (h >> 40) & 1 else -1.0
    norm = sum(v * v for v in vec) ** 0.5
    if norm == 0:
        return vec
    return [v / norm for v in vec]


def _pack(vec: list[float]) -> bytes:
    return json.dumps([round(v, 6) for v in vec]).encode("utf-8")


def _unpack(blob: bytes) -> list[float]:
    return list(json.loads(blob.decode("utf-8")))


class VectorIndex(Protocol):
    backend: str

    def add(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> int: ...

    def search(self, collection: str, query: str, k: int = 5) -> list[dict[str, Any]]: ...

    def count(self, collection: str) -> int: ...

    def delete(self, collection: str) -> int: ...


class NumpyVectorIndex:
    """SQLite 持久化的余弦相似检索（默认后端；零新依赖）。"""

    backend = "numpy"

    def __init__(self, db_path: str | Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS vectors ("
            "collection TEXT, id TEXT, text TEXT, vec BLOB, meta_json TEXT,"
            "PRIMARY KEY (collection, id))"
        )
        self.conn.commit()

    def add(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> int:
        metas = metadatas or [{} for _ in ids]
        rows = [
            (collection, i, t, _pack(embed(t)), json.dumps(m, ensure_ascii=False))
            for i, t, m in zip(ids, texts, metas, strict=True)
        ]
        self.conn.executemany(
            "INSERT OR REPLACE INTO vectors (collection, id, text, vec, meta_json) "
            "VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        self.conn.commit()
        return len(rows)

    def search(self, collection: str, query: str, k: int = 5) -> list[dict[str, Any]]:
        qv = embed(query)
        scored: list[dict[str, Any]] = []
        for eid, text, blob, meta_json in self.conn.execute(
            "SELECT id, text, vec, meta_json FROM vectors WHERE collection = ?", (collection,)
        ):
            v = _unpack(blob)
            score = sum(a * b for a, b in zip(qv, v, strict=True))
            scored.append({
                "id": eid,
                "text": text,
                "score": round(score, 4),
                "metadata": json.loads(meta_json or "{}"),
            })
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:k]

    def count(self, collection: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM vectors WHERE collection = ?", (collection,)
        ).fetchone()
        return int(row[0]) if row else 0

    def delete(self, collection: str) -> int:
        """删除某个集合（项目删除时清理向量）。"""
        cur = self.conn.execute("DELETE FROM vectors WHERE collection = ?", (collection,))
        self.conn.commit()
        return int(cur.rowcount or 0)

    def close(self) -> None:
        self.conn.close()


class ChromaVectorIndex:
    """Chroma 后端（可选）：未安装时抛出带安装指引的异常，不静默降级。"""

    backend = "chroma"

    def __init__(self, path: str | Path) -> None:
        try:
            import chromadb  # noqa: PLC0415 - 可选依赖延迟导入
        except ImportError as exc:  # pragma: no cover - 未安装场景
            raise ImportError(
                "chromadb 未安装；请执行 pip install 'robo-scientist[memory]'，"
                "或改用默认后端 NumpyVectorIndex"
            ) from exc
        self.client = chromadb.PersistentClient(path=str(path))
        self._collections: dict[str, Any] = {}

    def _col(self, name: str) -> Any:  # noqa: ANN401
        if name not in self._collections:
            self._collections[name] = self.client.get_or_create_collection(name)
        return self._collections[name]

    def add(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
    ) -> int:
        self._col(collection).upsert(
            ids=ids, documents=texts, metadatas=metadatas or None
        )
        return len(ids)

    def search(self, collection: str, query: str, k: int = 5) -> list[dict[str, Any]]:
        res = self._col(collection).query(query_texts=[query], n_results=k)
        out = []
        for i, eid in enumerate(res.get("ids", [[]])[0]):
            out.append({
                "id": eid,
                "text": (res.get("documents") or [[]])[0][i],
                "score": round(1.0 - float((res.get("distances") or [[0.0]])[0][i]), 4),
                "metadata": (res.get("metadatas") or [[{}]])[0][i] or {},
            })
        return out

    def count(self, collection: str) -> int:
        return int(self._col(collection).count())

    def delete(self, collection: str) -> int:
        n = self.count(collection)
        self.client.delete_collection(collection)
        self._collections.pop(collection, None)
        return n


def get_vector_index(path: str | Path, kind: str = "numpy") -> VectorIndex:
    """按需选择后端：numpy（默认）/ chroma（需 memory extra）。"""
    if kind == "chroma":
        return ChromaVectorIndex(path)
    return NumpyVectorIndex(path)
