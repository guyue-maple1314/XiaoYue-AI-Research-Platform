# RoboScientist 代码执行沙箱镜像
# 原则：最小依赖、默认禁网（compose 中 network_mode: none）、非 root
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# 科学计算基础栈（torch/sb3 等重型依赖由 rl_lab 专用镜像/文档另行说明）
RUN pip install --upgrade pip && \
    pip install \
      "numpy>=1.24" "pandas>=2.0" "scipy>=1.11" \
      "matplotlib>=3.8" "statsmodels>=0.14" "scikit-learn>=1.3" \
      "pymupdf>=1.24" "Pillow>=10.0" "seaborn>=0.13"

# 非 root 用户运行实验代码
RUN useradd -m -u 1000 experimenter
WORKDIR /workspace
RUN chown -R experimenter:experimentor /workspace || chown -R experimenter:experimenter /workspace
USER experimenter

CMD ["sleep", "infinity"]
