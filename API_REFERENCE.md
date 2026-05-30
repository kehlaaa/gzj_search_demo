# API 接口文档（v2.1）

专利公式附图检索服务，默认端口 **8084**。  
交互式文档：`http://<host>:8084/docs`

---

## 变更摘要

| 版本 | 变更 |
|------|------|
| v2.1 | 相似度阈值统一为 **0.001**；`dedupe_by_pid=true` 时按申请号**合并多图**（`merged_images`），展示最高分附图 |
| v2.0 | 新增 OCR / 图检索接口；默认文本单路、无语义候选、无 rerank |

| 项 | 当前默认 |
|----|----------|
| 检索模式 | 文本单路 `only_text_search=true` |
| 语义候选 | 关闭 `enable_semantics_candidate=false` |
| Rerank | 关闭 `enable_rerank=false` |
| 申请号聚合 | 开启 `dedupe_by_pid=true`（合并同专利多图） |
| 推荐入口 | `POST /api/search/image` |

OCR 离线部署：[PADDLEOCR_VL_DEPLOY.md](PADDLEOCR_VL_DEPLOY.md)

---

## 接口列表

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | Demo 页面 |
| GET | `/api/images` | 按申请号查询附图列表 |
| POST | `/api/search` | 申请号 + 附图名检索（专利库模式） |
| GET | `/api/ocr/health` | PaddleOCR-VL 服务探活 |
| POST | `/api/ocr/latex` | 图像 Base64 → LaTeX |
| POST | `/api/search/latex` | LaTeX 文本单路检索 |
| POST | `/api/search/image` | 图像 → OCR → LaTeX 单路检索（**推荐**） |

---

## 通用说明

### 响应包装

成功：

```json
{ "success": true, "data": ... }
```

失败（HTTP 4xx/5xx）：

```json
{ "detail": "错误信息" }
```

### `top_k` 说明

- 类型：`int`，范围 **1–1000**，默认 **200**
- 含义：**最多返回** `top_k` 条结果，**不保证凑满**
- 实际条数受 Milvus 召回、相似度阈值、库内数据量等影响

### 相似度阈值

所有向量检索路径（专利库多路预检索、LaTeX 单路、RRF 前路内检索）统一使用 **COSINE 相似度阈值 0.001**。  
结果按相似度降序排列，低于阈值的尾部会被截断。

### `dedupe_by_pid`（按申请号聚合）

| 值 | 行为 |
|----|------|
| `true`（默认） | 每个申请号（`pid`）合并为 **1 条**结果；该专利下命中的**全部附图**写入 `merged_images`；顶层 `image_path` / `image_name` / `score` 为**最高分附图**（供列表展示） |
| `false` | 不做申请号级聚合，每条结果对应一张图（`(pid, image_name)` 唯一） |

### 检索结果字段（`SearchResultItem`）

| 字段 | 类型 | 说明 |
|------|------|------|
| `pid` | string | 申请号 |
| `app_number` | string | 同 `pid` |
| `pub_number` | string | 公开号 |
| `image_name` | string | 展示用附图名（最高分那张） |
| `image_path` | string | 展示用附图路径，如 `data_crop/{pid}/{name}.jpg` |
| `text` | string | 公式 LaTeX 文本 |
| `score` | float | COSINE 相似度（展示附图的分值） |
| `rrf_score` | float | 多路 RRF 融合分（仅多路 / rerank 路径可能有） |
| `image_count` | int | 该申请号下合并的附图数量（`dedupe_by_pid=true` 时 ≥1） |
| `merged_images` | array | 该申请号下全部命中附图，按 `score` 降序（`dedupe_by_pid=true` 时存在） |

`merged_images` 中每项结构与上表相同（通常不含嵌套 `merged_images`）。

### `mime_type`（图像 MIME 类型）

用于 `POST /api/ocr/latex`、`POST /api/search/image`。后端将 `image_base64` 与 `mime_type` 拼成 Data URL 发给 PaddleOCR-VL：

```text
data:{mime_type};base64,{image_base64}
```

| 项 | 说明 |
|----|------|
| 类型 | 字符串，**无白名单校验** |
| 默认值 | `image/jpeg` |
| 作用范围 | 仅影响 **OCR 识别**；向量检索使用 OCR 得到的 LaTeX，不直接解析图片格式 |

**`image_base64` 与 `mime_type` 的关系**

- 若 `image_base64` 带 `data:image/...;base64,` 前缀，服务会**去掉前缀**，以请求体中的 `mime_type` 为准
- `mime_type` 应与图片**真实编码格式一致**，否则可能导致 OCR 失败或识别变差

**推荐使用（项目内已测试 / 前端默认）**

