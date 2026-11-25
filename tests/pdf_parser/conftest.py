"""构造合成论文 PDF（PyMuPDF 写入），作为解析器的固定 fixture。"""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image


def _tiny_png(width: int = 200, height: int = 120) -> bytes:
    img = Image.new("RGB", (width, height), (220, 220, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_sample_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4

    y = 60
    # 标题
    page.insert_text((60, y), "Proximal Policy Optimization", fontsize=20, fontname="helv")
    y += 30
    # 作者
    page.insert_text((60, y), "John Schulman, Filip Wolski, Prafulla Dhariwal", fontsize=11, fontname="helv")
    y += 24
    # Abstract 小节标题（字号大于正文、加粗）
    page.insert_text((60, y), "Abstract", fontsize=14, fontname="helv")
    y += 20
    page.insert_textbox(
        pymupdf.Rect(60, y, 535, y + 80),
        "We propose a new family of policy gradient methods [1]. "
        "PPO alternates between sampling data and optimizing a surrogate objective [2,3].",
        fontsize=11,
    )
    y += 90
    # Introduction
    page.insert_text((60, y), "1 Introduction", fontsize=14, fontname="helv")
    y += 20
    page.insert_textbox(
        pymupdf.Rect(60, y, 535, y + 100),
        "Reinforcement learning algorithms have struggled with sample efficiency. "
        "Trust Region Policy Optimization [4] uses a KL constraint. We build on it [1].",
        fontsize=11,
    )
    y += 110
    # 方法小节
    page.insert_text((60, y), "2 Method", fontsize=14, fontname="helv")
    y += 20
    page.insert_textbox(
        pymupdf.Rect(60, y, 535, y + 60),
        "The clipped surrogate objective is the core contribution [2].",
        fontsize=11,
    )
    y += 70
    # 图：在页面画一个矩形框作为"图片区域"，并写图注
    fig_rect = pymupdf.Rect(60, y, 260, y + 120)
    page.draw_rect(fig_rect, color=(0, 0, 0))
    page.insert_image(fig_rect, stream=_tiny_png(200, 120))
    page.insert_text((60, y + 130), "Figure 1: Training curves of PPO.", fontsize=10, fontname="helv")
    y += 160
    # 表格区域 + 表注
    tbl_rect = pymupdf.Rect(60, y, 400, y + 60)
    page.draw_rect(tbl_rect, color=(0, 0, 0))
    page.insert_text((60, y + 70), "Table 1: Comparison of algorithms.", fontsize=10, fontname="helv")
    y += 90

    # 第二页：参考文献
    page2 = doc.new_page(width=595, height=842)
    y = 60
    page2.insert_text((60, y), "References", fontsize=14, fontname="helv")
    y += 24
    refs = [
        "1. John Schulman et al. Proximal Policy Optimization Algorithms. arXiv:1707.06347, 2017.",
        "2. Schulman et al. High-dimensional continuous control using generalized advantage estimation. ICLR, 2016.",
        "3. John Schulman, Sergey Levine. Trust Region Policy Optimization. ICML, 2015.",
        "4. Ronald J. Williams. Simple statistical gradient-following algorithms. Machine Learning, 1992.",
    ]
    for ref in refs:
        rect = pymupdf.Rect(60, y, 535, y + 50)
        page2.insert_textbox(rect, ref, fontsize=11)
        y += 52

    doc.save(str(path))
    doc.close()


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "ppo.pdf"
    build_sample_pdf(path)
    return path
