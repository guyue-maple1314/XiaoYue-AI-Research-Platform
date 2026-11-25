"""T6 TR-6.1 真实图表抽数验证：解析论文 PDF → 选定 Figure → InternVL 抽数。

用法：
    python scripts/try_figure_extraction.py <pdf路径> [figure编号]

输出：Figure 区域信息 + InternVL 抽数 JSON + 裁剪图落盘路径。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.config import get_settings
from robo_scientist.figure_pipeline import extract_figure_from_region
from robo_scientist.gateway import ModelGateway
from robo_scientist.pdf_parser import parse_pdf
from robo_scientist.pdf_parser.parser import render_region


async def main() -> None:
    pdf_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/papers/ppo.pdf")
    target_number = int(sys.argv[2]) if len(sys.argv) > 2 else 1

    doc = parse_pdf(pdf_path)
    print(f"解析完成：{doc.num_pages} 页，{len(doc.sections)} 章节，"
          f"{len(doc.references)} 参考文献，{len(doc.anchors)} 引用锚点，"
          f"{len(doc.figure_regions)} 图区域，{len(doc.table_regions)} 表区域")

    figures = [f for f in doc.figure_regions if f.figure_number == target_number]
    if not figures:
        available = sorted({f.figure_number for f in doc.figure_regions})
        print(f"未找到 Figure {target_number}；可用编号：{available}")
        sys.exit(1)
    region = figures[0]
    print(f"选定 Figure {region.figure_number}（page {region.page}，bbox={region.bbox.model_dump()}）")
    print(f"图注: {region.caption[:120]}")

    settings = get_settings()
    out_dir = Path(settings.robo_data_dir) / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    crop_path = out_dir / f"{pdf_path.stem}_fig{target_number}.png"
    crop_path.write_bytes(render_region(pdf_path, region.bbox, dpi=200))
    print(f"裁剪图: {crop_path}（{crop_path.stat().st_size} bytes）")

    gateway = ModelGateway(settings)
    try:
        extractions = await extract_figure_from_region(gateway, pdf_path, region)
    finally:
        await gateway.aclose()

    stem = pdf_path.stem
    for i, extraction in enumerate(extractions, start=1):
        suffix = f"_p{i}" if len(extractions) > 1 else ""
        print(f"\n=== InternVL 抽数结果（面板 {i}/{len(extractions)}）===")
        print(extraction.model_dump_json(indent=2))
        result_path = out_dir / f"{stem}_fig{target_number}{suffix}_extraction.json"
        result_path.write_text(extraction.model_dump_json(indent=2), encoding="utf-8")
        print(f"已保存: {result_path}")


if __name__ == "__main__":
    asyncio.run(main())
