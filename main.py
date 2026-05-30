from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from services.search_service import milvus_service
from services.ocr_service import ocr_client
import logging
import os
from datetime import datetime
from typing import Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Formula Image Search Demo",
    description="专利公式附图检索服务：支持 Milvus 向量检索、PaddleOCR-VL 公式识别与 LaTeX 单路检索",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

example_dir = os.path.join(os.path.dirname(__file__), "example")
if os.path.exists(example_dir):
    app.mount("/example", StaticFiles(directory=example_dir), name="example")

data_crop_dir = os.path.join(os.path.dirname(__file__), "data_crop")
if os.path.exists(data_crop_dir):
    app.mount("/data_crop", StaticFiles(directory=data_crop_dir), name="data_crop")


class SearchRequest(BaseModel):
    pid: str = Field(..., min_length=1, max_length=64, description="申请号")
    image_name: str = Field(..., min_length=1, max_length=128, description="图片名称")
    top_k: int = Field(default=200, ge=1, le=1000, description="返回结果数")
    dedupe_by_pid: bool = Field(
        default=True,
        description="按申请号聚合为1条，merged_images含该专利全部命中附图，展示最高分图",
    )
    only_text_search: bool = Field(default=True, description="是否仅使用文本向量单路检索")
    enable_semantics_candidate: bool = Field(
        default=False, description="是否启用外部语义候选过滤"
    )
    enable_rerank: bool = Field(default=False, description="是否启用 rerank 精排")


class ImageBase64Request(BaseModel):
    image_base64: str = Field(..., min_length=1, description="图像 Base64（可带 data:image/... 前缀）")
    mime_type: str = Field(default="image/jpeg", description="图像 MIME 类型")


class LatexSearchRequest(BaseModel):
    latex: str = Field(..., min_length=1, description="LaTeX 公式文本")
    top_k: int = Field(default=200, ge=1, le=1000)
    dedupe_by_pid: bool = Field(default=True)
    enable_semantics_candidate: bool = Field(default=False)
    enable_rerank: bool = Field(default=False)
    semantics_pid: Optional[str] = Field(
        default=None,
        max_length=64,
        description="启用语义候选时使用的申请号（可选）",
    )


class ImageSearchRequest(ImageBase64Request):
    top_k: int = Field(default=200, ge=1, le=1000)
    dedupe_by_pid: bool = Field(default=True)
    enable_semantics_candidate: bool = Field(default=False)
    enable_rerank: bool = Field(default=False)
    semantics_pid: Optional[str] = Field(default=None, max_length=64)


def _append_search_log(tag: str, payload: dict):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open("search.log", "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}], {tag}: {payload}\n")
    except OSError as exc:
        logger.warning("Failed to write search.log: %s", exc)


@app.get("/", response_class=HTMLResponse)
async def read_root():
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>Demo Loading...</h1>"


@app.get("/api/images")
async def get_images(
    app_number: str = Query(..., min_length=1, max_length=64, description="申请号"),
):
    if app_number.startswith("CN"):
        app_number = app_number[2:]
    try:
        images = milvus_service.get_images_by_app_number(app_number)
        return {"success": True, "data": images}
    except Exception as e:
        logger.error(f"Error in /api/images: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/search")
async def search_images(request: SearchRequest):
    """按申请号+附图名检索（默认：文本单路，无语义候选，无 rerank）"""
    _append_search_log("search", request.model_dump())
    try:
        results = milvus_service.search_similar_images(
            pid=request.pid,
            image_name=request.image_name,
            top_k=request.top_k,
            dedupe_by_pid=request.dedupe_by_pid,
            only_text_search=request.only_text_search,
            enable_semantics_candidate=request.enable_semantics_candidate,
            enable_rerank=request.enable_rerank,
        )
        return {"success": True, "data": results}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error in /api/search: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/ocr/health")
async def ocr_health():
    """检查 PaddleOCR-VL (vLLM) 服务连通性"""
    return {"success": True, "data": ocr_client.health_check()}


@app.post("/api/ocr/latex")
async def ocr_latex(request: ImageBase64Request):
    """图像 Base64 -> PaddleOCR-VL -> LaTeX 文本"""
    _append_search_log("ocr_latex", {"mime_type": request.mime_type, "image_len": len(request.image_base64)})
    try:
        latex = ocr_client.recognize_formula_latex(
            request.image_base64,
            mime_type=request.mime_type,
        )
        return {"success": True, "data": {"latex": latex}}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error in /api/ocr/latex: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/search/latex")
async def search_by_latex(request: LatexSearchRequest):
    """LaTeX 文本单路向量检索（默认：无语义候选，无 rerank）"""
    _append_search_log("search_latex", {k: v for k, v in request.model_dump().items() if k != "latex"})
    try:
        results = milvus_service.search_by_latex(
            latex=request.latex,
            top_k=request.top_k,
            dedupe_by_pid=request.dedupe_by_pid,
            enable_semantics_candidate=request.enable_semantics_candidate,
            enable_rerank=request.enable_rerank,
            semantics_pid=request.semantics_pid,
        )
        return {"success": True, "data": results}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error in /api/search/latex: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/search/image")
async def search_by_image(request: ImageSearchRequest):
    """图像 Base64 -> OCR LaTeX -> 单路文本向量检索（推荐默认入口）"""
    _append_search_log(
        "search_image",
        {
            "mime_type": request.mime_type,
            "image_len": len(request.image_base64),
            "top_k": request.top_k,
            "dedupe_by_pid": request.dedupe_by_pid,
            "enable_semantics_candidate": request.enable_semantics_candidate,
            "enable_rerank": request.enable_rerank,
        },
    )
    try:
        payload = milvus_service.search_by_image_base64(
            image_base64=request.image_base64,
            top_k=request.top_k,
            dedupe_by_pid=request.dedupe_by_pid,
            enable_semantics_candidate=request.enable_semantics_candidate,
            enable_rerank=request.enable_rerank,
            semantics_pid=request.semantics_pid,
        )
        return {"success": True, "data": payload}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error in /api/search/image: {e}")
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8084)
