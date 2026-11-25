#!/usr/bin/env bash
# 干净 Ubuntu 22.04 一键复现（T21 / TR-21.1）——由**非作者**在云主机执行并留存日志
# 用法：
#   bash scripts/linux_core_repro.sh                # 构建 + 启动 + 健康检查 + 两次定种子跑
#   bash scripts/linux_core_repro.sh --no-build     # 复用已有镜像
# 前置：安装 Docker + compose 插件；仓库根目录执行；.env 中填写 INTERN_API_KEY（可选）
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

BUILD_FLAG="--build"
[ "${1:-}" = "--no-build" ] && BUILD_FLAG=""
LOG_DIR="repro_logs/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$LOG_DIR"
exec > >(tee -a "$LOG_DIR/run.log") 2>&1

echo "== 环境 =="
uname -a
docker --version || { echo "✗ 未安装 Docker"; exit 1; }
docker compose version || { echo "✗ 未安装 compose 插件"; exit 1; }

echo "== 启动 core profile（api + sandbox） =="
docker compose --profile core up -d $BUILD_FLAG || exit 1

echo "== 等待健康检查 =="
for i in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/api/health || true)
  if [ "$code" = "200" ]; then echo "✓ health 200（第 ${i} 次尝试）"; break; fi
  sleep 3
done
[ "$code" = "200" ] || { echo "✗ health 未就绪"; docker compose logs --tail=80 api; exit 1; }

echo "== 容器内环境自检 =="
docker compose exec -T api python scripts/repro_check.py --env-only || exit 1

echo "== 固定种子复现（两次，比较偏差 ≤10%） =="
docker compose exec -T api python scripts/repro_check.py \
  --dsl data/plans/q1-ppo-clip-eps_design.json --timesteps 600 --seeds 0,1 \
  --out data/repro_check.json || exit 1

echo "== 关键产物 =="
docker compose exec -T api ls -lh data/exports | tail -5 || true
docker compose exec -T api ls -lh data/repro_check.json || true

echo "✓ 完成。日志：$LOG_DIR/run.log；请把 data/repro_check.json 与 health 输出贴进任务书 TR-21.1。"
echo "停止服务：docker compose --profile core down"