| `mime_type` | 扩展名 | 说明 |
|-------------|--------|------|
| `image/jpeg` | `.jpg` / `.jpeg` | **默认**；专利附图、扫描件常用 |
| `image/png` | `.png` | 支持；适合带透明通道的公式图 |
| `image/webp` | `.webp` | 支持 |

**其他类型**

可传 `image/gif`、`image/bmp`、`image/tiff` 等任意 `image/*`，接口不会拒绝，但是否能被 PaddleOCR-VL 正确解码取决于 vLLM 多模态能力，**未在项目内专门验证**。

**调用示例**

```json
{
  "image_base64": "/9j/4AAQSkZJRg...",
  "mime_type": "image/jpeg"
}
```

```json
{
  "image_base64": "data:image/png;base64,iVBORw0KGgo...",
  "mime_type": "image/png"
}
```

---

## GET /api/images

按申请号查询该专利下所有附图。

**Query**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `app_number` | string | 是 | 申请号；以 `CN` 开头会自动去掉前缀 |

**响应示例**

```json
{
  "success": true,
  "data": [
    {
      "app_number": "202211314313.5",
      "image_name": "BDA0000000000000001",
      "image_path": "data_crop/202211314313.5/BDA0000000000000001.jpg"
    }
  ]
}
```

---

## GET /api/ocr/health

探测 PaddleOCR-VL（vLLM）推理服务是否可达。

**响应示例**

```json
{
  "success": true,
  "data": {
    "ok": true,
    "models_url": "http://127.0.0.1:8118/v1/models"
  }
}
```

---

## POST /api/ocr/latex

图像 Base64 → PaddleOCR-VL → LaTeX 公式文本。

