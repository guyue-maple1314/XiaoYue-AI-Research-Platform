"""本地文献库（SQLite）：papers / pdfs / tags / reading_status。"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from mcp_servers.literature.schemas import LiteraturePaper

_SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    paper_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors_json TEXT NOT NULL DEFAULT '[]',
    year INTEGER,
    source TEXT NOT NULL,
    doi TEXT,
    abstract TEXT DEFAULT '',
    url TEXT DEFAULT '',
    pdf_url TEXT,
    venue TEXT,
    citation_count INTEGER,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    score REAL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    added_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pdfs (
    paper_id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    num_bytes INTEGER NOT NULL,
    downloaded_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tags (
    paper_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (paper_id, tag)
);
CREATE TABLE IF NOT EXISTS reading_status (
    paper_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    note TEXT DEFAULT '',
    updated_ts REAL NOT NULL
);
"""


class LiteratureLibrary:
    def __init__(self, db_path: str | Path) -> None:
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.executescript(_SCHEMA)
            self.conn.commit()

    def upsert(self, paper: LiteraturePaper) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO papers (paper_id, title, authors_json, year, source, doi, abstract,
                                    url, pdf_url, venue, citation_count, keywords_json, score,
                                    payload_json, added_ts)
                VALUES (:paper_id, :title, :authors_json, :year, :source, :doi, :abstract,
                        :url, :pdf_url, :venue, :citation_count, :keywords_json, :score,
                        :payload_json, :added_ts)
                ON CONFLICT(paper_id) DO UPDATE SET
                    title=excluded.title, authors_json=excluded.authors_json, year=excluded.year,
                    doi=excluded.doi, abstract=excluded.abstract, url=excluded.url,
                    pdf_url=excluded.pdf_url, venue=excluded.venue,
                    citation_count=COALESCE(excluded.citation_count, papers.citation_count),
                    keywords_json=excluded.keywords_json, score=excluded.score
                """,
                {
                    "paper_id": paper.paper_id,
                    "title": paper.title,
                    "authors_json": json.dumps(paper.authors, ensure_ascii=False),
                    "year": paper.year,
                    "source": paper.source,
                    "doi": paper.doi,
                    "abstract": paper.abstract,
                    "url": paper.url,
                    "pdf_url": paper.pdf_url,
                    "venue": paper.venue,
                    "citation_count": paper.citation_count,
                    "keywords_json": json.dumps(paper.keywords, ensure_ascii=False),
                    "score": paper.score,
                    "payload_json": "{}",
                    "added_ts": time.time(),
                },
            )
            self.conn.commit()

    def upsert_many(self, papers: list[LiteraturePaper]) -> int:
        for p in papers:
            self.upsert(p)
        return len(papers)

    @staticmethod
    def _row_to_paper(row: sqlite3.Row) -> LiteraturePaper:
        return LiteraturePaper(
            paper_id=row["paper_id"],
            title=row["title"],
            authors=json.loads(row["authors_json"] or "[]"),
            year=row["year"],
            source=row["source"],
            doi=row["doi"],
            abstract=row["abstract"] or "",
            url=row["url"] or "",
            pdf_url=row["pdf_url"],
            venue=row["venue"],
            citation_count=row["citation_count"],
            keywords=json.loads(row["keywords_json"] or "[]"),
            score=row["score"],
        )

    def get(self, paper_id: str) -> LiteraturePaper | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM papers WHERE paper_id = ?", (paper_id,)).fetchone()
        return self._row_to_paper(row) if row else None

    def list_papers(
        self,
        *,
        keyword: str = "",
        tag: str = "",
        status: str = "",
        limit: int = 100,
    ) -> list[LiteraturePaper]:
        sql = "SELECT p.* FROM papers p"
        where: list[str] = []
        params: list[object] = []
        if tag:
            sql += " JOIN tags t ON t.paper_id = p.paper_id"
            where.append("t.tag = ?")
            params.append(tag)
        if status:
            sql += " JOIN reading_status r ON r.paper_id = p.paper_id"
            where.append("r.status = ?")
            params.append(status)
        if keyword:
            where.append("(LOWER(p.title) LIKE ? OR LOWER(IFNULL(p.abstract,'')) LIKE ?)")
            like = f"%{keyword.lower()}%"
            params.extend([like, like])
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY p.added_ts DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self.conn.execute(sql, params).fetchall()
        return [self._row_to_paper(r) for r in rows]

    def set_tag(self, paper_id: str, tag: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO tags (paper_id, tag) VALUES (?, ?)", (paper_id, tag)
            )
            self.conn.commit()

    def set_status(self, paper_id: str, status: str, note: str = "") -> None:
        with self._lock:
            self.conn.execute(
                """INSERT INTO reading_status (paper_id, status, note, updated_ts)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(paper_id) DO UPDATE SET status=excluded.status,
                       note=excluded.note, updated_ts=excluded.updated_ts""",
                (paper_id, status, note, time.time()),
            )
            self.conn.commit()

    def attach_pdf(self, paper_id: str, path: str, sha256: str, num_bytes: int) -> None:
        with self._lock:
            self.conn.execute(
                """INSERT INTO pdfs (paper_id, path, sha256, num_bytes, downloaded_ts)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(paper_id) DO UPDATE SET path=excluded.path, sha256=excluded.sha256,
                       num_bytes=excluded.num_bytes, downloaded_ts=excluded.downloaded_ts""",
                (paper_id, path, sha256, num_bytes, time.time()),
            )
            self.conn.commit()

    def get_pdf(self, paper_id: str) -> dict | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM pdfs WHERE paper_id = ?", (paper_id,)).fetchone()
        return dict(row) if row else None

    def close(self) -> None:
        with self._lock:
            self.conn.close()
