# PaddleOCR-VL 离线部署文档（vLLM）

本文说明如何在**无外网**环境部署 PaddleOCR-VL 推理服务，供检索服务 `/api/ocr/latex`、`/api/search/image` 调用。  
当前 NVIDIA GPU 与未来 **华为昇腾 910B NPU** 均通过 **vLLM** 提供 OpenAI 兼容 API，**模型权重统一放在本地目录**。

---

## 1. 模型版本

| 项 | 值 |
|---|---|
| 模型 | **PaddleOCR-VL-0.9B**（PaddleOCR-VL v1 的 VLM 组件） |
| 推理框架 | vLLM OpenAI API（`vllm serve`） |
| API 模型名 | `PaddleOCR-VL-0.9B`（`--served-model-name`） |
| 本地目录 | `deploy/paddleocr-vl/models/PaddleOCR-VL/` |

---

## 2. 目录结构

```text
deploy/paddleocr-vl/
├── .env.example              # NVIDIA GPU 配置模板
├── .env.ascend.example       # 昇腾 910B 配置模板
├── docker-compose.yml        # NVIDIA 离线部署
├── docker-compose.ascend.yml # 910B NPU 离线部署（vLLM-Ascend）
└── models/
    └── PaddleOCR-VL/         # 本地模型权重（不入 git，需下载或拷贝）
        ├── config.json
        ├── tokenizer_config.json
        └── *.safetensors

scripts/
├── download_paddleocr_vl_model.sh   # 联网环境一次性下载
└── verify_paddleocr_vl_model.sh     # 离线启动前校验
```

---

## 3. 联网环境：下载模型到本地

在可访问 ModelScope / HuggingFace 的机器上执行：

```bash
cd /path/to/gzj_search_demo

# 安装下载工具（二选一）
pip install modelscope
# 或 pip install huggingface_hub

bash scripts/download_paddleocr_vl_model.sh
bash scripts/verify_paddleocr_vl_model.sh
```

**或**从已联网启动过的容器导出（无需重新下载）：

```bash
bash scripts/export_paddleocr_vl_from_container.sh
```

默认下载到：`deploy/paddleocr-vl/models/PaddleOCR-VL/`

---

## 4. 离线迁移

将整个模型目录打包拷贝到目标机：

```bash
# 源机器
tar -czf PaddleOCR-VL.tar.gz -C deploy/paddleocr-vl/models PaddleOCR-VL
scp PaddleOCR-VL.tar.gz user@offline-host:/path/to/gzj_search_demo/deploy/paddleocr-vl/models/

# 目标机器
cd /path/to/gzj_search_demo/deploy/paddleocr-vl/models
tar -xzf PaddleOCR-VL.tar.gz
bash ../../../scripts/verify_paddleocr_vl_model.sh ./PaddleOCR-VL
```

离线机无需访问 HuggingFace / ModelScope。

---

## 5. NVIDIA GPU 离线部署

### 5.1 配置

```bash
cp deploy/paddleocr-vl/.env.example deploy/paddleocr-vl/.env
# 编辑 .env：NVIDIA_DEVICE_IDS、显存参数等
```

关键项：

```env
VLLM_IMAGE=swr.cn-north-4.myhuaweicloud.com/ddn-k8s/docker.io/vllm/vllm-openai:v0.18.0
PADDLEOCR_VL_MODEL_HOST_DIR=./models/PaddleOCR-VL
NVIDIA_DEVICE_IDS=7
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
VLLM_GPU_MEMORY_UTILIZATION=0.30
```

### 5.2 启动

```bash
cd deploy/paddleocr-vl
docker compose up -d
curl -s http://127.0.0.1:8118/v1/models | python3 -m json.tool
```

### 5.3 离线原理

- `command` 使用**本地路径** `/models/PaddleOCR-VL`，不再写 `PaddlePaddle/PaddleOCR-VL` 远程 ID
- 宿主机目录只读挂载进容器
- `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` 禁止运行时拉取 Hub
- 不设置 `VLLM_USE_MODELSCOPE`

