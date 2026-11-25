"""AST 静态门禁测试。"""

from __future__ import annotations

from mcp_servers.sandbox.policy import lint_source


def codes(source: str) -> list[str]:
    return [v.code for v in lint_source(source)]


def test_blocked_network_imports():
    assert codes("import requests") == ["RS2001"]
    assert codes("import socket\n") == ["RS2001"]
    assert codes("from urllib.request import urlopen") == ["RS2001"]
    assert codes("from http.client import HTTPSConnection") == ["RS2001"]
    assert codes("import urllib\n") == ["RS2001"]
    # 嵌套函数内同样被 walk 命中
    src = "def f():\n    import httpx\n"
    assert codes(src) == ["RS2001"]


def test_blocked_process_and_native_imports():
    assert "RS2001" in codes("import subprocess")
    assert "RS2001" in codes("import ctypes")
    assert "RS2001" in codes("import multiprocessing")
    assert "RS2001" in codes("import threading")


def test_allowed_imports():
    assert codes("import urllib.parse") == []
    assert codes("from urllib.parse import urlparse, parse_qs") == []
    assert codes("import os, sys, json, math, pathlib, numpy, pandas") == []


def test_blocked_dangerous_calls():
    violations = lint_source('import os\nos.system("rm -rf /")')
    assert any(v.code == "RS2002" and v.line == 2 for v in violations)
    assert "RS2002" in codes("import os\nos.execv('/bin/sh', [])")
    assert "RS2002" in codes("import os\nos.spawnl(1, 'x')")
    assert "RS2002" in codes("import shutil\nshutil.rmtree('/tmp/x')")
    assert "RS2002" in codes("os.startfile('x')")


def test_blocked_builtins():
    assert codes("eval('1+1')") == ["RS2003"]
    assert codes("exec('x=1')") == ["RS2003"]
    assert codes("__import__('os')") == ["RS2003"]
    assert codes("compile('1', '<s>', 'eval')") == ["RS2003"]
    assert codes("answer = input()") == ["RS2003"]


def test_normal_scientific_code_passes():
    src = """
import json
from pathlib import Path
import numpy as np

def main():
    x = np.arange(10)
    Path("out").mkdir(exist_ok=True)
    with open("out/metrics.json", "w") as f:
        json.dump({"mean": float(x.mean())}, f)
"""
    assert lint_source(src) == []


def test_relative_file_write_passes_static_check():
    # 路径越界由运行时 audit hook 判定（第二层）
    assert lint_source('open("results/run1.csv", "w")') == []
    # 动态导入静态查不到，同样留给 audit hook
    assert lint_source("import importlib\nimportlib.import_module('socket')") == []


def test_syntax_error_reported():
    violations = lint_source("def f(:\n")
    assert len(violations) == 1 and violations[0].code == "RS2000"
    assert violations[0].line == 1
