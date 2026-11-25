"""实验执行自修复闭环（FR-18 / TR-9.1，T9）。

流程：train → 失败 → 分类 →（可修类）LLM 补丁 → 白名单校验应用 → 重跑，K≤3；
方案不可行/未知类升级 PI；留痕 repairs/<run_key>.json（含每轮错误/分类/补丁/diff）。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from mcp_servers.rl_lab.runner import train_and_eval
from mcp_servers.rl_lab.schemas import RunResult, RunSpec
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.repair.classifier import classify_failure, is_repairable

RepairStatus = Literal["success", "recovered", "escalated", "exhausted"]


@dataclass
class RepairOutcome:
    status: RepairStatus
    result: RunResult | None
    rounds: int  # 实际补丁轮数（0=首轮即成功）
    error_class: str  # 首轮失败分类（成功时为 ""）
    log_path: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)


class RepairLoop:
    """失败 → 分类 → 补丁 → 重跑；全程留痕，幂等（基于同 RunSpec 重试）。"""

    def __init__(
        self,
        gateway: ModelGateway,
        out_root: str | Path,
        *,
        max_rounds: int = 3,
        keep_model: bool = False,
    ) -> None:
        self.gateway = gateway
        self.out_root = Path(out_root)
        self.max_rounds = max_rounds
        self.keep_model = keep_model

    async def run(self, spec: RunSpec) -> RepairOutcome:
        current = spec
        attempts: list[dict[str, Any]] = []
        first_error_class = ""
        started = time.time()
        status: RepairStatus = "exhausted"
        final: RunResult | None = None
        rounds = 0

        for round_i in range(self.max_rounds + 1):  # 首次尝试 + K 次修复
            result = train_and_eval(current, self.out_root, keep_model=self.keep_model)
            final = result
            entry: dict[str, Any] = {
                "round": round_i,
                "spec_snapshot": current.model_dump(),
                "status": result.status,
                "error": result.error,
                "wallclock_sec": round(result.wallclock_sec, 1),
            }
            if result.status == "success":
                entry["action"] = "none"
                attempts.append(entry)
                status = "success" if round_i == 0 else "recovered"
                rounds = round_i
                break

            klass = classify_failure(result.error or "")
            entry["class"] = klass.value
            if round_i == 0:
                first_error_class = klass.value

            if not is_repairable(klass):
                entry["action"] = "escalate-to-PI"
                attempts.append(entry)
                status = "escalated"
                rounds = round_i
                break
            if round_i == self.max_rounds:
                entry["action"] = "no-more-rounds"
                attempts.append(entry)
                status = "exhausted"
                rounds = round_i
                break

            from robo_scientist.repair.patcher import apply_patch, propose_patch

            patch = await propose_patch(self.gateway, current, result, klass)
            if patch is None or patch.get("action") != "patch":
                entry["action"] = "give-up"
                entry["patch"] = patch
                attempts.append(entry)
                status = "exhausted"
                rounds = round_i
                break
            current, diff = apply_patch(current, patch)
            entry["action"] = "patched"
            entry["patch"] = patch
            entry["diff"] = diff
            entry["reason"] = patch.get("reason", "")
            attempts.append(entry)
            rounds = round_i + 1

        log_path = self._write_log(spec, status, rounds, first_error_class, attempts,
                                   time.time() - started)
        return RepairOutcome(
            status=status,
            result=final,
            rounds=rounds,
            error_class=first_error_class,
            log_path=str(log_path),
            attempts=attempts,
        )

    def _write_log(
        self,
        spec: RunSpec,
        status: RepairStatus,
        rounds: int,
        first_error_class: str,
        attempts: list[dict[str, Any]],
        duration_sec: float,
    ) -> Path:
        repairs_dir = self.out_root / "repairs"
        repairs_dir.mkdir(parents=True, exist_ok=True)
        safe_key = spec.run_key.replace("/", "_")
        path = repairs_dir / f"{safe_key}.json"
        path.write_text(
            json.dumps(
                {
                    "run_key": spec.run_key,
                    "original_spec": spec.model_dump(),
                    "final_status": status,
                    "rounds": rounds,
                    "first_error_class": first_error_class,
                    "duration_sec": round(duration_sec, 1),
                    "attempts": attempts,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return path