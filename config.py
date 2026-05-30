import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    # Milvus Configuration
    MILVUS_HOST = os.getenv("MILVUS_HOST", "192.168.31.7")
    MILVUS_PORT = int(os.getenv("MILVUS_PORT", "19530"))
    MILVUS_COLLECTION_NAME_IMAGE = os.getenv("MILVUS_COLLECTION_NAME_IMAGE", "formula_imgs_crop")
    MILVUS_COLLECTION_NAME_IMAGE_TEXT = os.getenv(
        "MILVUS_COLLECTION_NAME_IMAGE_TEXT", "formula_imgs_multimodal_crop"
    )
    MILVUS_COLLECTION_NAME_TEXT = os.getenv("MILVUS_COLLECTION_NAME_TEXT", "formula_text_4b_crop")

    # RRF Configuration
    RRF_K = 60

    # Search Configuration
    DEFAULT_TOP_K = int(os.getenv("DEFAULT_TOP_K", "200"))

    # Vector Field Names (Must match Milvus Collection Schema)
    VECTOR_FIELD = "vector"
    PID_FIELD = "pid"
    APP_NUMBER_FIELD = "app_number"
    PUB_NUMBER_FIELD = "pub_number"
    IMAGE_NAME_FIELD = "image_name"
    TEX_NAME_FIELD = "tex_name"
    TEXT_FIELD = "text"
    IMAGE_PATH_FIELD = "image_path"

    # Text embedding (for LaTeX -> vector single-path search)
    TEXT_EMBED_URL = os.getenv("TEXT_EMBED_URL", "http://192.168.31.7:8070/v1/embeddings")
    TEXT_EMBED_MODEL = os.getenv("TEXT_EMBED_MODEL", "merged_qwen3_embedding")
    TEXT_EMBED_TIMEOUT = int(os.getenv("TEXT_EMBED_TIMEOUT", "60"))

    # PaddleOCR-VL (vLLM OpenAI-compatible API)
    PADDLEOCR_VL_BASE_URL = os.getenv("PADDLEOCR_VL_BASE_URL", "http://127.0.0.1:8118/v1")
    PADDLEOCR_VL_MODEL = os.getenv("PADDLEOCR_VL_MODEL", "PaddleOCR-VL-0.9B")
    PADDLEOCR_VL_API_KEY = os.getenv("PADDLEOCR_VL_API_KEY", "EMPTY")
    PADDLEOCR_VL_TIMEOUT = int(os.getenv("PADDLEOCR_VL_TIMEOUT", "120"))
    PADDLEOCR_VL_PROMPT = os.getenv(
        "PADDLEOCR_VL_PROMPT",
        "请识别图片中的数学公式，仅输出 LaTeX 源码，不要任何解释或 Markdown 标记。",
    )

    # External retrieval / rerank (defaults off; enable per request)
    SEMENTICS_CANDIDATE_URL = os.getenv(
        "SEMENTICS_CANDIDATE_URL", "http://39.107.104.74:9081/retrievalRemake"
    )
    SEMENTICS_CANDIDATE_API_KEY = os.getenv("SEMENTICS_CANDIDATE_API_KEY", "")
    RERANK_URL = os.getenv("RERANK_URL", "http://192.168.31.4:8096/rerank")

    # Global defaults (request body can override)
    SEMENTICS_CANDIDATE_ENABLE = os.getenv("SEMENTICS_CANDIDATE_ENABLE", "false").lower() == "true"
    ONLY_TEXT_SEARCH = os.getenv("ONLY_TEXT_SEARCH", "true").lower() == "true"
    RERANK_ENABLE = os.getenv("RERANK_ENABLE", "false").lower() == "true"

    # Legacy alias
    SEMENTICS_CANDICATE_ENABLE = SEMENTICS_CANDIDATE_ENABLE


settings = Settings()
