"""生成演示视频（T20）：真实工作台截图 + 图文卡 → MP4（约 3 分钟）。

流程：启动本地 API → Edge 无头截图（七个视图）→ PIL 合成带字幕的帧 → ffmpeg 拼接。
用法：python scripts/make_demo_video.py [--port 8012] [--out docs/demo_video.mp4]
前置：先运行 scripts/seed_demo.py；本机需 Edge（Windows 自带）与 imageio-ffmpeg。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

W, H = 1440, 900
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
FONT_PATH = r"C:\Windows\Fonts\msyh.ttc"
BG = (14, 17, 22)
PANEL = (27, 34, 44)
TEXT = (231, 236, 243)
MUTED = (139, 151, 168)
ACCENT = (79, 140, 255)
GREEN = (85, 197, 152)


def _font(size: int):
    from PIL import ImageFont

    return ImageFont.truetype(FONT_PATH, size)


def card(title: str, lines: list[str], *, accent: bool = False, kicker: str = "") -> object:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    y = 210 if not kicker else 180
    if kicker:
        d.text((90, 140), kicker, font=_font(24), fill=MUTED)
    d.text((90, y), title, font=_font(58), fill=TEXT)
    d.rectangle([90, y + 92, 250, y + 100], fill=ACCENT if not accent else GREEN)
    ty = y + 150
    for line in lines:
        color = TEXT if not accent else GREEN
        d.text((90, ty), line, font=_font(30), fill=color)
        ty += 62
    d.text((90, H - 60), "知机 RoboScientist · 多金多参 · 兴智杯 AI4S", font=_font(20), fill=MUTED)
    return img


def shot_frame(path: Path, caption: str, sub: str = "") -> object:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), BG)
    if path.exists():
        pic = Image.open(path).convert("RGB")
        pic = pic.resize((W, H - 92), Image.LANCZOS)
        img.paste(pic, (0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([0, H - 92, W, H], fill=PANEL)
    d.text((40, H - 74), caption, font=_font(28), fill=TEXT)
    if sub:
        d.text((40, H - 38), sub, font=_font(20), fill=MUTED)
    return img


def edge_screenshot(url: str, out: Path, user_dir: Path) -> bool:
    edge = next((p for p in EDGE_CANDIDATES if Path(p).exists()), "")
    if not edge:
        return False
    tmp_png = Path(tempfile.gettempdir()) / f"robo_shot_{abs(hash(url)) % 100000}.png"
    if tmp_png.exists():
        tmp_png.unlink()
    cmd = [
        edge, "--headless", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
        "--no-first-run", "--no-default-browser-check", f"--user-data-dir={user_dir}",
        "--window-size=1440,900", "--virtual-time-budget=9000",
        f"--screenshot={tmp_png}", url,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 45
    while time.time() < deadline:
        if tmp_png.exists() and tmp_png.stat().st_size > 10_000:
            break
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    if proc.poll() is None:
        proc.kill()
    if tmp_png.exists() and tmp_png.stat().st_size > 10_000:
        shutil.copy2(tmp_png, out)
        return True
    return False


def wait_health(port: int, timeout: float = 60) -> bool:
    import httpx

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=3)
            if r.status_code == 200:
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
    return False


def render_video(frames: list[tuple[Path, float]], out: Path) -> bool:
    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    list_file = frames[0][0].parent / "concat.txt"
    lines = []
    for p, dur in frames:
        lines.append(f"file '{p.as_posix()}'")
        lines.append(f"duration {dur}")
    list_file.write_text("\n".join(lines), encoding="utf-8")
    cmd = [
        ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-vf", "scale=1280:800,format=yuv420p", "-r", "30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "23",
        "-movflags", "+faststart", str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        print(proc.stderr[-1500:])
    return out.exists() and out.stat().st_size > 50_000


VIEWS = [
    ("home", "① 总览 / 新建研究", "研究问题、场景选择与项目概览"),
    ("board", "② 研究看板", "11 阶段时间线 · 当前任务 · 未决事项"),
    ("stream", "③ 多智能体实时消息流", "SSE 实时事件 · 工具调用默认折叠 · token 角标"),
    ("experiment", "④ 实验视图", "实验 DSL · run 列表 · 跨种子均值学习曲线"),
    ("literature", "⑤ 文献与证据", "论文卡片 · 证据锚点核验 · 语义检索"),
    ("report", "⑥ 技术报告", "8 节结构 · 行内证据引用 · 图表内嵌"),
    ("graph", "⑦ 谱系图", "假设 / 实验运行 / 证据 的节点与边"),
    ("usage", "⑧ 用量与追踪", "调用次数 · token · 缓存命中 · 失败"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8012)
    ap.add_argument("--out", default="docs/demo_video.mp4")
    ap.add_argument("--frames", default="docs/demo_frames")
    ap.add_argument("--keep-server", action="store_true", help="复用已在运行的端口")
    args = ap.parse_args()

    frame_dir = ROOT / args.frames
    frame_dir.mkdir(parents=True, exist_ok=True)
    out = ROOT / args.out
    server: subprocess.Popen | None = None
    tmp_user = Path(tempfile.mkdtemp(prefix="edge-demo-"))

    if not args.keep_server:
        env = dict(os.environ, ROBO_API_PORT=str(args.port), PYTHONDONTWRITEBYTECODE="1")
        server = subprocess.Popen(
            [sys.executable, "-m", "robo_scientist.api.server"],
            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    try:
        if not wait_health(args.port):
            print("✗ API 未就绪（先运行 scripts/seed_demo.py）")
            return 2
        base = f"http://127.0.0.1:{args.port}/?project=demo-clip-eps&nostream=1"
        frames: list[tuple[Path, float]] = []

        title = card("知机 RoboScientist", [
            "基于书生大模型的机器人学科自主科研智能体",
            "多金多参队 · 兴智杯 AI4S 方向",
        ])
        p0 = frame_dir / "00_title.png"
        title.save(p0)
        frames.append((p0, 6.0))

        pain = card("痛点：一次机器人学研究，以周计", [
            "文献与实验脱节：结论找不到证据锚点",
            "统计不严谨：只报 p 值，没有效应量与置信区间",
            "复现困难：环境、种子、原始数据与图表缺失",
            "重复劳动：同一套流程反复手工执行",
        ], kicker="WHY")
        p1 = frame_dir / "01_pain.png"
        pain.save(p1)
        frames.append((p1, 12.0))

        arch = card("系统总览", [
            "11 节点 LangGraph 状态机 + 七角色协作",
            "MCP 工具开放 · A2A 协作开放 · SKILL.md 技能开放",
            "证据链：每条结论绑定论文页与引文锚点",
            "统计严谨：效应量 + bootstrap CI + 多重比较校正",
        ], kicker="SYSTEM")
        p2 = frame_dir / "02_arch.png"
        arch.save(p2)
        frames.append((p2, 12.0))

        intro = card("研究工作台：九个视图", [
            "看板 / 消息流 / 审批 / 实验 / 文献 / 报告 / 谱系 / 用量",
            "零 Node 依赖，FastAPI 直接托管，一条命令启动",
            "SSE 实时事件流，工具调用默认折叠",
        ], kicker="WORKBENCH")
        p2b = frame_dir / "02b_workbench.png"
        intro.save(p2b)
        frames.append((p2b, 8.0))

        for i, (view, cap, sub) in enumerate(VIEWS, start=3):
            png = frame_dir / f"{i:02d}_{view}.png"
            url = f"{base}&view={view}"
            ok = edge_screenshot(url, png, tmp_user)
            print(f"  截图 {view}: {'✓' if ok else '✗ 使用占位卡'}")
            if not ok:
                card(cap, [sub, "（截图失败，请检查本地服务）"]).save(png)
            framed = shot_frame(png, cap, sub)
            framed_path = frame_dir / f"{i:02d}_{view}_framed.png"
            framed.save(framed_path)
            frames.append((framed_path, 11.0))

        result = card("场景 A 实测结果", [
            "416.8 秒完成 · 七角色全部活跃",
            "13 条证据全部被报告引用（覆盖率 100%）",
            "6/6 run 成功 · 复现包按 RUNBOOK 重跑 82 秒",
            "结论「未支持假设」如实报告，不做过度解读",
        ], kicker="RESULT", accent=True)
        p11 = frame_dir / "11_result.png"
        result.save(p11)
        frames.append((p11, 12.0))

        ev = card("评测与消融（2 题 × 4 配置）", [
            "完成率 100% · 结论一致率 100% · 引用覆盖 91–96%",
            "full / single_agent / no_memory / no_review",
            "角色数 7 vs 1 vs 7 vs 6；所有数字可由日志重算",
            "如实说明：简单题上消融未降低一致率，差异在鲁棒性",
        ], kicker="EVAL")
        p12 = frame_dir / "12_eval.png"
        ev.save(p12)
        frames.append((p12, 12.0))

        ros = card("场景 B：ROS2 / Nav2（如实说明）", [
            "镜像骨架 + 导航矩阵 MCP 已交付",
            "模拟后端 2 规划器 × 2 密度 × 10 episodes 可复现",
            "真机 Gazebo 矩阵需 Linux 主机，尚未执行",
            "不把模拟结果冒充真机结论",
        ], kicker="ROS2")
        p13 = frame_dir / "13_ros2.png"
        ros.save(p13)
        frames.append((p13, 10.0))

        repro = card("复现与部署", [
            "复现包：报告 / DSL / 原始 runs / 图表 / 证据索引 / RUNBOOK / sha256",
            "方式 A 无需 API Key：6/6 runs、82 秒重跑成功",
            "固定种子偏差 0.00%（阈值 10%）",
            "Docker core profile 一键脚本：scripts/linux_core_repro.sh",
        ], kicker="REPRODUCE")
        p13b = frame_dir / "13b_repro.png"
        repro.save(p13b)
        frames.append((p13b, 10.0))

        close = card("我们不制造论文，", ["我们制造可被检验的结论。"],
                     kicker="THANK YOU", accent=True)
        p14 = frame_dir / "14_close.png"
        close.save(p14)
        frames.append((p14, 8.0))

        ok = render_video(frames, out)
        size_mb = out.stat().st_size / 1024 / 1024 if out.exists() else 0
        print(f"{'✓' if ok else '✗'} 视频：{out}（{size_mb:.1f} MB，{len(frames)} 帧）")
        print(f"截图目录：{frame_dir}")
        return 0 if ok else 1
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
        shutil.rmtree(tmp_user, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
