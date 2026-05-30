# 前端开发文档

## 1. 项目定位

本项目前端是一个纯静态页面，用于演示公式图向量检索流程。用户输入申请号，加载该申请号下的公式图片，选择一张参考图后发起向量检索，并在页面中展示 Top-K 相似结果。

前端没有使用 React、Vue、构建工具或包管理器，所有页面、样式和交互逻辑都在 `static/` 目录中。

## 2. 文件结构

```text
static/
├── index.html   # 页面结构、内联样式、弹窗和控件
└── app.js       # 前端状态、接口请求、结果渲染、弹窗逻辑
```

主要职责：

- `index.html`：定义搜索配置面板、结果区、图片预览弹窗、Toast 容器和全量 CSS。
- `app.js`：维护当前申请号、选中图片、开关状态，调用后端 API 并渲染图片列表和检索结果。

## 3. 页面功能

页面标题为“公式图检索 Demo”，核心区域分为左右两栏。

左侧是搜索配置：

- 申请号输入框：`#pidInput`
- 加载图片列表按钮：`#loadBtn`
- 当前参考图预览：`#referencePreview` / `#refImg`
- 仅文本检索开关：`#onlyTextToggle`
- 按申请号去重开关：`#dedupeToggle`
- Top-K 控制：`#topkSlider` / `#topkInput`
- 开始检索按钮：`#searchBtn`

右侧是结果区：

- 初始状态提示：`#stateBox`
- 结果标题和数量：`#resultsTitle` / `#resultsMeta`
- 图片卡片网格：`#resultsGrid`
- 图片放大弹窗：`#imageModal`

## 4. 前端状态

`app.js` 中维护三个主要状态：

```javascript
let currentPid = '';
let selectedImageName = '';
let imageList = [];
```

- `currentPid`：当前输入并加载的申请号。
- `selectedImageName`：当前选中的参考图名称。
- `imageList`：`/api/images` 返回的图片列表。

页面初始状态下，检索按钮和两个检索开关都是不可用状态。只有成功加载图片并选择参考图后，才会启用检索按钮和开关。

## 5. 后端接口

前端通过 `SERVER_URL` 访问后端：

```javascript
const SERVER_URL = 'http://117.128.41.80:8084';
```

本地开发时通常需要把它改成当前服务地址，例如：

```javascript
const SERVER_URL = 'http://127.0.0.1:8084';
```

### 5.1 加载图片列表

请求：

```http
GET /api/images?app_number={申请号}
```

触发函数：

```javascript
loadImages()
```

返回数据格式：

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

前端会将相对图片路径拼接为完整 URL：

```javascript
SERVER_URL + '/' + image_path
```

如果图片加载失败，会显示内置的 `No Image` 占位 SVG。

### 5.2 发起向量检索

请求：

```http
POST /api/search
Content-Type: application/json
```

请求体：

```json
{
  "pid": "202211314313.5",
  "image_name": "BDA0000000000000001",
  "top_k": 200,
  "dedupe_by_pid": true,
  "only_text_search": false
}
```

触发函数：

```javascript
doSearch()
```

返回数据格式：

```json
{
  "success": true,
  "data": [
    {
      "image_path": "data_crop/202211314313.5/BDA0000000000000002.jpg",
      "pid": "202211314313.5",
      "app_number": "202211314313.5",
      "pub_number": "CN000000000A",
      "image_name": "BDA0000000000000002",
      "text": "LaTeX formula text",
      "score": 0.98,
      "rrf_score": 0.9231
    }
  ]
}
```

前端展示字段：

- `image_path`：结果图片。
- `image_name`：图片名称。
- `pid` / `app_number` / `PID`：申请号，按优先级兜底显示。
- `pub_number` / `pubNumber` / `publication_number`：公开号，按优先级兜底显示。
- `rrf_score`：融合分数，保留 4 位小数。

## 6. 交互流程

1. 用户输入申请号。
2. 点击“加载图片列表”。
3. 前端调用 `/api/images`。
4. 成功后渲染候选图片卡片。
5. 用户点击某张图片。
6. 前端记录 `selectedImageName`，启用检索按钮和开关。
7. 用户设置 Top-K、是否仅文本检索、是否按申请号去重。
8. 点击“开始向量检索”。
9. 前端调用 `/api/search`。
10. 成功后渲染检索结果卡片，并保留参考图预览。

## 7. 错误与加载状态

加载和检索时统一通过 `setLoading(on, type)` 控制：

- `type === 'loading'`：加载图片列表。
- `type === 'searching'`：执行向量检索。

错误统一通过 `showError(msg)` 显示在结果区，并通过 `showToast(msg, 'error')` 弹出提示。

常见错误：

- 后端服务不可访问。
- `SERVER_URL` 与实际服务地址不一致。
- 申请号不存在或 Milvus 查不到图片。
- 图片文件不存在，导致卡片显示 `No Image`。
- 检索接口超时或后端依赖服务异常。

## 8. 安全与兼容性

前端在渲染动态内容时使用 `escapeHtml()` 处理文本，降低 XSS 风险。后端返回字段如果为空，会使用兜底值显示，避免页面渲染中断。

需要注意：

- `openImageViewer()` 当前通过内联 `onclick` 拼接图片 URL。如果图片 URL 中出现特殊字符，需要额外关注转义问题。
- `SERVER_URL` 是硬编码，不适合多环境部署。建议后续改为相对路径或通过配置注入。
- 页面引用了 `fonts.loli.net` 字体资源，离线环境或受限网络下字体可能加载失败，但不会影响核心功能。

## 9. 本地开发建议

启动后端：

```bash
python main.py
```

访问页面：

```text
http://127.0.0.1:8084/
```

本地开发时建议：

- 将 `static/app.js` 中的 `SERVER_URL` 改为本地地址。
- 确认 `data_crop/{pid}/{image_name}.jpg` 是否真实存在。
- 确认 Milvus、语义检索服务、rerank 服务可访问。
- 修改 DOM 结构时同步检查 `app.js` 顶部 `checkDom()` 依赖的元素 ID。

## 10. 后续优化方向

- 使用相对 API 路径，避免前端硬编码后端地址。
- 拆分 `index.html` 中的大段内联 CSS。
- 将接口地址、Top-K 上限等配置独立为运行时配置。
- 增加空状态、超时状态和部分失败状态的更细提示。
- 图片展示增加 LaTeX 文本兜底，避免本地缺少 JPG 时完全无法判断内容。
