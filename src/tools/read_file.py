"""read_file: 读取文本文件内容（最多5000字）。支持 workspace 路径解析。"""
import os
MAX_CHARS = 5000
def handler(args: dict) -> str:
    path = args.get("path", "")
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        from src.workspace import WorkspaceManager
        wm = WorkspaceManager()
        if wm.is_set():
            path = wm.resolve(path)
    if not os.path.exists(path): return f"[错误] 文件不存在: {path}"
    if os.path.isdir(path): return f"[错误] 是目录: {path}"
    try:
        with open(path, "rb") as fb:
            if b"\x00" in fb.read(1024): return f"[错误] 二进制文件: {path}"
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(MAX_CHARS + 1)
        truncated = len(content) > MAX_CHARS
        if truncated: content = content[:MAX_CHARS]
        return f"文件: {path} ({len(content)} 字符{' (已截断)' if truncated else ''})\n\n{content}"
    except PermissionError: return f"[错误] 无权限: {path}"
    except Exception as e: return f"[错误] 读取失败: {e}"