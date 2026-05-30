# 多模态融合检索分数优化方案

## 一、问题诊断

### 1.1 现象

用户反馈：RRF 融合后的排名可以接受，但展示分数存在问题——不太相似的结果分数也偏高，分数区分度不足。

### 1.2 根因分析

当前 `_rrf_fusion` 的归一化逻辑（search_service.py 第 672–676 行）：

```python
scale_factor = math.ceil(1.0 / (settings.RRF_K + 1) * routes_num * 10000 + 1e-6) / 10000
res['rrf_score'] = info['rrf_score'] / scale_factor
```

`scale_factor` 是 RRF 的**理论最大值**：一个结果在所有路中都排名第 1 时的分数。问题出在三个层面：

**层面一：理论最大值几乎不可达。** 三路检索使用不同编码模型、不同向量空间，同一个结果在三路中同时排名第 1 的概率极低。实际最高分通常只有理论最大值的 40%~70%，导致所有结果被压缩到 0.3~0.7 区间。

**层面二：RRF 分数天然长尾。** `1/(k+rank)` 在 k=60 时，排名 1 的分数是 `1/61=0.0164`，排名 100 的分数是 `1/161=0.0062`，两者只差 2.6 倍。排名 1 和排名 500 的差距也只有 5.6 倍。这意味着大量结果的分数集中在一个很窄的区间内，区分度极低。

**层面三：RRF 只看排名，不看实际相似度。** 一个结果即使 cosine 相似度只有 0.5（不太相似），只要它在某一路中排名靠前（比如该路候选本身质量不高），RRF 也会给它不低的分数。RRF 设计目标是融合排序，不是衡量绝对相似度。

### 1.3 问题本质

**排序和展示分数是两个不同的任务。** RRF 擅长前者，不擅长后者。优化方向是：保留 RRF 排序能力，另建一套展示分数体系。

---

## 二、优化方案总览

方案分为四个层次，可以独立实施也可以组合实施，按改动量和效果递进：

| 层次 | 名称 | 改动量 | 效果 | 是否需要标注数据 |
|------|------|--------|------|------------------|
| L1 | 动态归一化 | ~5 行 | 单次查询内分数区分度显著提升 | 否 |
| L2 | 分路归一化 + 加权 RRF | ~40 行 | 低相似度结果不再虚高 | 否 |
| L3 | 多维度展示分数 | ~60 行 | 展示分数符合用户直觉 | 否 |
| L4 | 校准模型 | ~100 行 + 数据 | 跨 query 可比的相关概率 | 是 |

**推荐组合**：L1 + L2 + L3 联合实施，覆盖绝大多数场景。

---

## 三、L1：动态归一化（立竿见影）

### 3.1 思路

将归一化基准从"理论最大值"改为"当前查询的实际最大 RRF 分数"。第一名永远是 1.0，后续结果按比例衰减。

### 3.2 代码改动

修改 `_rrf_fusion` 方法，替换第 671–677 行：

```python
# ---- 改动前 ----
final_results = []
routes_num = len(routes)
scale_factor = math.ceil(1.0 / (settings.RRF_K + 1) * routes_num * 10000 + 1e-6) / 10000
for _key, info in sorted_items[:top_k]:
    res = info['best_image_info'].copy()
    res['rrf_score'] = info['rrf_score'] / scale_factor
    final_results.append(res)

# ---- 改动后 ----
final_results = []
# 用当前查询的实际最大 RRF 分数做归一化基准
actual_max = sorted_items[0][1]['rrf_score'] if sorted_items else 1.0
for _key, info in sorted_items[:top_k]:
    res = info['best_image_info'].copy()
    res['rrf_score'] = info['rrf_score'] / actual_max
    final_results.append(res)
```

### 3.3 效果

- 第 1 名分数 = 1.0，用户直觉上"最相似"。
- 排名 50 的分数可能只有 0.4~0.5，区分度明显提升。
- 不相似结果（排名靠后）分数自然拉低。

### 3.4 局限

- 跨 query 之间分数不可比（query A 的 0.6 和 query B 的 0.6 含义不同）。
- 如果只有一路命中，第 1 名还是 1.0，但可能实际 cosine 并不高。

---

## 四、L2：分路归一化 + 加权 RRF（解决跨模型不可比问题）

### 4.1 思路

