"""reader 测试固定件：双页合成论文 PDF（含引用锚点 [1][2,3][4]、Figure 1、References）。"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest


def build_sample_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 60
    page.insert_text((60, y), "Proximal Policy Optimization", fontsize=20, fontname="helv")
    y += 30
    page.insert_text((60, y), "John Schulman, Filip Wolski, Prafulla Dhariwal", fontsize=11, fontname="helv")
    y += 24
    page.insert_text((60, y), "Abstract", fontsize=14, fontname="helv")
    y += 20
    page.insert_textbox(
        pymupdf.Rect(60, y, 535, y + 80),
        "We propose a new family of policy gradient methods [1]. "
        "PPO alternates between sampling data and optimizing a surrogate objective [2,3].",
        fontsize=11,
    )
    y += 90
    page.insert_text((60, y), "1 Introduction", fontsize=14, fontname="helv")
    y += 20
    page.insert_textbox(
        pymupdf.Rect(60, y, 535, y + 100),
        "Reinforcement learning algorithms have struggled with sample efficiency. "
        "Trust Region Policy Optimization [4] uses a KL constraint. We build on it [1].",
        fontsize=11,
    )
    y += 110
    page.insert_text((60, y), "2 Method", fontsize=14, fontname="helv")
    y += 20
    page.insert_textbox(
        pymupdf.Rect(60, y, 535, y + 60),
        "The clipped surrogate objective is the core contribution [2].",
        fontsize=11,
    )
    y += 70
    fig_rect = pymupdf.Rect(60, y, 260, y + 120)
    page.draw_rect(fig_rect, color=(0, 0, 0))
    page.insert_text((60, y + 130), "Figure 1: Training curves of PPO.", fontsize=10, fontname="helv")

    page2 = doc.new_page(width=595, height=842)
    y = 60
    page2.insert_text((60, y), "References", fontsize=14, fontname="helv")
    y += 24
    for ref in [
        "1. John Schulman et al. Proximal Policy Optimization Algorithms. arXiv:1707.06347, 2017.",
        "2. Schulman et al. High-dimensional continuous control using generalized advantage estimation. ICLR, 2016.",
        "3. John Schulman, Sergey Levine. Trust Region Policy Optimization. ICML, 2015.",
        "4. Ronald J. Williams. Simple statistical gradient-following algorithms. Machine Learning, 1992.",
    ]:
        page2.insert_textbox(pymupdf.Rect(60, y, 535, y + 50), ref, fontsize=11)
        y += 52
    doc.save(str(path))
    doc.close()


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "ppo.pdf"
    build_sample_pdf(path)
    return path