**请求体**

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `image_base64` | string | 必填 | 纯 Base64 或 `data:image/jpeg;base64,...` |
| `mime_type` | string | `image/jpeg` | 图像 MIME，见上文 [`mime_type`](#mime_type图像-mime-类型) |

**响应示例**

```json
{
  "success": true,
  "data": { "latex": "E=mc^2" }
}
```

---

## POST /api/search/image（推荐）

上传图像 → OCR 识别 LaTeX → 文本向量单路 Milvus 检索。

**请求体**

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `image_base64` | string | 必填 | 图像 Base64 |
| `mime_type` | string | `image/jpeg` | 图像 MIME，见 [`mime_type`](#mime_type图像-mime-类型) |
| `top_k` | int | 200 | 最多返回条数 |
| `dedupe_by_pid` | bool | true | 按申请号聚合多图 |
| `enable_semantics_candidate` | bool | false | 外部语义候选过滤 |
| `enable_rerank` | bool | false | rerank 精排 |
| `semantics_pid` | string | null | 开启语义候选时的参考申请号 |

**响应示例**

```json
{
  "success": true,
  "data": {
    "latex": "\\\\frac{a}{b}",
    "results": [
      {
        "pid": "202211314313.5",
        "app_number": "202211314313.5",
        "pub_number": "CN000000000A",
        "image_name": "BDA0000000000000001",
        "image_path": "data_crop/202211314313.5/BDA0000000000000001.jpg",
        "text": "\\\\frac{a}{b}",
        "score": 0.9521,
        "image_count": 3,
        "merged_images": [
          {
            "pid": "202211314313.5",
            "image_name": "BDA0000000000000001",
            "image_path": "data_crop/202211314313.5/BDA0000000000000001.jpg",
            "score": 0.9521,
            "text": "..."
          },
          {
            "pid": "202211314313.5",
            "image_name": "BDA0000000000000002",
            "image_path": "data_crop/202211314313.5/BDA0000000000000002.jpg",
            "score": 0.9012,
            "text": "..."
          }
        ]
      }
    ]
  }
}
```

---

## POST /api/search/latex

已有 LaTeX 文本 → 嵌入向量 → 文本 collection 单路检索。

**请求体**

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `latex` | string | 必填 | LaTeX 公式 |
| `top_k` | int | 200 | 最多返回条数 |
| `dedupe_by_pid` | bool | true | 按申请号聚合多图 |
| `enable_semantics_candidate` | bool | false | 语义候选 |
| `enable_rerank` | bool | false | rerank |
| `semantics_pid` | string | null | 语义候选申请号 |

**响应**：`data` 为 `SearchResultItem[]`（结构同上）。

---

## POST /api/search

专利库模式：已知申请号 + 附图名，从 Milvus 取向量并检索相似公式图。

**请求体**

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `pid` | string | 必填 | 查询图所属申请号 |
| `image_name` | string | 必填 | 查询附图名 |
| `top_k` | int | 200 | 最多返回条数 |
| `dedupe_by_pid` | bool | true | 按申请号聚合多图 |
| `only_text_search` | bool | true | `true` 仅文本向量路；`false` 文本+图片+图文三路 |
| `enable_semantics_candidate` | bool | false | 语义候选过滤 |
| `enable_rerank` | bool | false | 对 Top200 做 rerank 后再 RRF |

**默认请求示例**

```json
{
  "pid": "202211314313.5",
  "image_name": "BDA0000000000000001",
  "top_k": 200,
  "dedupe_by_pid": true,
  "only_text_search": true,
  "enable_semantics_candidate": false,
  "enable_rerank": false
}
```

**多路 + 语义 + rerank 示例**

```json
{
  "pid": "202211314313.5",
  "image_name": "BDA0000000000000001",
  "only_text_search": false,
  "enable_semantics_candidate": true,
  "enable_rerank": true
}
```

**响应示例**

```json
{
  "success": true,
  "data": [
    {
      "pid": "202211314313.5",
      "image_name": "BDA0000000000000002",
      "image_path": "data_crop/202211314313.5/BDA0000000000000002.jpg",
      "pub_number": "CN000000000A",
      "text": "LaTeX...",
      "score": 0.98,
      "rrf_score": 0.9231,
      "image_count": 2,
      "merged_images": [ "..."]
    }
  ]
}
```

### 检索流程简述

**`only_text_search=true`**

1. 按 `pid + image_name` 取文本向量  
2. Milvus 文本路 ANN（阈值 0.001）  
3. 按 `dedupe_by_pid` 聚合 → 返回 Top-K 申请号

**`only_text_search=false`**

1. 可选：语义候选收窄 `app_number` 范围  
2. 取文本 / 图片 / 图文三路向量并并发 ANN（阈值均为 **0.001**）  
3. RRF 融合；可选 rerank 后再 RRF  
4. 按 `dedupe_by_pid` 合并同专利多图 → 返回 Top-K

---

## 错误码

| HTTP | 说明 |
|------|------|
| 400 | 参数非法（空 base64、空 latex、格式错误等） |
| 500 | Milvus / OCR / Embedding / 外部服务异常 |

---

## 环境变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `MILVUS_HOST` | `192.168.31.7` | Milvus 地址 |
| `MILVUS_PORT` | `19530` | Milvus 端口 |
| `MILVUS_COLLECTION_NAME_TEXT` | `formula_text_4b_crop` | 文本向量库 |
| `PADDLEOCR_VL_BASE_URL` | `http://127.0.0.1:8118/v1` | OCR vLLM 服务 |
| `PADDLEOCR_VL_MODEL` | `PaddleOCR-VL-0.9B` | API 模型名 |
| `TEXT_EMBED_URL` | `http://192.168.31.7:8070/v1/embeddings` | LaTeX 嵌入服务 |
| `TEXT_EMBED_MODEL` | `merged_qwen3_embedding` | 嵌入模型名 |
| `SEMENTICS_CANDIDATE_ENABLE` | `false` | 全局默认（可被请求覆盖） |
| `ONLY_TEXT_SEARCH` | `true` | 全局默认 |
| `RERANK_ENABLE` | `false` | 全局默认 |

本地 OCR 模型目录：`deploy/paddleocr-vl/models/PaddleOCR-VL`，详见 [PADDLEOCR_VL_DEPLOY.md](PADDLEOCR_VL_DEPLOY.md)。  
完整示例见 `.env.example`。

---

## curl 示例

```bash
# 健康检查
curl -s http://127.0.0.1:8084/api/ocr/health

# 按申请号列图
curl -s "http://127.0.0.1:8084/api/images?app_number=202211314313.5"

# 上传图检索（推荐）
curl -s -X POST http://127.0.0.1:8084/api/search/image \
  -H "Content-Type: application/json" \
  -d '{
    "image_base64": "'$(base64 -w0 formula.jpg)'",
    "top_k": 50,
    "dedupe_by_pid": true
  }'

# 专利库检索
curl -s -X POST http://127.0.0.1:8084/api/search \
  -H "Content-Type: application/json" \
  -d '{
    "pid": "202211314313.5",
    "image_name": "BDA0000000000000001",
    "top_k": 100,
    "dedupe_by_pid": true,
    "only_text_search": true
  }'

# 展开同专利全部附图（不做申请号聚合）
curl -s -X POST http://127.0.0.1:8084/api/search/image \
  -H "Content-Type: application/json" \
  -d '{
    "image_base64": "'$(base64 -w0 formula.jpg)'",
    "top_k": 200,
    "dedupe_by_pid": false
  }'
```
