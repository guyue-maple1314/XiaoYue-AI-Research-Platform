"""长周期记忆与证据链存储（T14）：SQLite 领域库 + 向量索引 + 谱系查询 + 研究恢复摘要。

能力：
- 项目/状态快照持久化（跨会话列表与恢复）；
- 决策日志、文献、证据（claim↔source 多对多）、假设谱系（parent/superseded-by）、
  实验谱系（derived-from）全部落库并提供查询；
- `pending_items()` / `resume_brief()`：为「继续研究」自动摘要未决事项；
- `search_evidence()`：语义检索证据（默认哈希向量，可切 Chroma）；
- `export_graph()`：供工作台绘制证据链/谱系图。
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from robo_scientist.memory.vector import VectorIndex, get_vector_index

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    thread_id TEXT PRIMARY KEY,
    title TEXT, question TEXT, phase TEXT, scenario TEXT,
    created_ts REAL, updated_ts REAL,
    state_json TEXT, n_papers INTEGER, n_evidences INTEGER, n_runs INTEGER
);
CREATE TABLE IF NOT EXISTS state_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT, version INTEGER, phase TEXT, ts REAL, state_json TEXT,
    UNIQUE (thread_id, version)
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT, ts REAL, node TEXT, action TEXT, detail_json TEXT
);
CREATE TABLE IF NOT EXISTS papers (
    thread_id TEXT, id TEXT, title TEXT, year INTEGER, source TEXT, url TEXT,
    pdf_path TEXT, abstract TEXT, PRIMARY KEY (thread_id, id)
);
CREATE TABLE IF NOT EXISTS evidences (
    thread_id TEXT, id TEXT, paper_id TEXT, claim TEXT, quote TEXT, kind TEXT,
    page INTEGER, anchor_verified INTEGER, PRIMARY KEY (thread_id, id)
);
CREATE TABLE IF NOT EXISTS claim_sources (
    thread_id TEXT, claim_id TEXT, claim TEXT, evidence_id TEXT,
    PRIMARY KEY (thread_id, claim_id, evidence_id)
);
CREATE TABLE IF NOT EXISTS hypotheses (
    thread_id TEXT, id TEXT, statement TEXT, parent_id TEXT, superseded_by TEXT,
    round INTEGER, status TEXT, created_ts REAL, PRIMARY KEY (thread_id, id)
);
CREATE TABLE IF NOT EXISTS runs (
    thread_id TEXT, id TEXT, hypothesis_id TEXT, parent_run_id TEXT, seed INTEGER,
    status TEXT, metrics_json TEXT, created_ts REAL, PRIMARY KEY (thread_id, id)
);
CREATE INDEX IF NOT EXISTS idx_hyp_parent ON hypotheses (thread_id, parent_id);
CREATE INDEX IF NOT EXISTS idx_run_parent ON runs (thread_id, parent_run_id);
"""

_CONCLUSION_PHASE = "completed"
_PHASE_CN = {
    "intake": "立项", "search": "检索", "read": "精读", "hypothesize": "假设",
    "plan": "方案", "approve": "审批", "execute": "实验", "analyze": "统计",
    "review": "审稿", "write": "写作", "archive": "归档", "completed": "已完成",
}


def _as_dict(obj: Any) -> dict[str, Any]:  # noqa: ANN401
    if isinstance(obj, dict):
        return obj
    dump = getattr(obj, "model_dump", None)
    return dump() if callable(dump) else {}


