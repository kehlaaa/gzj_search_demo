# 后端开发文档

## 1. 项目定位

本项目后端是一个公式图向量检索服务，基于 FastAPI 对外提供图片列表查询和相似公式图检索 API。核心检索依赖 Milvus 中的文本向量、图片向量和图文多模态向量，并通过 RRF 融合多路结果。

后端主要用于 Demo 和召回评测，目前强依赖内网或外部服务，包括 Milvus、语义候选接口和 rerank 服务。

## 2. 文件结构

```text
.
├── main.py                    # FastAPI 应用入口和 API 路由
├── config.py                  # 配置读取和默认参数
├── requirements.txt           # Python 依赖
├── services/
│   └── search_service.py      # Milvus 查询、向量检索、RRF、rerank
├── static/                    # 前端静态资源
├── data_crop/                 # 本地公式数据目录，代码按图片路径挂载
└── tests/
    ├── exam_answer.txt        # 召回评测答案集
    ├── test_recall.py         # 单配置召回测试
    └── test_recall_4combos.py # 四种开关组合召回测试
```

## 3. 环境与依赖

安装依赖：

```bash
pip install -r requirements.txt
```

当前 `requirements.txt` 包含：

```text
fastapi
uvicorn
pymilvus
python-dotenv
```

代码中还使用了 `requests`，但当前没有写入 `requirements.txt`。新环境部署时需要额外安装：

```bash
pip install requests
```

## 4. 配置说明

配置入口是 `config.py`，会读取 `.env`：

```python
load_dotenv()
```

主要配置项：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `MILVUS_HOST` | `192.168.31.7` | Milvus 主机 |
| `MILVUS_PORT` | `19530` | Milvus 端口 |
| `MILVUS_COLLECTION_NAME_IMAGE` | `formula_imgs_crop` | 图片向量 collection |
| `MILVUS_COLLECTION_NAME_IMAGE_TEXT` | `formula_imgs_multimodal_crop` | 图文向量 collection |
| `MILVUS_COLLECTION_NAME_TEXT` | `formula_text_4b_crop` | 文本向量 collection |
| `DEFAULT_TOP_K` | `200` | 默认返回数量 |
| `RRF_K` | `60` | RRF 融合常数 |
| `SEMENTICS_CANDICATE_ENABLE` | `True` | 是否启用语义候选过滤 |
| `ONLY_TEXT_SEARCH` | `False` | 是否默认仅文本检索 |
| `RERANK_ENABLE` | `True` | 是否启用 rerank |

注意：当前 `.env.example` 仍使用旧的 `MILVUS_COLLECTION_NAME` 单 collection 配置，和实际代码不完全匹配。新环境建议补齐三个 collection 配置。

示例：

```env
MILVUS_HOST=127.0.0.1
MILVUS_PORT=19530
MILVUS_COLLECTION_NAME_IMAGE=formula_imgs_crop
MILVUS_COLLECTION_NAME_IMAGE_TEXT=formula_imgs_multimodal_crop
MILVUS_COLLECTION_NAME_TEXT=formula_text_4b_crop
DEFAULT_TOP_K=200
```

## 5. 启动服务

开发启动：

```bash
python main.py
```

等价 uvicorn 命令：

```bash
uvicorn main:app --host 0.0.0.0 --port 8084
```

服务启动后：

- 页面入口：`GET /`
- 静态资源：`/static/*`
- 数据目录：`/data_crop/*`
- API 文档：`/docs`

当前 `services.search_service` 在模块导入时会实例化 `milvus_service = MilvusService()`，因此启动阶段就会连接 Milvus。Milvus 不可达时，应用可能直接启动失败。

## 6. API 说明

### 6.1 `GET /api/images`

根据申请号查询图片列表。

请求参数：

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `app_number` | string | 是 | 申请号，最大长度 64 |

处理逻辑：

