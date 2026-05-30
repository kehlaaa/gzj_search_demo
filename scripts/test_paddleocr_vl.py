#!/usr/bin/env python3
"""
PaddleOCR-VL (vLLM) 服务连通性与公式识别测试脚本。

用法:
  # 仅健康检查
  python scripts/test_paddleocr_vl.py --health-only

  # 使用本地图片测试 OCR
  python scripts/test_paddleocr_vl.py --image /path/to/formula.jpg

  # 测试本项目的 FastAPI OCR 接口
  python scripts/test_paddleocr_vl.py --image /path/to/formula.jpg --via-api http://127.0.0.1:8084
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys

import requests

# 允许从项目根目录运行
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import settings  # noqa: E402
from services.ocr_service import ocr_client  # noqa: E402


def load_image_base64(path: str) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def test_health():
    print("=== PaddleOCR-VL health ===")
    print(f"BASE_URL: {settings.PADDLEOCR_VL_BASE_URL}")
    print(f"MODEL:    {settings.PADDLEOCR_VL_MODEL}")
    result = ocr_client.health_check()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result.get("ok", False)


def test_ocr_direct(image_path: str):
    print("=== Direct OCR (vLLM client) ===")
    b64 = load_image_base64(image_path)
    latex = ocr_client.recognize_formula_latex(b64)
    print("LaTeX:")
    print(latex)
    return latex


def test_ocr_via_api(api_base: str, image_path: str):
    print(f"=== OCR via API {api_base} ===")
    b64 = load_image_base64(image_path)
    url = f"{api_base.rstrip('/')}/api/ocr/latex"
    resp = requests.post(url, json={"image_base64": b64}, timeout=180)
    print(f"HTTP {resp.status_code}")
    print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
    resp.raise_for_status()
    return resp.json()["data"]["latex"]


def test_search_via_api(api_base: str, image_path: str, top_k: int = 10):
    print(f"=== Search via API {api_base} ===")
    b64 = load_image_base64(image_path)
    url = f"{api_base.rstrip('/')}/api/search/image"
    resp = requests.post(
        url,
        json={"image_base64": b64, "top_k": top_k},
        timeout=300,
    )
    print(f"HTTP {resp.status_code}")
    body = resp.json()
    if body.get("success"):
        data = body["data"]
        print("LaTeX:", data.get("latex", "")[:500])
        print(f"Results: {len(data.get('results', []))}")
        for i, item in enumerate(data.get("results", [])[:5]):
            print(f"  [{i+1}] pid={item.get('pid')} score={item.get('score')}")
    else:
        print(json.dumps(body, ensure_ascii=False, indent=2))
    resp.raise_for_status()


def main():
    parser = argparse.ArgumentParser(description="Test PaddleOCR-VL deployment")
    parser.add_argument("--health-only", action="store_true", help="Only run health check")
    parser.add_argument("--image", type=str, help="Local image path for OCR test")
    parser.add_argument("--via-api", type=str, default="", help="FastAPI base URL, e.g. http://127.0.0.1:8084")
    parser.add_argument("--search", action="store_true", help="Also test /api/search/image")
    parser.add_argument("--top-k", type=int, default=10)
    args = parser.parse_args()

    ok = test_health()
    if args.health_only:
        sys.exit(0 if ok else 1)

    if not args.image:
        print("No --image provided; health check done.")
        sys.exit(0 if ok else 1)

    if args.via_api:
        test_ocr_via_api(args.via_api, args.image)
        if args.search:
            test_search_via_api(args.via_api, args.image, top_k=args.top_k)
    else:
        test_ocr_direct(args.image)


if __name__ == "__main__":
    main()