当前 RRF 完全忽略原始 cosine 分数，只用排名。改进方式是：让每一路的 cosine 分数先在路内做动态归一化（解决跨模型不可比），然后作为加权因子参与 RRF 计算。

### 4.2 为什么分路动态归一化比固定阈值好

固定阈值方案（如 `text_min=0.75, text_good=0.92`）有两个问题：不同 query 的分布差异大，固定值不稳定；需要人工调参维护。

分路动态归一化在每次查询时，用该路实际返回结果的 min/max 做归一化，自适应不同 query 和不同模型的分布差异。

### 4.3 代码改动

在 `_rrf_fusion` 方法中，去重后、计算 RRF 分数前，增加分路归一化步骤：

```python
def _rrf_fusion(self, routes: List[List[Dict]], top_k: int,
                dedupe_by_pid: bool = True) -> List[Dict]:
    k_const = settings.RRF_K

    def make_key(item):
        if dedupe_by_pid:
            return item.get('pid', '')
        return (item.get('pid', ''), item.get('image_name', ''))

    def deduplicate_route(results):
        seen = {}
        for item in results:
            key = make_key(item)
            if key not in seen or item['score'] > seen[key]['score']:
                seen[key] = item
        return list(seen.values())

    # 1. 路内去重
    routes_deduped = [deduplicate_route(route) for route in routes]

    # 2. ★ 新增：分路动态归一化
    #    每一路内部，将 cosine score 映射到 [0, 1]
    #    解决不同编码模型分数量纲不可比的问题
    for route in routes_deduped:
        if not route:
            continue
        scores = [item['score'] for item in route]
        s_min = min(scores)
        s_max = max(scores)
        s_range = s_max - s_min
        for item in route:
            if s_range > 1e-8:
                item['norm_score'] = (item['score'] - s_min) / s_range
            else:
                # 所有分数相同时，统一归一化为 1.0
                item['norm_score'] = 1.0

    # 3. 计算加权 RRF 分数
    fusion_map = {}
    for route_idx, route_results in enumerate(routes_deduped):
        for rank, item in enumerate(route_results):
            key = make_key(item)
            rrf_component = 1.0 / (k_const + rank + 1)

            # ★ 加权 RRF：用归一化后的 cosine 分数作为权重
            #   原始 RRF 只看排名，加权后排名靠前但 cosine 低的结果会被抑制
            weighted_rrf = rrf_component * (0.5 + 0.5 * item['norm_score'])

            if key not in fusion_map:
                fusion_map[key] = {
                    'rrf_score': 0.0,
                    'hit_routes': 0,          # ★ 新增：命中路数
                    'norm_scores': [],         # ★ 新增：各路归一化分数
                    'best_route_score': -1.0,
                    'best_image_info': {}
                }

            fusion_map[key]['rrf_score'] += weighted_rrf
            fusion_map[key]['hit_routes'] += 1
            fusion_map[key]['norm_scores'].append(item['norm_score'])

            if item['score'] > fusion_map[key]['best_route_score']:
                fusion_map[key]['best_route_score'] = item['score']
                fusion_map[key]['best_image_info'] = item

    # 4. 排序
    sorted_items = sorted(
        fusion_map.items(),
        key=lambda x: x[1]['rrf_score'],
        reverse=True
    )

    # 5. 动态归一化输出
    actual_max = sorted_items[0][1]['rrf_score'] if sorted_items else 1.0
    total_routes = len(routes_deduped)

    final_results = []
    for _key, info in sorted_items[:top_k]:
        res = info['best_image_info'].copy()
        res['rrf_score'] = info['rrf_score'] / actual_max
        # ★ 新增：供 L3 使用的中间数据
        res['_hit_routes'] = info['hit_routes']
        res['_total_routes'] = total_routes
        res['_avg_norm_score'] = (
            sum(info['norm_scores']) / len(info['norm_scores'])
            if info['norm_scores'] else 0.0
        )
        final_results.append(res)

    return final_results
```

### 4.4 加权系数说明

`weighted_rrf = rrf_component * (0.5 + 0.5 * norm_score)`

这个公式的含义是：

- 当 `norm_score = 1.0`（路内最高分）时，权重 = 1.0，等价于原始 RRF。
- 当 `norm_score = 0.0`（路内最低分）时，权重 = 0.5，RRF 贡献减半。
- 0.5 的下限保证即使 cosine 最低的结果也不会完全丢失排名贡献。