1. 如果申请号以 `CN` 开头，会去掉前缀。
2. 调用 `milvus_service.get_images_by_app_number(app_number)`。
3. 在图片向量 collection 中按 `app_number` 查询。
4. 返回 `image_name` 和拼接出的 `data_crop/{app_number}/{image_name}.jpg`。

返回示例：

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

### 6.2 `POST /api/search`

执行相似公式图检索。

请求体：

| 字段 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `pid` | string | 必填 | 查询图片所属申请号 |
| `image_name` | string | 必填 | 查询图片名称 |
| `top_k` | int | `200` | 返回数量，范围 1-1000 |
| `dedupe_by_pid` | bool | `true` | 是否每个申请号只保留最高分结果 |
| `only_text_search` | bool | `false` | 是否仅使用文本向量检索 |

请求示例：

```json
{
  "pid": "202211314313.5",
  "image_name": "BDA0000000000000001",
  "top_k": 200,
  "dedupe_by_pid": true,
  "only_text_search": false
}
```

返回示例：

```json
{
  "success": true,
  "data": [
    {
      "image_path": "data_crop/202211314313.5/BDA0000000000000002.jpg",
      "pid": "202211314313.5",
      "image_name": "BDA0000000000000002",
      "app_number": "202211314313.5",
      "pub_number": "CN000000000A",
      "text": "LaTeX formula text",
      "score": 0.98,
      "rrf_score": 0.9231
    }
  ]
}
```

## 7. 检索流程

核心逻辑在 `MilvusService.search_similar_images()`。

整体流程：

1. 校验并规范化 `pid`、`image_name`。
2. 如果启用语义候选，调用 `_search_sementics_candidate()` 获取候选申请号。
3. 从文本 collection 查询当前公式的文本向量。
4. 如果不是仅文本检索，再从图片 collection 和图文 collection 查询当前公式向量。
5. 基于候选申请号构造 Milvus filter。
6. 并发执行多路向量检索。
7. 使用 `_rrf_fusion()` 融合多路结果。
8. 如果启用 rerank，对前 200 条结果调用 `_rerank2()`，再与原融合结果做二次 RRF。
9. 返回 Top-K。

### 7.1 输入校验

`sanitize_input()` 使用白名单正则：

```text
^[a-zA-Z0-9_\-\.]+$
```

当前允许字母、数字、下划线、连字符和点号。申请号、图片名不满足时会抛出 `ValueError` 或返回空列表。

### 7.2 语义候选

`_search_sementics_candidate()` 会调用外部接口：

```text
http://39.107.104.74:9081/retrievalRemake
```

它根据申请号召回语义相关专利，并取其中的 `applyId` 作为 Milvus 过滤候选。部分记录如果只有 `publicId`，代码会再通过文本 collection 查询对应申请号。

注意：该接口地址和请求头中的 key 当前硬编码在源码中，生产环境应迁移到环境变量或密钥管理。

### 7.3 多路向量检索

当前使用三路 collection：

- 文本路：`MILVUS_COLLECTION_NAME_TEXT`
- 图片路：`MILVUS_COLLECTION_NAME_IMAGE`
- 图文路：`MILVUS_COLLECTION_NAME_IMAGE_TEXT`

`only_text_search=True` 时，只使用文本路。

每路检索调用 `_search_single_collection()`，使用 Milvus COSINE 搜索：

```python
search_params={"metric_type": "COSINE", "params": {}}
```

输出字段包括：

- `app_number`
- `pub_number`
- `image_name`
- `text`

结果会被转换为前端可直接展示的结构，并拼接 `image_path`。

### 7.4 RRF 融合

`_rrf_fusion()` 使用 Reciprocal Rank Fusion：

```text
score = 1 / (RRF_K + rank)
```

`dedupe_by_pid=True` 时，以 `pid` 为聚合 key，同一申请号只保留原始分数最高的一条图片。

