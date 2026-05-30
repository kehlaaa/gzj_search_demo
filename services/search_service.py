import re
import os
import math
from pymilvus import MilvusClient
from config import settings
from typing import List, Dict, Optional, Tuple
import logging
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

from services.embed_service import encode_text
from services.ocr_service import ocr_client

logger = logging.getLogger(__name__)

# 简单的白名单校验：仅允许字母、数字、下划线、连字符和点
SAFE_PATTERN = re.compile(r'^[a-zA-Z0-9_\-\.]+$')
DEFAULT_SEARCH_THRESHOLD = 0.001

def sanitize_input(value: str) -> str:
    if not value or not SAFE_PATTERN.match(value):
        raise ValueError(f"Invalid input format: {value}")
    return value

def sanitize_path(path: str) -> str:
    if not path:
        return ""
    # 规范化路径并检查是否尝试跳出根目录
    norm_path = os.path.normpath(path)
    if ".." in norm_path.split(os.sep):
        logger.warning(f"Path traversal attempt detected: {path}")
        return ""
    return norm_path

class MilvusService:
    def __init__(self):
        self.client = None
        self._connect()

    def _connect(self):
        try:
            self._client = MilvusClient(
                uri=f"http://{settings.MILVUS_HOST}:{settings.MILVUS_PORT}",
            )
            logger.info(f"Connected to Milvus at {settings.MILVUS_HOST}:{settings.MILVUS_PORT}")
        except Exception as e:
            logger.error(f"Failed to connect to Milvus: {e}")
            raise

    def get_images_by_app_number(self, app_number: str) -> List[Dict[str, str]]:
        """
        根据申请号 (app_number) 获取该申请号下所有的图片信息。
        """
        try:
            safe_app_number = sanitize_input(app_number)
            expr = f'{settings.APP_NUMBER_FIELD} == "{safe_app_number}"'

            result = self._client.query(
                collection_name=settings.MILVUS_COLLECTION_NAME_IMAGE,
                filter=expr,
                output_fields=[settings.APP_NUMBER_FIELD, settings.IMAGE_NAME_FIELD]
            )

            images = []
            for item in result:
                image_name = item.get(settings.IMAGE_NAME_FIELD, "")
                # Construct path based on actual folder structure
                image_path = f"data_crop/{safe_app_number}/{image_name}.jpg" if image_name else ""

                images.append({
                    "app_number": safe_app_number,
                    "image_name": image_name,
                    "image_path": image_path
                })
            images = sorted(images, key=lambda x: x['image_name'])
            return images
        except ValueError as ve:
            logger.warning(f"Input validation failed for app_number {app_number}: {ve}")
            return []
        except Exception as e:
            logger.error(f"Error fetching images for app_number {app_number}: {e}")
            return []

    def _search_sementics_candidate(self, app_number: str) -> Tuple[List[Dict], List[str]]:
        url = settings.SEMENTICS_CANDIDATE_URL
        headers = {"Content-Type": "application/json"}
        if settings.SEMENTICS_CANDIDATE_API_KEY:
            headers["k"] = settings.SEMENTICS_CANDIDATE_API_KEY
        # 请求数据
        data = {
            "sno":app_number,
            "top": 2000,
            "deduplicate": True,
            "synflag": False,
            "deselect": True,
            "rdiflag": False,
            "reorder_citation": True,
            "db": "CNTXT"
        }

        hits_list = []
        pub_lst = []
        # 发送POST请求
        try:
            response = requests.post(url, headers=headers, json=data)
            response = response.json()
            data = response["data"]["records"]
        except Exception as e:
            print(f"{app_number} error")
            return hits_list, pub_lst

        app_sets = set()
        for item in data[:800]:
            applyId = item.get("applyId", "")
            # with open("temppp.txt", "a", encoding="utf-8") as f:
            #     f.write(item.get("publicId", "")+"\n")
            if applyId:
                if applyId in app_sets:
                    continue
                app_sets.add(applyId)
                hits_list.append({
                    "app_number": applyId,
                    "referencedoccategory": item.get("referencedoccategory", "")
                })
            else:
                logger.warning(f"{item} no applyId")
                if item.get("publicId"):
                    pub_lst.append(item.get("publicId"))

        return hits_list, pub_lst

    def _encode_image(self, image_base64: str) -> list:
        """将 Base64 编码的图像转换为 Milvus 向量"""
        # return self._client.encode_image(image_base64)
        pass

    def _search_single_collection(self, collection_name: str, target_vector: list, top_k: int, expr: str = "", threshold: float = 0.001)  -> List[Dict]:
        """在指定 Collection 中执行向量检索"""
        try:
            results = self._client.search(
                collection_name=collection_name,
                data=[target_vector],
                limit=top_k,
                filter=expr,
                search_params={"metric_type": "COSINE", "params": {}},
                output_fields=[settings.APP_NUMBER_FIELD, settings.PUB_NUMBER_FIELD, settings.IMAGE_NAME_FIELD, settings.TEXT_FIELD]
            )
        except Exception as e:
            logger.error(f"Error in 第二路 Collection 检索: {e}")
            return None

        hits_list = []
        done_sets = set()
        for hits in results:
            for hit in hits:
                if hit["distance"] < threshold:
                    break
                r_image_name = hit["entity"].get(settings.IMAGE_NAME_FIELD, "")
                r_image_name_pre = r_image_name.split(".")[0]
                r_pid = hit["entity"].get(settings.APP_NUMBER_FIELD, "")
                r_pub_number = hit["entity"].get(settings.PUB_NUMBER_FIELD, "")
                image_path = f"data_crop/{r_pid}/{r_image_name_pre}.jpg" if r_image_name_pre else ""
                r_text = hit["entity"].get(settings.TEXT_FIELD, "")

                if (r_pid+r_text) in done_sets:
                    continue
                done_sets.add(r_pid+r_text)

                hits_list.append({
                    "image_path": image_path,
                    "pid": r_pid,
                    "image_name": r_image_name,
                    "app_number": r_pid,
                    "pub_number": r_pub_number,
                    "text": r_text,
                    "score": hit["distance"]
                })
        return hits_list

    def query_vector(self, collection_name: str, expr: str = "") -> List[Dict]:
        """查询指定 Collection 中的向量"""
        try:
            results = self._client.query(
                collection_name=collection_name,
                filter=expr,
                output_fields=[settings.VECTOR_FIELD, settings.TEXT_FIELD, settings.IMAGE_NAME_FIELD, settings.TEX_NAME_FIELD]
            )
            if not results:
                # logger.warning(f"No vector found for pid: {safe_pid}, image_name: {safe_image_name}")
                return []
        except Exception as e:
            # logger.error(f"Error querying vector for expr: {expr}: {e}")
            return []

        output_lst = []
        tex_sets = set()
        for item in results:
            image_name = item[settings.IMAGE_NAME_FIELD]
            tex_name = item.get(settings.TEX_NAME_FIELD, "")
            if tex_name in tex_sets:
                continue
            tex_sets.add(tex_name)
            output_lst.append((item[settings.VECTOR_FIELD], item[settings.TEXT_FIELD]))

        return output_lst

    # def _rerank(self, query: str, documents: List[str]) -> List[Dict]:
    #     """对文档进行重新排序"""
    #     # 1. 设置请求地址
    #     url = "http://117.128.41.70:8096/rerank"

    #     # 2. 设置请求头
    #     headers = {
    #         "Content-Type": "application/json"
    #     }

    #     # 1. 定义增强版 System Prompt
    #     # 重点强调了对 LaTeX 语法变体的兼容性
    #     system_instruction = (
    #         "Determine whether the document contains a mathematical formula "
    #         "that is semantically equivalent to the query formula. "
    #         "Treat different LaTeX syntax for the same math as identical "
    #         "(e.g., '\\frac{1}{2}' vs '0.5', '\\cdot' vs '*'). "
    #         "Ignore delimiters like '$$' or '\\[', and ignore variable renaming."
    #     )

    #     # 3. 设置请求数据 (Payload)
    #     # 使用字典格式，requests 会自动处理为 JSON
    #     payload = {
    #         "model": "qwen3-8b-reranker",
    #         # "instruction": system_instruction,
    #         "query": query,
    #         # "documents": [item["text"] for item in documents],
    #         "documents": [documents[0][settings.TEXT_FIELD], documents[1][settings.TEXT_FIELD]]
    #     }

    #     # 4. 发送 POST 请求
    #     try:
    #         response = requests.post(url, headers=headers, json=payload)
            
    #         # 5. 打印结果
    #         # 检查状态码是否为 200 (成功)
    #         if response.status_code == 200:
    #             print("请求成功！响应内容：")
    #             print(response.json()) # 如果返回的是 JSON
    #             results = response.json()["results"]
    #         else:
    #             logger.error(f"请求失败，状态码: {response.status_code}")
    #             logger.error(response.text)
    #             return None
                
    #     except Exception as e:
    #         logger.error(f"发生错误: {e}")
    #         return None
    #     print(len(results))
    #     rerank_results = []
    #     for item in results:
    #         index = item["index"]
    #         rerank_results.append(documents[index])
    #     return rerank_results

    def _rerank2(self, query: str, documents: List[Dict]) -> List[Dict]:
        """对文档进行重新排序"""
        url = settings.RERANK_URL
        headers = {
            "Content-Type": "application/json"
        }
        documents_new = [item[settings.TEXT_FIELD] for item in documents]
        system_instruction = "Determine whether the document contains a mathematical formula that is semantically equivalent to the query formula. Treat different LaTeX syntax for the same math as identical (e.g., '\\frac{1}{2}' vs '0.5', '\\cdot' vs '*'). Ignore delimiters like '$$' or '\\[', and ignore variable renaming."
        payload = {
            "queries": [query],
            "documents": documents_new,
            "system_instruction": system_instruction,
        }
        response = requests.post(url, headers=headers, json=payload)
        response = response.json()
        results = response[0]["results"]
        rerank_results = []
        for item in results:
            index = item["index"]
            rerank_results.append(documents[index])
        return rerank_results
    
    def _rerank(self, query: str, documents: List[str], max_workers: int = 5) -> List[Dict]:
        """对文档进行重新排序"""
        
        def single_request(payload):
            url = "http://117.128.41.70:8096/rerank"
            headers = {
                "Content-Type": "application/json"
            }
            
            try:
                response = requests.post(url, headers=headers, json=payload)
                
                if response.status_code == 200:
                    return response.json()
                else:
                    logger.error(f"请求失败，状态码: {response.status_code}")
                    logger.error(response.text)
                    return None
                    
            except Exception as e:
                logger.error(f"发生错误: {e}")
                return None

        # 由于一次只能处理一个文档，所以使用线程池并发处理每个文档
        all_results = []
        
        # 为每个文档创建请求负载
        doc_requests = []
        system_instruction = (
            "Determine whether the document contains a mathematical formula "
            "that is semantically equivalent to the query formula. "
            "Treat different LaTeX syntax for the same math as identical "
            "(e.g., '\\frac{1}{2}' vs '0.5', '\\cdot' vs '*'). "
            "Ignore delimiters like '$$' or '\\[', and ignore variable renaming."
        )
        for idx, doc in enumerate(documents):
            payload = {
                "model": "qwen3-8b-reranker",
                "instruction": system_instruction,
                "query": query,
                "documents": [doc[settings.TEXT_FIELD]]  # 每次只处理一个文档
            }
            doc_requests.append((payload, idx))

        # 使用线程池并发处理每个文档
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交所有任务
            future_to_doc = {
                executor.submit(single_request, payload): (payload, doc_idx) 
                for payload, doc_idx in doc_requests
            }
            
            # 收集结果
            indexed_results = []
            for future in as_completed(future_to_doc):
                payload, doc_idx = future_to_doc[future]
                response = future.result()
                
                if response is not None:
                    results = response.get("results", [])
                    for item in results:
                        # 计算原始文档的真正索引位置
                        original_idx = doc_idx
                        if 0 <= original_idx < len(documents):
                            indexed_results.append({
                                "index": original_idx,
                                "score": item.get("relevance_score", 0)
                            })

        # 根据分数排序
        indexed_results.sort(key=lambda x: x["score"], reverse=True)
        
        # 按照排序后的顺序返回文档
        rerank_results = []
        for result in indexed_results:
            original_idx = result["index"]
            if 0 <= original_idx < len(documents):
                rerank_results.append(documents[original_idx])
        
        return rerank_results

    def _image_dedupe_key(self, item: Dict) -> str:
        return item.get("image_name", "") or item.get("image_path", "")

    def _pack_pid_result(self, best_item: Dict, items: List[Dict]) -> Dict:
        """同一申请号合并多图，顶层字段保留最高分附图供前端展示。"""
        images_map = {}
        for item in items:
            key = self._image_dedupe_key(item)
            if not key:
                continue
            if key not in images_map or item.get("score", 0) > images_map[key].get("score", 0):
                images_map[key] = item
        merged = sorted(images_map.values(), key=lambda x: x.get("score", 0), reverse=True)
        display = best_item
        if merged and best_item.get("score", 0) < merged[0].get("score", 0):
            display = merged[0]
        res = display.copy()
        res["merged_images"] = merged
        res["image_count"] = len(merged)
        return res

    def _finalize_results(
        self,
        results: List[Dict],
        top_k: int,
        dedupe_by_pid: bool,
    ) -> List[Dict]:
        """Sort by score, dedupe by pid (merge images) or by (pid, image), truncate to top_k."""
        if not results:
            return []

        sorted_results = sorted(results, key=lambda x: x.get("score", 0), reverse=True)

        if dedupe_by_pid:
            pid_groups: Dict[str, Dict] = {}
            for item in sorted_results:
                pid = item.get("pid", "")
                if pid not in pid_groups:
                    pid_groups[pid] = {"best": item, "items": []}
                pid_groups[pid]["items"].append(item)
                if item.get("score", 0) > pid_groups[pid]["best"].get("score", 0):
                    pid_groups[pid]["best"] = item

            grouped = sorted(
                pid_groups.values(),
                key=lambda g: g["best"].get("score", 0),
                reverse=True,
            )
            final = []
            for group in grouped[:top_k]:
                final.append(self._pack_pid_result(group["best"], group["items"]))
            return final

        seen = set()
        final = []
        for item in sorted_results:
            key = (item.get("pid", ""), item.get("image_name", ""))
            if key in seen:
                continue
            seen.add(key)
            final.append(item)
            if len(final) >= top_k:
                break
        return final

    def _build_semantics_filter_expr(
        self,
        semantics_list: List[Dict],
        extra_app_numbers: Optional[List[str]] = None,
    ) -> str:
        app_number_list = []
        for item in semantics_list:
            item_app = item.get("app_number", "")
            if item_app.startswith("CN"):
                item_app = item_app[2:]
            if item_app:
                app_number_list.append(item_app)
        if extra_app_numbers:
            for item_number in extra_app_numbers:
                if item_number.startswith("CN"):
                    item_number = item_number[2:]
                if item_number and item_number not in app_number_list:
                    app_number_list.append(item_number)
        if not app_number_list:
            return ""
        return f'{settings.APP_NUMBER_FIELD} in {app_number_list}'

    def search_by_latex(
        self,
        latex: str,
        top_k: Optional[int] = None,
        dedupe_by_pid: bool = True,
        enable_semantics_candidate: bool = False,
        enable_rerank: bool = False,
        semantics_pid: Optional[str] = None,
    ) -> List[Dict]:
        """
        Single-path retrieval: embed LaTeX text -> search text vector collection.
        """
        if top_k is None:
            top_k = settings.DEFAULT_TOP_K

        if not latex or not latex.strip():
            raise ValueError("LaTeX text is empty")

        text_vector = encode_text(latex)
        search_limit = max(top_k * 4, 1000)
        expr = ""

        if enable_semantics_candidate and semantics_pid:
            safe_pid = semantics_pid[2:] if semantics_pid.startswith("CN") else semantics_pid
            try:
                semantics_list, pub_lst = self._search_sementics_candidate(safe_pid)
            except Exception as e:
                logger.error(f"Semantics candidate error: {e}")
                semantics_list, pub_lst = [], []
            if pub_lst:
                for pub_number in pub_lst:
                    rows = self._client.query(
                        collection_name=settings.MILVUS_COLLECTION_NAME_TEXT,
                        filter=f"{settings.PUB_NUMBER_FIELD} == '{pub_number}'",
                        output_fields=[settings.APP_NUMBER_FIELD],
                    )
                    if rows:
                        semantics_list.append({
                            "app_number": rows[0][settings.APP_NUMBER_FIELD],
                            "referencedoccategory": "",
                        })
            expr = self._build_semantics_filter_expr(semantics_list)

        hits = self._search_single_collection(
            settings.MILVUS_COLLECTION_NAME_TEXT,
            text_vector,
            search_limit,
            expr=expr,
            threshold=DEFAULT_SEARCH_THRESHOLD,
        )
        if not hits:
            return []

        if enable_rerank:
            reranked = self._rerank2(latex, hits[:200])
            fused = self._rrf_fusion(
                routes=[hits[:200], reranked],
                top_k=top_k,
                dedupe_by_pid=dedupe_by_pid,
            )
            return fused

        return self._finalize_results(hits, top_k, dedupe_by_pid)

    def recognize_latex_from_image(self, image_base64: str) -> str:
        return ocr_client.recognize_formula_latex(image_base64)

    def search_by_image_base64(
        self,
        image_base64: str,
        top_k: Optional[int] = None,
        dedupe_by_pid: bool = True,
        enable_semantics_candidate: bool = False,
        enable_rerank: bool = False,
        semantics_pid: Optional[str] = None,
    ) -> Dict:
        latex = self.recognize_latex_from_image(image_base64)
        results = self.search_by_latex(
            latex=latex,
            top_k=top_k,
            dedupe_by_pid=dedupe_by_pid,
            enable_semantics_candidate=enable_semantics_candidate,
            enable_rerank=enable_rerank,
            semantics_pid=semantics_pid,
        )
        return {"latex": latex, "results": results}

    def search_similar_images(
        self,
        pid: Optional[str] = None,
        image_name: Optional[str] = None,
        image_base64: Optional[str] = None,
        top_k: int = None,
        dedupe_by_pid: bool = True,
        only_text_search: bool = None,
        enable_semantics_candidate: bool = None,
        enable_rerank: bool = None,
    ) -> List[Dict[str, str]]:
        """
        通用相似图片搜索接口

        参数:
            pid: (可选) 图片所属的PID，仅在通过 image_name 搜索时使用
            image_name: (可选) 已知图片的名称，用于在库中查找该图并搜相似图
            image_base64: (可选) 图片的 Base64 字符串，用于直接搜索相似图
            top_k: 返回结果的数量
            dedupe_by_pid: True 每个申请号仅保留最高分 1 条；False 保留所有候选图片
            only_text_search: 是否仅使用文本检索模式，None 时使用 settings 默认值

        返回:
            包含相似图片信息的字典列表
        """
        if top_k is None:
            top_k = settings.DEFAULT_TOP_K

        # 如果调用方未显式指定，则回退到 settings 中的默认值
        if only_text_search is None:
            only_text_search = settings.ONLY_TEXT_SEARCH
        if enable_semantics_candidate is None:
            enable_semantics_candidate = settings.SEMENTICS_CANDIDATE_ENABLE
        if enable_rerank is None:
            enable_rerank = settings.RERANK_ENABLE

        # 扩大检索范围以确保 RRF 融合后有足够的数据
        search_limit = max(top_k * 4, 1000)

        if pid:
            if pid.startswith("CN"):
                pid = pid[2:]
            safe_pid = sanitize_input(pid)
            safe_image_name = sanitize_input(image_name)
        elif image_base64:
            safe_pid = ""
            safe_image_name = ""
            if enable_semantics_candidate:
                query_result = self._encode_image(image_base64)
                results_pre = self._search_single_collection(settings.MILVUS_COLLECTION_NAME_IMAGE, query_result, 5)
                if results_pre[0]["score"] > 0.98:
                    safe_pid = results_pre[0]["pid"]
                    safe_image_name = results_pre[0]["image_name"]
        else:
            # 如果两个参数都没传，或者是传了 pid 但没传 image_name
            raise ValueError("参数错误：请提供 'image_name' (配合pid) 或 'image_base64'")

        # 获取语义检索候选集
        semantics_list = []
        pub_lst = []
        if enable_semantics_candidate and safe_pid != "":
            try:
                semantics_list, pub_lst = self._search_sementics_candidate(safe_pid)
            except Exception as e:
                logger.error(f"Error in _search_sementics_candidate: {e}")
                semantics_list = []
        if not semantics_list:
            logger.warning(f"No semantic found for pid: {safe_pid}")
        if pub_lst:
            for pub_number in pub_lst:
                results = self._client.query(
                    collection_name=settings.MILVUS_COLLECTION_NAME_TEXT,
                    filter=f"{settings.PUB_NUMBER_FIELD} == '{pub_number}'",
                    output_fields=[settings.APP_NUMBER_FIELD]
                )
                if results:
                    app_number = results[0][settings.APP_NUMBER_FIELD]
                    semantics_list.append({
                        "app_number": app_number,
                        "referencedoccategory": ""
                    })
        # 获取编码向量
        if pid:
            formula = ""
            expr = f'{settings.APP_NUMBER_FIELD} == "{safe_pid}" and {settings.IMAGE_NAME_FIELD} == "{safe_image_name}"'
            candidate_list = [] # 兜底列表
            text_vector = []
            image_vector = []
            image_text_vector = []

            # 从第一路 Collection 获取 - 文本向量
            query_results = self.query_vector(settings.MILVUS_COLLECTION_NAME_TEXT, expr)
            if query_results:
                for item in query_results:
                    text_vector_s, formula_s = item
                    if text_vector_s:
                        text_vector.append(text_vector_s)
                        results_pre = self._search_single_collection(
                            settings.MILVUS_COLLECTION_NAME_TEXT, text_vector_s, top_k,
                            threshold=DEFAULT_SEARCH_THRESHOLD,
                        )
                        if results_pre:
                            candidate_list.extend(results_pre)
                    if formula_s:
                        if formula in formula_s:
                            formula = formula_s
                        elif formula_s not in formula:
                            if formula_s:
                                formula += formula_s
            else:
                logger.warning(f"No vector found for {settings.MILVUS_COLLECTION_NAME_TEXT}   pid: {safe_pid}, image_name: {safe_image_name}")

            if not only_text_search:
                # 从第二路 Collection 获取 - 图片向量
                query_results = self.query_vector(settings.MILVUS_COLLECTION_NAME_IMAGE, expr)
                if query_results:
                    for item in query_results:
                        image_vector_s, formula_s = item
                        if image_vector_s:
                            image_vector.append(image_vector_s)
                            results_pre = self._search_single_collection(
                                settings.MILVUS_COLLECTION_NAME_IMAGE, image_vector_s, top_k,
                                threshold=DEFAULT_SEARCH_THRESHOLD,
                            )
                            if results_pre:
                                candidate_list.extend(results_pre)
                        if not formula:
                            if formula_s:
                                if formula in formula_s:
                                    formula = formula_s
                                elif formula_s not in formula:
                                    formula += formula_s
                else:
                    logger.warning(f"No vector found for {settings.MILVUS_COLLECTION_NAME_IMAGE}   pid: {safe_pid}, image_name: {safe_image_name}")

                # 从第三路 Collection 获取 - 图文向量
                query_results = self.query_vector(settings.MILVUS_COLLECTION_NAME_IMAGE_TEXT, expr)
                if query_results:
                    for item in query_results:
                        image_text_vector_s, formula_s = item
                        if image_text_vector_s:
                            image_text_vector.append(image_text_vector_s)
                            results_pre = self._search_single_collection(
                                settings.MILVUS_COLLECTION_NAME_IMAGE_TEXT, image_text_vector_s, top_k,
                                threshold=DEFAULT_SEARCH_THRESHOLD,
                            )
                            if results_pre:
                                candidate_list.extend(results_pre)
                        if not formula:
                            if formula_s:
                                if formula in formula_s:
                                    formula = formula_s
                                elif formula_s not in formula:
                                    formula += formula_s
                else:
                    logger.warning(f"No vector found for {settings.MILVUS_COLLECTION_NAME_IMAGE_TEXT}   pid: {safe_pid}, image_name: {safe_image_name}")

            # 拼接检索的bool表达式
            expr = ""
            extra_apps = [item["app_number"] for item in candidate_list]
            if enable_semantics_candidate and semantics_list:
                expr = self._build_semantics_filter_expr(semantics_list, extra_apps)
            elif extra_apps:
                expr = self._build_semantics_filter_expr([], extra_apps)
            
            # 多路检索
            # results_route = None
            # all_routes = []
            # if text_vector:
            #     for item in text_vector:
            #         if item:
            #             try:
            #                 results_route = self._search_single_collection(settings.MILVUS_COLLECTION_NAME_TEXT, item, search_limit, expr=expr)
            #                 all_routes.append(results_route)
            #             except Exception as e:
            #                 logger.error(f"Error in 第三路 Collection 检索: {e}")
            # if image_vector:
            #     for item in image_vector:
            #         if item:
            #             try:
            #                 results_route = self._search_single_collection(settings.MILVUS_COLLECTION_NAME_IMAGE, item, search_limit, expr=expr)
            #                 all_routes.append(results_route)
            #             except Exception as e:
            #                 logger.error(f"Error in 第一路 Collection 检索: {e}")
            # if image_text_vector:
            #     for item in image_text_vector:
            #         if item:
            #             try:
            #                 results_route = self._search_single_collection(settings.MILVUS_COLLECTION_NAME_IMAGE_TEXT, item, search_limit, expr=expr)
            #                 all_routes.append(results_route)
            #             except Exception as e:
            #                 logger.error(f"Error in 第二路 Collection 检索: {e}")

            # 多路检索 (并发)
            all_routes = []
            search_tasks = []
            # start_time = time.time()

            for item in (text_vector or []):
                if item:
                    search_tasks.append((settings.MILVUS_COLLECTION_NAME_TEXT, item, search_limit, expr, "文本路"))
            for item in (image_vector or []):
                if item:
                    search_tasks.append((settings.MILVUS_COLLECTION_NAME_IMAGE, item, search_limit, expr, "图片路"))
            for item in (image_text_vector or []):
                if item:
                    search_tasks.append((settings.MILVUS_COLLECTION_NAME_IMAGE_TEXT, item, search_limit, expr, "图文路"))

            with ThreadPoolExecutor(max_workers=len(search_tasks) or 1) as executor:
                future_to_label = {
                    executor.submit(self._search_single_collection, col, vec, limit, ex): label
                    for col, vec, limit, ex, label in search_tasks
                }
                for future in as_completed(future_to_label):
                    label = future_to_label[future]
                    try:
                        result = future.result()
                        if result is not None:
                            all_routes.append(result)
                    except Exception as e:
                        logger.error(f"Error in {label} Collection 检索: {e}")

            if len(all_routes) == 0:
                return []
            fused_results = self._rrf_fusion(
                routes=all_routes,
                top_k=top_k,
                dedupe_by_pid=dedupe_by_pid,
            )

            if enable_rerank:
                rerank_results = self._rerank2(formula, fused_results[:200])

                fused_results_new = self._rrf_fusion(
                    routes=[fused_results[:200], rerank_results],
                    top_k=top_k,
                    dedupe_by_pid=dedupe_by_pid,
                )
                return fused_results_new
            else:
                return fused_results
        elif image_base64:
            return []
        return []

    def _rrf_fusion(self, routes: List[List[Dict]], top_k: int,
                    dedupe_by_pid: bool = True) -> List[Dict]:
        """
        使用 RRF (Reciprocal Rank Fusion) 算法融合多路结果。

        Args:
            routes: 一个列表，其中每个元素都是一个检索结果列表 (List[Dict])。
            top_k:  最终返回的 Top-K 结果数量。
            dedupe_by_pid:
                True  -> 按 pid 聚合为 1 条，merged_images 含该申请号下全部命中附图，
                        顶层 image_path/score 为最高分附图（供前端展示）；
                False -> 按 (pid, image_name) 聚合，每条对应一张图。
        """
        k_const = settings.RRF_K

        def make_key(item):
            if dedupe_by_pid:
                return item.get("pid", "")
            return (item.get("pid", ""), item.get("image_name", ""))

        def deduplicate_route(results):
            seen = {}
            for item in results:
                if dedupe_by_pid:
                    key = (item.get("pid", ""), item.get("image_name", ""))
                else:
                    key = make_key(item)
                if key not in seen or item["score"] > seen[key]["score"]:
                    seen[key] = item
            return list(seen.values())

        routes_deduped = [deduplicate_route(route) for route in routes]

        fusion_map = {}

        for route_results in routes_deduped:
            for rank, item in enumerate(route_results):
                key = make_key(item)
                score = 1.0 / (k_const + rank + 1)

                if key not in fusion_map:
                    fusion_map[key] = {
                        "rrf_score": 0.0,
                        "best_route_score": -1.0,
                        "best_image_info": {},
                        "all_items": {},
                    }

                fusion_map[key]["rrf_score"] += score

                if dedupe_by_pid:
                    img_key = self._image_dedupe_key(item)
                    if img_key:
                        prev = fusion_map[key]["all_items"].get(img_key)
                        if prev is None or item["score"] > prev.get("score", 0):
                            fusion_map[key]["all_items"][img_key] = item

                if item["score"] > fusion_map[key]["best_route_score"]:
                    fusion_map[key]["best_route_score"] = item["score"]
                    fusion_map[key]["best_image_info"] = item

        sorted_items = sorted(fusion_map.items(), key=lambda x: x[1]["rrf_score"], reverse=True)

        final_results = []
        routes_num = len(routes)
        scale_factor = math.ceil(1.0 / (settings.RRF_K + 1) * routes_num * 10000 + 1e-6) / 10000
        for _key, info in sorted_items[:top_k]:
            res = info["best_image_info"].copy()
            res["rrf_score"] = info["rrf_score"] / scale_factor
            if dedupe_by_pid:
                merged_items = list(info["all_items"].values())
                res = self._pack_pid_result(info["best_image_info"], merged_items)
                res["rrf_score"] = info["rrf_score"] / scale_factor
            final_results.append(res)

        return final_results

# 单例模式或全局实例
milvus_service = MilvusService()