如果希望惩罚力度更强，可以调整为 `(0.3 + 0.7 * norm_score)`。

### 4.5 效果

- 排名靠前但 cosine 实际很低的"搭便车"结果，分数会被明显抑制。
- 不同编码模型的分数先在路内对齐，再参与融合，解决跨模型不可比问题。
- 排序仍以 RRF 逻辑为主，不会大幅破坏已有排名效果。

---

## 五、L3：多维度展示分数（最终展示层）

### 5.1 思路

`rrf_score` 仍然用于排序，但前端展示给用户的分数由三个维度合成，更贴近"相似度"的直觉：

1. **排名衰减**：让前几名分数明显高，后面快速拉开差距。
2. **多路一致性**：三路都命中的结果比只有一路命中的更可信。
3. **平均归一化相似度**：反映实际向量空间中的相似程度。

### 5.2 代码改动

在 `search_similar_images` 返回结果前，增加展示分数计算：

```python
def _compute_display_scores(self, results: List[Dict]) -> List[Dict]:
    """
    基于 RRF 排名、多路一致性和归一化 cosine 分数，
    计算面向用户展示的相似度分数。

    排序不变，只新增 display_score 字段。
    """
    if not results:
        return results

    # 三个维度的权重，可在 config.py 中配置
    W_RANK = 0.50      # 排名衰减权重
    W_AGREEMENT = 0.30  # 多路一致性权重
    W_COSINE = 0.20     # 归一化 cosine 权重
    DECAY_RATE = 0.03   # 排名衰减速率

    for rank_idx, item in enumerate(results):
        # 维度一：排名衰减
        #   第 1 名 = 1.0，第 10 名 ≈ 0.77，第 50 名 ≈ 0.40，第 200 名 ≈ 0.14
        rank_component = 1.0 / (1.0 + rank_idx * DECAY_RATE)

        # 维度二：多路一致性
        #   命中 3/3 路 = 1.0，命中 2/3 路 ≈ 0.67，命中 1/3 路 ≈ 0.33
        total_routes = item.get('_total_routes', 3)
        hit_routes = item.get('_hit_routes', 1)
        agreement_component = hit_routes / total_routes if total_routes > 0 else 0.0

        # 维度三：平均归一化 cosine
        cosine_component = item.get('_avg_norm_score', 0.0)

        # 加权合成
        raw_display = (
            W_RANK * rank_component +
            W_AGREEMENT * agreement_component +
            W_COSINE * cosine_component
        )

        # 清理中间字段，不暴露给前端
        item.pop('_hit_routes', None)
        item.pop('_total_routes', None)
        item.pop('_avg_norm_score', None)
        item.pop('norm_score', None)

        item['display_score'] = round(raw_display, 4)

    # 对 display_score 做最终归一化：第 1 名 = 1.0
    max_display = results[0]['display_score'] if results else 1.0
    if max_display > 0:
        for item in results:
            item['display_score'] = round(item['display_score'] / max_display, 4)

    return results
```

在 `search_similar_images` 的 return 前调用：

```python
# 原代码
if settings.RERANK_ENABLE:
    rerank_results = self._rerank2(formula, fused_results[:200])
    fused_results_new = self._rrf_fusion(
        routes=[fused_results[:200], rerank_results],
        top_k=top_k,
        dedupe_by_pid=dedupe_by_pid,
    )
    return self._compute_display_scores(fused_results_new)  # ★ 加这一行
else:
    return self._compute_display_scores(fused_results)       # ★ 加这一行
```

### 5.3 分数分布示例

假设 3 路检索，top_k=200：

| 排名 | 命中路数 | 平均归一化 cosine | display_score |
|------|----------|-------------------|---------------|
| 1    | 3/3      | 0.95              | 1.0000        |
| 5    | 3/3      | 0.88              | 0.9312        |
| 10   | 2/3      | 0.82              | 0.7890        |
| 30   | 2/3      | 0.60              | 0.5847        |
| 50   | 1/3      | 0.45              | 0.3926        |
| 100  | 1/3      | 0.30              | 0.2518        |
| 200  | 1/3      | 0.10              | 0.1267        |

与当前方案对比：当前方案排名 200 的分数可能还在 0.5 以上；优化后降到 0.13，区分度显著提升。

### 5.4 前端适配

