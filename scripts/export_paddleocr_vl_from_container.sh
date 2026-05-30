#!/usr/bin/env bash
# 从正在运行的 paddleocr-vl-vllm 容器导出已下载的模型到本地目录（便于转离线包）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONTAINER="${1:-paddleocr-vl-vllm}"
TARGET="${2:-$ROOT/deploy/paddleocr-vl/models/PaddleOCR-VL}"

SRC_PATHS=(
  "/root/.cache/modelscope/hub/models/PaddlePaddle/PaddleOCR-VL"
  "/models/PaddleOCR-VL"
)

if ! docker ps --format '{{.Names}}' | grep -qx "$CONTAINER"; then
  echo "容器 $CONTAINER 未运行"
  exit 1
fi

mkdir -p "$TARGET"
found=0
for p in "${SRC_PATHS[@]}"; do
  if docker exec "$CONTAINER" test -f "$p/config.json" 2>/dev/null; then
    echo "==> 从 $CONTAINER:$p 导出到 $TARGET"
    rm -rf "${TARGET:?}"/*
    docker cp "$CONTAINER:$p/." "$TARGET/"
    found=1
    break
  fi
done

if [ "$found" -eq 0 ]; then
  echo "容器内未找到完整模型，请先联网启动一次或运行 download 脚本"
  exit 1
fi

bash "$ROOT/scripts/verify_paddleocr_vl_model.sh" "$TARGET"
echo "导出完成: $TARGET"
