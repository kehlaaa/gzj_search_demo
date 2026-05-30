#!/usr/bin/env bash
# 在有网环境下载 PaddleOCR-VL 模型到本地，供离线部署使用。
# 用法: bash scripts/download_paddleocr_vl_model.sh [目标目录]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET_DIR="${1:-$ROOT/deploy/paddleocr-vl/models/PaddleOCR-VL}"
MODEL_ID="PaddlePaddle/PaddleOCR-VL"

echo "==> 目标目录: $TARGET_DIR"
mkdir -p "$TARGET_DIR"

download_via_modelscope() {
  python3 - <<PY
from modelscope import snapshot_download
path = snapshot_download(
    "${MODEL_ID}",
    local_dir="${TARGET_DIR}",
    revision="master",
)
print(path)
PY
}

download_via_huggingface() {
  python3 - <<PY
from huggingface_hub import snapshot_download
path = snapshot_download(
    repo_id="${MODEL_ID}",
    local_dir="${TARGET_DIR}",
    local_dir_use_symlinks=False,
)
print(path)
PY
}

if python3 -c "import modelscope" 2>/dev/null; then
  echo "==> 使用 ModelScope 下载..."
  download_via_modelscope
elif python3 -c "import huggingface_hub" 2>/dev/null; then
  echo "==> 使用 HuggingFace Hub 下载..."
  download_via_huggingface
else
  echo "请先安装下载工具之一:"
  echo "  pip install modelscope"
  echo "  或 pip install huggingface_hub"
  exit 1
fi

echo "==> 下载完成，校验文件..."
bash "$ROOT/scripts/verify_paddleocr_vl_model.sh" "$TARGET_DIR"

echo ""
echo "离线迁移：将整个目录打包拷贝到目标机相同路径"
echo "  tar -czf PaddleOCR-VL.tar.gz -C $(dirname "$TARGET_DIR") $(basename "$TARGET_DIR")"
echo "  scp PaddleOCR-VL.tar.gz user@offline-host:~/"
echo "  tar -xzf PaddleOCR-VL.tar.gz -C deploy/paddleocr-vl/models/"
