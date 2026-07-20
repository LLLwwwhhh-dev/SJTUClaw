"""统一的文件读取工具：纯文本 + docx + pdf 文本提取。"""
import os

TEXT_EXTS = {".txt", ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css",
             ".json", ".md", ".yaml", ".yml", ".toml", ".cfg", ".ini",
             ".sh", ".bash", ".go", ".rs", ".c", ".cpp", ".h", ".java",
             ".rb", ".php", ".xml", ".svg", ".log", ".csv", ".sql", ".env"}

MAX_CHARS = 10000


def read_text(path: str) -> str:
    """读取文件文本内容，自动处理纯文本/docx/pdf。"""
    ext = os.path.splitext(path)[1].lower()

    if ext in TEXT_EXTS:
        return _read_plain(path)

    if ext == ".docx":
        return _read_docx(path)

    if ext == ".pdf":
        return _read_pdf(path)

    # fallback: try plain text
    return _read_plain(path)


def is_binary(path: str) -> bool:
    """快速检测是否为二进制文件（不可预览）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".docx", ".pdf"):
        return False  # 我们可以处理
    try:
        with open(path, "rb") as fb:
            chunk = fb.read(2048)
        return b"\x00" in chunk
    except Exception:
        return True


def _read_plain(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read(MAX_CHARS)


def _read_docx(path: str) -> str:
    try:
        from docx import Document
        doc = Document(path)
        paragraphs = []
        for para in doc.paragraphs:
            if para.text.strip():
                paragraphs.append(para.text)
        text = "\n\n".join(paragraphs)
        return text[:MAX_CHARS] if text else "(docx 文件内容为空)"
    except ImportError:
        return "[错误] python-docx 未安装，无法读取 .docx 文件"
    except Exception as e:
        return f"[错误] 读取 docx 失败: {e}"


def _read_pdf(path: str) -> str:
    try:
        from PyPDF2 import PdfReader
        reader = PdfReader(path)
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text and text.strip():
                pages.append(text.strip())
        text = "\n\n--- 分页 ---\n\n".join(pages)
        return text[:MAX_CHARS] if text else "(PDF 无可提取文本，可能是扫描件)"
    except ImportError:
        return "[错误] PyPDF2 未安装，无法读取 .pdf 文件"
    except Exception as e:
        return f"[错误] 读取 PDF 失败: {e}"