class ResearchMemory:
    """统一长记忆库：一个 sqlite 文件承载状态、证据链与谱系；向量索引独立文件。"""

    def __init__(
        self,
        db_path: str | Path,
        *,
        vector_path: str | Path | None = None,
        vector_kind: str = "numpy",
    ) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()
        vpath = Path(vector_path) if vector_path else self.path.with_name(
            f"{self.path.stem}-vectors.sqlite3"
        )
        self.vectors: VectorIndex = get_vector_index(vpath, vector_kind)

    # ------------------------------------------------------------ 状态与项目
    def save_state(self, thread_id: str, state: Any, *, phase: str | None = None) -> int:  # noqa: ANN401
        """写入项目 + 新版本快照 + 关联领域记录；返回快照版本号。"""
        s = _as_dict(state)
        meta = _as_dict(s.get("meta", {}))
        phase_val = phase or str(s.get("phase") or meta.get("phase") or "")
        now = time.time()
        created = float(meta.get("created_ts") or now)
        snapshot = json.dumps(s, ensure_ascii=False)
        row = self.conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM state_snapshots WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        version = int(row[0]) + 1
        self.conn.execute(
            "INSERT INTO state_snapshots (thread_id, version, phase, ts, state_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (thread_id, version, phase_val, now, snapshot),
        )
        self.conn.execute(
            "INSERT INTO projects (thread_id, title, question, phase, scenario, created_ts,"
            " updated_ts, state_json, n_papers, n_evidences, n_runs) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(thread_id) DO UPDATE SET title=excluded.title,"
            " question=excluded.question, phase=excluded.phase, updated_ts=excluded.updated_ts,"
            " state_json=excluded.state_json, n_papers=excluded.n_papers,"
            " n_evidences=excluded.n_evidences, n_runs=excluded.n_runs",
            (
                thread_id,
                str(meta.get("title", "")),
                str(meta.get("question", "")),
                phase_val,
                str(meta.get("scenario", "rl")),
                created,
                now,
                snapshot,
                len(s.get("papers") or []),
                len(s.get("evidences") or []),
                len(s.get("runs") or []),
            ),
        )
        self._sync_children(thread_id, s)
        self.conn.commit()
        return version

    def create_project(
        self,
        thread_id: str,
        *,
        title: str,
        question: str,
        scenario: str = "rl",
        phase: str = "queued",
    ) -> None:
        """先落一条占位项目记录。

        API 接受任务后 worker 可能要排队（例如前一个实验仍在跑），此时还没有
        checkpoint/状态快照；先写入占位记录，前端项目列表才能立刻看到新项目。
        """
        now = time.time()
        self.conn.execute(
            "INSERT INTO projects (thread_id, title, question, phase, scenario, created_ts,"
            " updated_ts, state_json, n_papers, n_evidences, n_runs) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0) "
            "ON CONFLICT(thread_id) DO NOTHING",
            (thread_id, title, question, phase, scenario, now, now, "{}"),
        )
        self.conn.commit()

    def _sync_children(self, thread_id: str, s: dict[str, Any]) -> None:
        for p in s.get("papers") or []:
            p = _as_dict(p)
            self.conn.execute(
                "INSERT OR REPLACE INTO papers (thread_id, id, title, year, source, url,"
                " pdf_path, abstract) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id, str(p.get("id", "")), str(p.get("title", "")),
                    p.get("year"), str(p.get("source", "")), str(p.get("url", "")),
                    str(p.get("pdf_path") or ""), str(p.get("abstract", "")),
                ),
            )
        ev_ids: list[str] = []
        ev_texts: list[str] = []
        ev_metas: list[dict[str, Any]] = []
        for e in s.get("evidences") or []:
            e = _as_dict(e)
            eid = str(e.get("id", ""))
            self.conn.execute(
                "INSERT OR REPLACE INTO evidences (thread_id, id, paper_id, claim, quote, kind,"
                " page, anchor_verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id, eid, str(e.get("paper_id", "")), str(e.get("claim", "")),
                    str(e.get("quote", "")), str(e.get("kind", "")), e.get("page"),
                    1 if e.get("anchor_verified") else 0,
                ),
            )
            ev_ids.append(eid)
            ev_texts.append(f"{e.get('claim', '')} {e.get('quote', '')}".strip())
            ev_metas.append({"paper_id": e.get("paper_id", ""), "page": e.get("page")})
        if ev_ids:
            self.vectors.add(thread_id, ev_ids, ev_texts, ev_metas)

        for h in s.get("hypotheses") or []:
            h = _as_dict(h)
            variables = _as_dict(h.get("variables"))
            self.conn.execute(
                "INSERT OR REPLACE INTO hypotheses (thread_id, id, statement, parent_id,"
                " superseded_by, round, status, created_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id, str(h.get("id", "")), str(h.get("statement", "")),
                    variables.get("parent_id"), variables.get("superseded_by"),
                    int(variables.get("round", 1)), str(variables.get("status", "active")),
                    float(variables.get("created_ts") or time.time()),
                ),
            )
        for r in s.get("runs") or []:
            r = _as_dict(r)
            self.conn.execute(
                "INSERT OR REPLACE INTO runs (thread_id, id, hypothesis_id, parent_run_id,"
                " seed, status, metrics_json, created_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id, str(r.get("id", "")), str(r.get("hypothesis_id") or ""),
                    str(r.get("parent_run_id") or ""), int(r.get("seed") or 0),
                    str(r.get("status", "")),
                    json.dumps(r.get("metrics") or {}, ensure_ascii=False), time.time(),
                ),
            )
        report = _as_dict(s.get("report") or {})
        for claim in report.get("claims") or []:
            claim = _as_dict(claim)
            cid = str(claim.get("claim_id") or claim.get("analysis_id") or "claim")
            text = str(claim.get("claim", ""))
            for eid in claim.get("evidence_ids") or []:
                self.conn.execute(
                    "INSERT OR REPLACE INTO claim_sources (thread_id, claim_id, claim,"
                    " evidence_id) VALUES (?, ?, ?, ?)",
                    (thread_id, cid, text, str(eid)),
                )
        for entry in s.get("decision_log") or []:
            entry = _as_dict(entry)
            self.conn.execute(
                "INSERT INTO decisions (thread_id, ts, node, action, detail_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    thread_id, float(entry.get("ts") or time.time()),
                    str(entry.get("node", "")), str(entry.get("action", "")),
                    json.dumps(entry.get("detail") or {}, ensure_ascii=False),
                ),
            )

    def load_state(self, thread_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT state_json FROM state_snapshots WHERE thread_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (thread_id,),
        ).fetchone()
        return json.loads(row["state_json"]) if row else None

    def list_projects(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT thread_id, title, question, phase, scenario, created_ts, updated_ts,"
            " n_papers, n_evidences, n_runs FROM projects ORDER BY updated_ts DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_project(self, thread_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT thread_id, title, question, phase, scenario, created_ts, updated_ts,"
            " n_papers, n_evidences, n_runs FROM projects WHERE thread_id = ?", (thread_id,)
        ).fetchone()
        return dict(row) if row else None

    def delete_project(self, thread_id: str) -> dict[str, int]:
        """物理删除项目的全部记忆数据：项目行、快照、文献/证据/假设/实验、决策日志、向量。"""
        counts: dict[str, int] = {}
        for table in (
            "state_snapshots", "decisions", "papers", "evidences",
            "claim_sources", "hypotheses", "runs", "projects",
        ):
            cur = self.conn.execute(f"DELETE FROM {table} WHERE thread_id = ?", (thread_id,))
            counts[table] = int(cur.rowcount or 0)
        self.conn.commit()
        try:
            self.vectors.delete(thread_id)
        except Exception:  # noqa: BLE001 - 可选向量后端不支持删除时忽略
            pass
        return counts

    def snapshot_versions(self, thread_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT version, phase, ts FROM state_snapshots WHERE thread_id = ?"
            " ORDER BY version", (thread_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ 谱系
    def supersede_hypothesis(self, thread_id: str, old_id: str, new_id: str) -> None:
        """旧假设被新版本取代：old.superseded_by = new，new.parent_id = old。"""
        self.conn.execute(
            "UPDATE hypotheses SET superseded_by = ? WHERE thread_id = ? AND id = ?",
            (new_id, thread_id, old_id),
        )
        self.conn.execute(
            "UPDATE hypotheses SET parent_id = ? WHERE thread_id = ? AND id = ?",
            (old_id, thread_id, new_id),
        )
        self.conn.commit()

    def hypothesis_lineage(self, thread_id: str, hypothesis_id: str) -> list[dict[str, Any]]:
        """沿 parent 上溯的完整演化链（根 → 目标）。"""
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        cur: str | None = hypothesis_id
        while cur and cur not in seen:
            seen.add(cur)
            row = self.conn.execute(
                "SELECT id, statement, parent_id, superseded_by, round, status FROM hypotheses"
                " WHERE thread_id = ? AND id = ?", (thread_id, cur)
            ).fetchone()
            if not row:
                break
            chain.append(dict(row))
            cur = row["parent_id"]
        return list(reversed(chain))

    def derived_chain(self, thread_id: str, run_id: str) -> list[dict[str, Any]]:
        """run 的派生链（原始 run → 重跑 run …）。"""
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        cur: str | None = run_id
        while cur and cur not in seen:
            seen.add(cur)
            row = self.conn.execute(
                "SELECT id, hypothesis_id, parent_run_id, seed, status FROM runs"
                " WHERE thread_id = ? AND id = ?", (thread_id, cur)
            ).fetchone()
            if not row:
                break
            chain.append(dict(row))
            cur = row["parent_run_id"]
        return list(reversed(chain))

    def record_rerun(self, thread_id: str, source_run_id: str, new_run_id: str) -> None:
        self.conn.execute(
            "UPDATE runs SET parent_run_id = ? WHERE thread_id = ? AND id = ?",
            (source_run_id, thread_id, new_run_id),
        )
        self.conn.commit()

    # ------------------------------------------------------------ 证据链
    def claim_sources(self, thread_id: str, claim_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT cs.claim, cs.evidence_id, e.paper_id, e.page, e.claim AS evidence_claim,"
            " e.anchor_verified FROM claim_sources cs LEFT JOIN evidences e"
            " ON e.thread_id = cs.thread_id AND e.id = cs.evidence_id"
            " WHERE cs.thread_id = ? AND cs.claim_id = ?",
            (thread_id, claim_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_evidence(self, thread_id: str, query: str, k: int = 5) -> list[dict[str, Any]]:
        hits = self.vectors.search(thread_id, query, k=k)
        for h in hits:
            row = self.conn.execute(
                "SELECT paper_id, page, claim FROM evidences WHERE thread_id = ? AND id = ?",
                (thread_id, h["id"]),
            ).fetchone()
            if row:
                h["metadata"] = {**h.get("metadata", {}), **dict(row)}
        return hits

    # ------------------------------------------------------------ 未决事项 / 恢复摘要
    def pending_items(self, thread_id: str) -> list[dict[str, str]]:
        state = self.load_state(thread_id) or {}
        items: list[dict[str, str]] = []
        reviews = state.get("reviews") or []
        if reviews:
            last = _as_dict(reviews[-1])
            if last.get("decision") != "approve":
                items.append({
                    "kind": "review",
                    "text": f"审稿决定 {last.get('decision')}：{str(last.get('comments', ''))[:160]}",
                })
        analyses = state.get("analyses") or []
        rigor = None
        for t in (_as_dict(analyses[-1]).get("statistical_tests") or []) if analyses else []:
            if _as_dict(t).get("name") == "rigor":
                rigor = _as_dict(t)
        for req in (rigor or {}).get("supplementary_requests") or []:
            items.append({"kind": "supplement", "text": str(req)})
        hypotheses = state.get("hypotheses") or []
        run_hids = {str(_as_dict(r).get("hypothesis_id") or "") for r in state.get("runs") or []}
        for h in hypotheses:
            hid = str(_as_dict(h).get("id", ""))
            if hid and hid not in run_hids:
                items.append({"kind": "hypothesis", "text": f"假设 {hid} 尚无实验运行"})
        if not (state.get("report") or {}).get("markdown"):
            items.append({"kind": "report", "text": "技术报告尚未生成"})
        phase = str(state.get("phase") or "")
        if phase and phase != _CONCLUSION_PHASE:
            items.append({
                "kind": "phase",
                "text": f"研究停在「{_PHASE_CN.get(phase, phase)}」阶段，可点「继续执行」接着跑",
            })
        return items

    def resume_brief(self, thread_id: str) -> str:
        """「继续研究」摘要（Markdown）：进度 + 未决事项 + 下一步建议。"""
        proj = self.get_project(thread_id) or {}
        state = self.load_state(thread_id) or {}
        rows = [
            f"# 继续研究：{proj.get('title') or thread_id}",
            "",
            f"- 研究问题：{proj.get('question', '')}",
            f"- 当前阶段：{_PHASE_CN.get(str(proj.get('phase', '')), proj.get('phase', ''))}",
            f"- 文献 {proj.get('n_papers', 0)} 篇 / 证据 {proj.get('n_evidences', 0)} 条"
            f" / 实验 run {proj.get('n_runs', 0)} 个",
        ]
        analyses = state.get("analyses") or []
        if analyses:
            a = _as_dict(analyses[-1])
            rows.append(f"- 统计判定：{'支持假设' if a.get('supported') else '未支持假设'}")
        items = self.pending_items(thread_id)
        rows += ["", "## 未决事项", *(f"- [{i['kind']}] {i['text']}" for i in items)] if items \
            else ["", "## 未决事项", "- 无（研究已闭环）"]
        rows += [
            "",
            "## 下一步建议",
            "- 按未决事项逐项处理；回到平台点「继续执行」即可从中断处接着跑，无需命令行。",
        ]
        return "\n".join(rows)

    # ------------------------------------------------------------ 导出
    def export_graph(self, thread_id: str) -> dict[str, Any]:
        """证据链 + 谱系图（供工作台渲染）：节点/边。"""
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        for r in self.conn.execute(
            "SELECT id, statement, parent_id, superseded_by, status FROM hypotheses"
            " WHERE thread_id = ?", (thread_id,)
        ):
            nodes.append({"id": r["id"], "kind": "hypothesis", "label": r["statement"][:80],
                          "status": r["status"]})
            if r["parent_id"]:
                edges.append({"source": r["parent_id"], "target": r["id"], "kind": "supersedes"})
        for r in self.conn.execute(
            "SELECT id, hypothesis_id, parent_run_id, seed, status FROM runs WHERE thread_id = ?",
            (thread_id,),
        ):
            nodes.append({"id": r["id"], "kind": "run", "label": f"{r['id']} (s{r['seed']})",
                          "status": r["status"]})
            if r["hypothesis_id"]:
                edges.append({"source": r["hypothesis_id"], "target": r["id"], "kind": "tests"})
            if r["parent_run_id"]:
                edges.append({"source": r["parent_run_id"], "target": r["id"],
                              "kind": "derived-from"})
        for r in self.conn.execute(
            "SELECT id, paper_id, claim FROM evidences WHERE thread_id = ?", (thread_id,)
        ):
            nodes.append({"id": r["id"], "kind": "evidence", "label": r["claim"][:80]})
            if r["paper_id"]:
                edges.append({"source": r["paper_id"], "target": r["id"], "kind": "supports"})
        for r in self.conn.execute(
            "SELECT claim_id, evidence_id FROM claim_sources WHERE thread_id = ?", (thread_id,)
        ):
            edges.append({"source": r["evidence_id"], "target": r["claim_id"], "kind": "cited-by"})
        return {"thread_id": thread_id, "nodes": nodes, "edges": edges}

    def close(self) -> None:
        self.conn.close()
        close = getattr(self.vectors, "close", None)
        if callable(close):
            close()