### 5.4 显存不足

在 `.env` 中调低：

```env
VLLM_GPU_MEMORY_UTILIZATION=0.25
VLLM_MAX_MODEL_LEN=4096
VLLM_MAX_NUM_BATCHED_TOKENS=2048
```

---

## 6. 华为昇腾 910B NPU 部署（vLLM-Ascend）

后期迁移到 910B 时，**模型目录不变**，仅更换 compose 与镜像。

### 6.1 准备

1. 910B 节点已安装 CANN 驱动、`/dev/davinci*` 设备
2. 准备适配现场 CANN 版本的 **vllm-ascend** 镜像（参考 [vLLM-Ascend PaddleOCR-VL](https://docs.vllm.ai/projects/ascend/en/latest/tutorials/models/PaddleOCR-VL.html)）
3. 将 `deploy/paddleocr-vl/models/PaddleOCR-VL` 拷贝到 NPU 节点

### 6.2 配置与启动

```bash
cp deploy/paddleocr-vl/.env.ascend.example deploy/paddleocr-vl/.env
# 编辑 VLLM_ASCEND_IMAGE、ASCEND_DEVICE_ID

cd deploy/paddleocr-vl
docker compose -f docker-compose.ascend.yml up -d
curl -s http://127.0.0.1:8118/v1/models
```

### 6.3 910B 参考启动命令（裸机）

```bash
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
MODEL_PATH=/path/to/PaddleOCR-VL

vllm serve ${MODEL_PATH} \
  --host 0.0.0.0 \
  --port 8118 \
  --trust-remote-code \
  --max-model-len 16384 \
  --max-num-batched-tokens 16384 \
  --no-enable-prefix-caching \
  --mm-processor-cache-gb 0 \
  --served-model-name PaddleOCR-VL-0.9B \
  --enforce-eager
```

### 6.4 NVIDIA → 910B 迁移清单

| 步骤 | 操作 |
|------|------|
| 1 | 打包 `models/PaddleOCR-VL` 到 NPU 机器 |
| 2 | 使用 `docker-compose.ascend.yml` 替换 `docker-compose.yml` |
| 3 | 检索服务 `.env` 中 `PADDLEOCR_VL_BASE_URL` 指向 NPU 节点 IP:8118 |
| 4 | `PADDLEOCR_VL_MODEL` 仍为 `PaddleOCR-VL-0.9B`（API 侧不变） |

---

## 7. 对接检索服务

`gzj_search_demo/.env`：

```env
PADDLEOCR_VL_BASE_URL=http://<OCR服务IP>:8118/v1
PADDLEOCR_VL_MODEL=PaddleOCR-VL-0.9B
```

---

## 8. 测试

```bash
# 模型完整性
bash scripts/verify_paddleocr_vl_model.sh

# vLLM 健康
python scripts/test_paddleocr_vl.py --health-only

# OCR + 检索
python scripts/test_paddleocr_vl.py --image formula.jpg --via-api http://127.0.0.1:8084 --search
```

---

## 9. 常见问题

| 现象 | 处理 |
|------|------|
| 启动仍访问 huggingface.co | 确认使用本地路径启动；`HF_HUB_OFFLINE=1`；模型目录已挂载 |
| `Free memory ... less than desired` | 降低 `VLLM_GPU_MEMORY_UTILIZATION` 或换空闲 GPU |
| 910B 设备不可见 | 检查 `ASCEND_DEVICE_ID`、`/dev/davinci*` 挂载与驱动 |
| API 404 | 使用 `/v1/chat/completions`，不是 `/chat/completions` |

---

## 10. 参考

- [vLLM PaddleOCR-VL Recipe (NVIDIA)](https://docs.vllm.ai/projects/recipes/en/latest/PaddlePaddle/PaddleOCR-VL.html)
- [vLLM-Ascend PaddleOCR-VL (910B)](https://docs.vllm.ai/projects/ascend/en/latest/tutorials/models/PaddleOCR-VL.html)
- [PaddleOCR-VL 官方文档](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/PaddleOCR-VL.html)
