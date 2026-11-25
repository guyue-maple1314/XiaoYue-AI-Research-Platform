"""TR-2.2 并发压测：验证网关令牌桶在限额下的排队行为与吞吐。

用法：
  python scripts/concurrency_test.py --n 8                 # 基线并发（应全部成功）
  python scripts/concurrency_test.py --n 8 --burst 36      # 超限突发（观察排队而非报错）

产物：data/concurrency_test.json（含每次调用延迟/状态/错误）。
说明：提额审批通过后，把 INTERN_RATE_LIMIT_RPM 调大再跑一次，与本次基线对比即可完成 TR-2.2。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from robo_scientist.config import get_settings  # noqa: E402
from robo_scientist.gateway import ModelGateway  # noqa: E402
from robo_scientist.gateway.models import ModelRole  # noqa: E402


async def call_one(gateway: ModelGateway, idx: int) -> dict:
    t0 = time.time()
    try:
        resp = await gateway.chat(
            [{"role": "user", "content": f"只回复 OK-{idx}，不要任何其它文字。"}],
            role=ModelRole.LIGHT,
            max_tokens=16,
            thinking=False,
            purpose="concurrency-test",
            use_cache=False,
        )
        return {
            "idx": idx,
            "ok": True,
            "latency_ms": round((time.time() - t0) * 1000, 1),
            "content": resp.content[:20],
            "tokens": getattr(resp, "total_tokens", None),
        }
    except Exception as exc:  # noqa: BLE001 - 记录失败类型（如 429）
        return {
            "idx": idx,
            "ok": False,
            "latency_ms": round((time.time() - t0) * 1000, 1),
            "error": f"{type(exc).__name__}: {exc}"[:200],
        }


async def run_batch(gateway: ModelGateway, n: int, offset: int = 0) -> dict:
    t0 = time.time()
    results = await asyncio.gather(*(call_one(gateway, offset + i) for i in range(n)))
    wall = time.time() - t0
    ok = [r for r in results if r["ok"]]
    lat = sorted(r["latency_ms"] for r in ok)
    return {
        "n": n,
        "wall_sec": round(wall, 2),
        "success": len(ok),
        "failed": n - len(ok),
        "throughput_rpm": round(n / wall * 60, 1) if wall > 0 else 0,
        "latency_ms": {
            "min": lat[0] if lat else None,
            "p50": lat[len(lat) // 2] if lat else None,
            "max": lat[-1] if lat else None,
        },
        "errors": [r["error"] for r in results if not r["ok"]][:5],
        "results": results,
    }


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--burst", type=int, default=0, help=">0 时额外跑一轮超限突发")
    ap.add_argument("--out", default="data/concurrency_test.json")
    args = ap.parse_args()

    settings = get_settings()
    if not settings.api_configured:
        print("✗ 未配置 INTERN_API_KEY，无法压测")
        return 2
    gateway = ModelGateway(settings)
    print(f"RPM 上限：{settings.intern_rate_limit_rpm}　模型：{settings.intern_model_light}")
    report: dict = {"rpm": settings.intern_rate_limit_rpm, "model": settings.intern_model_light}
    try:
        base = await run_batch(gateway, args.n)
        report["baseline"] = base
        print(f"[基线] n={base['n']} 成功 {base['success']} 失败 {base['failed']} "
              f"耗时 {base['wall_sec']}s 吞吐 {base['throughput_rpm']} rpm "
              f"p50={base['latency_ms']['p50']}ms")
        if args.burst:
            burst = await run_batch(gateway, args.burst, offset=1000)
            report["burst"] = burst
            print(f"[突发] n={burst['n']} 成功 {burst['success']} 失败 {burst['failed']} "
                  f"耗时 {burst['wall_sec']}s 吞吐 {burst['throughput_rpm']} rpm "
                  f"p50={burst['latency_ms']['p50']}ms max={burst['latency_ms']['max']}ms")
            verdict = ("排队未报错（令牌桶生效）" if burst["failed"] == 0
                       else "出现失败：" + "; ".join(burst["errors"])[:200])
            report["verdict"] = verdict
            print(f"[结论] {verdict}")
        else:
            report["verdict"] = "基线并发通过" if base["failed"] == 0 else "基线出现失败"
    finally:
        await gateway.aclose()

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告：{out}")
    return 0 if report.get("verdict", "").startswith(("基线并发通过", "排队未报错")) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
