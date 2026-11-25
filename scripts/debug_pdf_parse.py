"""诊断真实论文解析问题：引用格式/References/矢量图。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pymupdf

from robo_scientist.pdf_parser import parse_pdf

pdf = Path(sys.argv[1] if len(sys.argv) > 1 else "data/papers/ppo.pdf")
doc = parse_pdf(pdf)

print("=== 章节标题 ===")
for s in doc.sections:
    print(f"  L{s.level} p{s.page}: {s.title[:60]}")

print("\n=== 引用样例（第2页 spans 中含 [ 或 ] 的）===")
count = 0
for span in doc.spans:
    if span.page == 1 and ("[" in span.text or "]" in span.text) and count < 10:
        print(f"  p{span.page} {span.font_name}@{span.font_size}: {span.text[:80]!r}")
        count += 1

print("\n=== 全文引用正则命中数 ===")
hits = re.findall(r"\[(\d{1,4}(?:[,-]\d{1,4})*)\]", doc.text)
print(f"  {len(hits)} 处，样例: {hits[:10]}")

raw = pymupdf.open(str(pdf))
print("\n=== 每页 raster 图与矢量绘图聚类 ===")
for i in range(min(6, raw.page_count)):
    page = raw.load_page(i)
    imgs = page.get_image_info()
    clusters = page.cluster_drawings()
    big = [c for c in clusters if c.width > 100 and c.height > 80]
    print(f"  p{i}: raster={len(imgs)} drawings_clusters={len(clusters)} big_clusters={len(big)}")
    for c in big[:3]:
        print(f"      cluster bbox=({c.x0:.0f},{c.y0:.0f},{c.x1:.0f},{c.y1:.0f})")

print("\n=== Figure/Table caption 样例 ===")
cap = 0
for span in doc.spans:
    if re.match(r"^(Figure|Fig\.|Table)\s*\d", span.text.strip()) and cap < 8:
        print(f"  p{span.page}: {span.text.strip()[:70]!r}")
        cap += 1