`dedupe_by_pid=False` 时，以 `(pid, image_name)` 为聚合 key，同一申请号下的不同图片会被保留。

### 7.5 Rerank

`_rerank2()` 会调用外部 rerank 服务：

```text
http://192.168.31.4:8096/rerank
```

请求中包含：

- `queries`：当前公式文本。
- `documents`：候选结果的公式文本列表。
- `system_instruction`：公式等价判断说明。

当前 rerank 只处理 RRF 后的前 200 条，然后和原始 RRF 前 200 条再做一次 RRF 融合。

## 8. 数据目录

`main.py` 会将 `data_crop` 挂载为静态目录：

```text
/data_crop
```

代码中拼接图片路径的约定是：

```text
data_crop/{app_number}/{image_name}.jpg
```

需要注意：当前本地 `data_crop` 中主要是 `.TEX` 文件，如果没有对应 `.jpg` 图片，前端会显示 `No Image` 占位图。若要完整展示图片，需要补齐图片文件或修改前端展示逻辑，让它支持 LaTeX 文本兜底。

## 9. 评测脚本

评测数据：

```text
tests/exam_answer.txt
```

每行格式：

```text
序号 query_pid query_img answer_pid answer_img
```

### 9.1 单配置评测

```bash
python tests/test_recall.py
```

该脚本统计 Top-10/20/50/100/200 的两类召回：

- PID 命中：结果中存在答案申请号。
- PID+图片名命中：结果中申请号和图片名都匹配。

注意：该脚本当前服务地址和路径仍指向旧环境，需要运行前手动调整。

### 9.2 四组合评测

```bash
python tests/test_recall_4combos.py
```

该脚本自动对比四种组合：

- `only_text_search=False`, `dedupe_by_pid=False`
- `only_text_search=False`, `dedupe_by_pid=True`
- `only_text_search=True`, `dedupe_by_pid=False`
- `only_text_search=True`, `dedupe_by_pid=True`

输出目录默认为：

```text
tests/res/
```

## 10. 日志

`POST /api/search` 会向当前工作目录的 `search.log` 追加请求记录：

```text
[2026-05-25 23:00:00], search: {...}
```

该日志主要用于排查检索请求参数。生产环境建议接入标准日志收集，并避免记录敏感字段。

## 11. 常见开发问题

### 11.1 服务启动失败

可能原因：

- Milvus 地址或端口不可达。
- `.env` 配置错误。
- 缺少 `requests` 依赖。
- Milvus collection 不存在或 schema 不匹配。

### 11.2 `/api/images` 返回空

可能原因：

- 申请号实际存储时不带 `CN` 前缀。
- 图片 collection 中没有该 `app_number`。
- 字段名和 `config.py` 中配置不一致。
- 输入不符合 `sanitize_input()` 白名单。

### 11.3 `/api/search` 返回空

可能原因：

- 当前 `pid + image_name` 在某一路 collection 中查不到向量。
- 语义候选接口返回为空或异常。
- Milvus filter 过窄。
- 相似度阈值过滤掉了候选。
- rerank 服务异常导致后续流程失败。

### 11.4 前端图片不显示

后端返回的图片路径按 `.jpg` 拼接，如果 `data_crop` 下只有 `.TEX` 文件或静态目录没有对应图片，前端会显示占位图。

## 12. 风险与改进建议

- 将语义候选 URL、rerank URL、API key、前端服务地址迁移到环境变量。
- 补齐 `requests` 到 `requirements.txt`。
- 更新 `.env.example`，使其与 `config.py` 保持一致。
- 避免模块导入时立即连接 Milvus，可改为应用启动事件或懒连接。
- 收紧 CORS 配置，避免 `allow_origins=["*"]` 用于生产环境。
- 为 `_search_single_collection()`、`_rrf_fusion()`、输入校验和 API 层增加单元测试。
- 如果本地数据只有 LaTeX，应增加公式文本展示或图片生成流程。
