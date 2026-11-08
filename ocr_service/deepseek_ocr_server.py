"""Local DeepSeek-OCR service for the Daily Logbook reading (rag_backend/services/logbook_ocr.py).

Runs on this computer, OUTSIDE Docker, with a Python environment that has PyTorch, transformers
4.46.3 and the DeepSeek-OCR model (for example the one in "D:\\deepseek ocr\\.venv"):

    "D:\\deepseek ocr\\.venv\\Scripts\\python.exe" ocr_service\\deepseek_ocr_server.py

The backend in Docker reaches it at http://host.docker.internal:8765 (DEEPSEEK_OCR_URL).
Without an NVIDIA GPU it runs on the CPU, which takes minutes per page; when it is slower than
DEEPSEEK_OCR_TIMEOUT_SECONDS the backend uses Mistral OCR instead (this service keeps working on
that page, and one page is read at a time).

POST /ocr?ext=png|jpg|jpeg|pdf  body: the scan's bytes  ->  {"text": "...", "pages": n, "seconds": s}
GET  /health                                         ->  {"status": "ok", "model_loaded": bool}

If API_KEY is set in the project's .env, every /ocr request must send it as X-OCR-Token.
Settings (environment or the project's .env): DEEPSEEK_OCR_HOST (default 0.0.0.0, so Docker can
reach it; Windows may ask to allow it through the firewall: allow it on private networks only),
DEEPSEEK_OCR_PORT (8765).
"""

import os
import tempfile
import threading
import time
import warnings
from contextlib import contextmanager
from pathlib import Path

import fitz  # PyMuPDF: renders PDF pages to images
import torch
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from transformers import AutoModel, AutoTokenizer
from transformers.utils import logging as hf_logging

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

OCR_MODEL = "deepseek-ai/DeepSeek-OCR"
# DeepSeek-OCR only understands its own fixed prompts.
OCR_PROMPT = "<image>\nFree OCR."
PDF_RENDER_DPI = 300
MAX_BYTES = 18 * 1024 * 1024
TOKEN = (os.environ.get("API_KEY") or "").strip()

_model = None
_tokenizer = None
_lock = threading.Lock()  # one page at a time (the model is not shared safely between threads)


@contextmanager
def _cpu_cuda_compatibility(model_dtype):
    """DeepSeek-OCR's infer() calls Tensor.cuda() and casts to bfloat16; on the CPU, send those
    back to the CPU and to the dtype the weights were loaded in."""
    original_cuda = torch.Tensor.cuda
    original_to = torch.Tensor.to

    def move_to_cpu(tensor, *args, **kwargs):
        return original_to(tensor, device="cpu")

    def to_model_dtype(tensor, *args, **kwargs):
        args = tuple(model_dtype if arg is torch.bfloat16 else arg for arg in args)
        if kwargs.get("dtype") is torch.bfloat16:
            kwargs["dtype"] = model_dtype
        return original_to(tensor, *args, **kwargs)

    torch.Tensor.cuda = move_to_cpu
    torch.Tensor.to = to_model_dtype
    try:
        yield
    finally:
        torch.Tensor.cuda = original_cuda
        torch.Tensor.to = original_to


@contextmanager
def _quiet_generation():
    previous = hf_logging.get_verbosity()
    hf_logging.set_verbosity_error()
    try:
        with warnings.catch_warnings():
            for category in (UserWarning, FutureWarning, DeprecationWarning):
                warnings.filterwarnings("ignore", category=category)
            yield
    finally:
        hf_logging.set_verbosity(previous)


def get_model():
    """Loads DeepSeek-OCR once (CUDA when available, otherwise the CPU, bfloat16 to halve the RAM)."""
    global _model, _tokenizer
    if _model is not None:
        return _model, _tokenizer
    use_cuda = torch.cuda.is_available()
    if not use_cuda:
        print("DeepSeek-OCR runs on the CPU: expect several minutes per page.")
    _tokenizer = AutoTokenizer.from_pretrained(OCR_MODEL, trust_remote_code=True)
    previous = hf_logging.get_verbosity()
    hf_logging.set_verbosity_error()
    try:
        model = AutoModel.from_pretrained(
            OCR_MODEL,
            _attn_implementation="flash_attention_2" if use_cuda else "eager",
            torch_dtype=torch.bfloat16,
            low_cpu_mem_usage=True,
            trust_remote_code=True,
            use_safetensors=True,
        )
    finally:
        hf_logging.set_verbosity(previous)
    # The checkpoint has no stored position_ids for the vision encoder: set the 0..N-1 counter.
    embeddings = model.model.vision_model.embeddings
    embeddings.position_ids.copy_(torch.arange(embeddings.position_ids.shape[-1]).expand_as(embeddings.position_ids))
    _model = model.eval().to("cuda" if use_cuda else "cpu")
    return _model, _tokenizer