前端展示时使用 `display_score` 替代原来的 `rrf_score`：

```javascript
// 原代码
`RRF Score: ${item.rrf_score.toFixed(4)}`

// 改为
`相似度: ${(item.display_score * 100).toFixed(1)}%`
```

同时保留 `rrf_score` 用于调试或高级模式。

### 5.5 可配参数

建议在 `config.py` 中新增：

```python
# 展示分数权重配置
DISPLAY_SCORE_W_RANK = 0.50
DISPLAY_SCORE_W_AGREEMENT = 0.30
DISPLAY_SCORE_W_COSINE = 0.20
DISPLAY_SCORE_DECAY_RATE = 0.03
```

---

## 六、L4：校准模型（有标注数据后实施）

### 6.1 适用场景

当项目有了评测标注数据（如 `exam_answer.txt` 扩充版），可以训练一个轻量校准模型，让展示分数变成"相关概率"，跨 query 可比。

### 6.2 方案概述

1. **特征提取**：对每条检索结果，提取 `(rrf_rank, hit_routes, avg_norm_cosine, max_cosine, min_cosine, text_route_rank, image_route_rank, image_text_route_rank)`。
2. **标注**：0/1 二分类，1 = 相关，0 = 不相关。
3. **模型**：Isotonic Regression 或 Platt Scaling（logistic regression），输入特征，输出 `P(relevant)`。
4. **部署**：训练好的模型序列化为 pickle/json，推理时加载，对每条结果实时计算 `calibrated_score`。

### 6.3 优势

- `calibrated_score = 0.85` 在任何 query 下都表示"85% 概率相关"，用户可以跨查询比较。
- 可以设置业务阈值：> 0.7 标绿色，0.4~0.7 标黄色，< 0.4 标灰色。

### 6.4 数据量要求

Isotonic Regression 对数据量要求很低，200~500 条标注即可得到可用的校准曲线。

---

## 七、实施计划

### 第一阶段：L1 + L2（1 天）

1. 修改 `_rrf_fusion`：增加分路动态归一化、加权 RRF、动态归一化输出。
2. 单元测试：构造 mock 数据验证分数分布是否合理。
3. 回归测试：用 `test_recall_4combos.py` 验证排名不退化（Recall@K 不下降）。

### 第二阶段：L3 + 前端适配（1 天）

1. 新增 `_compute_display_scores` 方法。
2. 在 `search_similar_images` 返回前调用。
3. 前端将 `rrf_score` 展示替换为 `display_score`。
4. 调整权重参数至用户满意。

### 第三阶段：L4（需标注数据，2~3 天）

1. 扩充评测标注集。
2. 训练校准模型。
3. 线上 A/B 对比。

---

## 八、风险评估与回退策略

### 8.1 排名退化风险

L2 的加权 RRF 会改变排序结果。通过权重下限 `(0.5 + 0.5 * norm_score)` 控制变动幅度：

- 最坏情况：cosine 最低的结果 RRF 贡献减半。
- 实际影响：主要影响中后段排名，头部排名变化很小。

**回退方案**：在 `config.py` 增加开关 `WEIGHTED_RRF_ENABLE`，设为 `False` 时退回原始 RRF。

### 8.2 参数敏感性

L3 的三个权重 `(W_RANK, W_AGREEMENT, W_COSINE)` 和衰减速率 `DECAY_RATE` 需要调参。建议：

- 先用默认值上线。
- 收集用户反馈，重点关注"排名 30~100 的结果分数是否还偏高"。
- 微调 `DECAY_RATE`（增大则后段分数下降更快）。

### 8.3 兼容性

新增 `display_score` 字段，不删除 `rrf_score`，对现有 API 消费方完全向后兼容。

---

## 九、完整改动文件清单

| 文件 | 改动内容 |
|------|----------|
| `services/search_service.py` | 修改 `_rrf_fusion`；新增 `_compute_display_scores`；修改 `search_similar_images` 返回逻辑 |
| `config.py` | 新增 `WEIGHTED_RRF_ENABLE`、`DISPLAY_SCORE_*` 参数 |
| `static/app.js` | `display_score` 替代 `rrf_score` 展示 |
| `static/index.html` | 展示文案从 "RRF Score" 改为 "相似度" |
| `tests/test_score_distribution.py` | 新增：分数分布验证测试 |
