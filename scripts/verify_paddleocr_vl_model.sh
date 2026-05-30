#!/usr/bin/env bash
# 校验本地 PaddleOCR-VL 模型目录是否可用于离线 vLLM 启动
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODEL_DIR="${1:-$ROOT/deploy/paddleocr-vl/models/PaddleOCR-VL}"

echo "==> 校验模型目录: $MODEL_DIR"

if [ ! -d "$MODEL_DIR" ]; then
  echo "错误: 目录不存在。请先运行: bash scripts/download_paddleocr_vl_model.sh"
  exit 1
fi

missing=0
for f in config.json tokenizer_config.json; do
  if [ ! -f "$MODEL_DIR/$f" ]; then
    echo "缺少: $f"
    missing=1
  fi
done

# 权重文件：safetensors 或 bin（含子目录）
if ! find "$MODEL_DIR" -maxdepth 2 \( -name '*.safetensors' -o -name '*.bin' \) | grep -q .; then
  echo "缺少: 模型权重 (*.safetensors 或 *.bin)"
  missing=1
fi

if [ "$missing" -ne 0 ]; then
  echo "模型目录不完整，请重新下载或检查解压路径。"
  exit 1
fi

echo "校验通过。"
du -sh "$MODEL_DIR"
ls -lh "$MODEL_DIR" | head -15