def _clean(text: str) -> str:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.rstrip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _read_page(image_path: Path, output_dir: Path) -> str:
    model, tokenizer = get_model()
    started = time.time() - 1

    def infer():
        with _quiet_generation():
            return model.infer(
                tokenizer, prompt=OCR_PROMPT, image_file=str(image_path), output_path=str(output_dir),
                base_size=1024, image_size=640, crop_mode=True, save_results=True, test_compress=True,
            )

    if next(model.parameters()).device.type == "cuda":
        result = infer()
    else:
        with _cpu_cuda_compatibility(next(model.parameters()).dtype):
            result = infer()
    if isinstance(result, str) and result.strip():
        return _clean(result)
    # With save_results=True, infer() writes result.mmd instead of returning the text.
    saved = sorted(
        (path for pattern in ("*.mmd", "*.md", "*.txt") for path in output_dir.glob(pattern) if path.stat().st_mtime >= started),
        key=lambda path: path.stat().st_mtime,
    )
    return _clean(saved[-1].read_text(encoding="utf-8")) if saved else ""


def read_scan(content: bytes, extension: str) -> tuple[str, int]:
    with tempfile.TemporaryDirectory(prefix="deepseek-ocr-") as folder:
        work = Path(folder)
        if extension == "pdf":
            source = work / "scan.pdf"
            source.write_bytes(content)
            images = []
            with fitz.open(source) as document:
                for number, page in enumerate(document, start=1):
                    path = work / f"page_{number}.jpg"
                    page.get_pixmap(dpi=PDF_RENDER_DPI).save(str(path))
                    images.append(path)
        else:
            path = work / f"scan.{extension}"
            path.write_bytes(content)
            images = [path]
        texts = []
        for number, image in enumerate(images, start=1):
            output = work / f"out_{number}"
            output.mkdir()
            text = _read_page(image, output)
            texts.append(f"--- Page {number} ---\n{text}" if len(images) > 1 else text)
        return "\n\n".join(texts).strip(), len(images)


app = FastAPI(title="DeepSeek-OCR service")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model_loaded": _model is not None, "cuda": torch.cuda.is_available()}


def _read_locked(content: bytes, extension: str) -> tuple[str, int]:
    with _lock:
        return read_scan(content, extension)


@app.post("/ocr")
async def ocr(request: Request, ext: str) -> dict:
    if TOKEN and request.headers.get("X-OCR-Token") != TOKEN:
        raise HTTPException(status_code=401, detail="Missing or wrong X-OCR-Token.")
    extension = ext.lower().lstrip(".")
    if extension not in {"png", "jpg", "jpeg", "pdf"}:
        raise HTTPException(status_code=400, detail="Send a PNG, JPG or PDF scan.")
    content = await request.body()
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="The scan is empty or larger than 18 MB.")
    started = time.monotonic()
    # In a worker thread, so a long page does not block /health.
    text, pages = await run_in_threadpool(_read_locked, content, extension)
    seconds = round(time.monotonic() - started, 1)
    print(f"Read {pages} page(s) in {seconds} s ({len(text)} characters).")
    return {"text": text, "pages": pages, "seconds": seconds}


if __name__ == "__main__":
    host = os.environ.get("DEEPSEEK_OCR_HOST", "0.0.0.0")
    port = int(os.environ.get("DEEPSEEK_OCR_PORT", "8765"))
    print("Loading DeepSeek-OCR (the first start can take a few minutes)...")
    get_model()  # load before the first scan arrives
    print(f"DeepSeek-OCR service ready on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port)
