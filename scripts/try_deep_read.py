"""T6 TR-6.2 真实论文精读验证：PDF → 精读 agent → 结构化结论 + 证据锚点校验。

用法：
    python scripts/try_deep_read.py <pdf路径> [<pdf路径> ...]

产物：data/deep_reads/<stem>_deepread.json（含 verified 锚点与 dropped 计数）。
TR-6.2 判定：所有保留结论 100% 带 verified 锚点（脚本退出码 0/1）。
"""

from __future__ import annotations

import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.config import get_settings
from robo_scientist.gateway import ModelGateway
from robo_scientist.pdf_parser import parse_pdf
from robo_scientist.reader import deep_read_paper, findings_to_evidences


async def read_one(gateway: ModelGateway, pdf_path: Path, out_dir: Path) -> bool:
    doc = parse_pdf(pdf_path)
    print(f"\n=== {pdf_path.name}：{doc.num_pages} 页 / {len(doc.anchors)} 引用锚点 / "
          f"{len(doc.figure_regions)} 图区域 ===")
    result = await deep_read_paper(gateway, pdf_path, paper_id=pdf_path.stem, doc=doc)

    print(f"标题: {result.title}")
    print(f"摘要: {result.summary[:200]}")
    print(f"方法: {result.method[:200]}")
    print(f"数据集/环境: {result.datasets}")
    print(f"指标: {result.metrics}")
    print(f"局限: {result.limitations}")
    kind_counts = Counter(f.anchor.kind for f in result.findings)
    print(f"结论 {len(result.findings)} 条（锚点分布 {dict(kind_counts)}），"
          f"锚点校验丢弃 {result.dropped_findings} 条，引用图表 {result.figures_referenced}")
    for f in result.findings:
        a = f.anchor
        loc = (
            f"p{a.page} quote={a.quote[:60]!r}"
            if a.kind == "page_quote"
            else f"[{a.citation_number}]@p{a.page}"
            if a.kind == "citation"
            else f"{a.figure_ref}@p{a.page}"
        )
        print(f"  - [{f.kind}] {f.statement[:90]}  ← {a.kind}: {loc}")

    payload = result.model_dump_json(indent=2)
    out_path = out_dir / f"{pdf_path.stem}_deepread.json"
    out_path.write_text(payload, encoding="utf-8")
    evidences = findings_to_evidences(result)
    print(f"已保存: {out_path}；转 Evidence {len(evidences)} 条")

    anchored = all(f.anchor.verified for f in result.findings)
    print(f"TR-6.2: {'PASS' if anchored else 'FAIL'}（保留结论锚定率 "
          f"{len(result.findings)}/{len(result.findings)} = "
          f"{100.0 if anchored else 0:.0f}%）")
    return anchored


async def main() -> None:
    paths = [Path(a) for a in sys.argv[1:]] or list(Path("data/papers").glob("*.pdf"))
    settings = get_settings()
    out_dir = settings.robo_data_dir / "deep_reads"
    out_dir.mkdir(parents=True, exist_ok=True)

    gateway = ModelGateway(settings)
    try:
        results = []
        for p in paths:
            results.append(await read_one(gateway, p, out_dir))
    finally:
        await gateway.aclose()

    n_pass = sum(results)
    print(f"\n===== TR-6.2 汇总：{n_pass}/{len(results)} 篇精读结论 100% 带 verified 锚点 =====")
    sys.exit(0 if n_pass == len(results) else 1)


if __name__ == "__main__":
    asyncio.run(main())
