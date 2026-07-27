"""create_download: 为 workspace 内文件创建可下载链接。"""

import os, json
from datetime import datetime
from uuid import uuid4

_DOWNLOADS = {}
_DL_LOCK = __import__("threading").Lock()
_DL_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "downloads"
)

def _save_registry():
    try:
        os.makedirs(_DL_DIR, exist_ok=True)
        with open(os.path.join(_DL_DIR, "registry.json"), "w") as f:
            json.dump(
                {k: {"path": v[0], "created_at": v[1]} for k, v in _DOWNLOADS.items()},
                f, ensure_ascii=False, indent=2,
            )
    except Exception:
        pass

def _load_registry():
    p = os.path.join(_DL_DIR, "registry.json")
    if os.path.exists(p):
        try:
            data = json.load(open(p, "r"))
            for k, v in data.items():
                _DOWNLOADS[k] = (v["path"], v.get("created_at", ""))
        except Exception:
            pass

def register(file_path: str) -> str:
    os.makedirs(_DL_DIR, exist_ok=True)
    with _DL_LOCK:
        dl_id = uuid4().hex[:8]
        _DOWNLOADS[dl_id] = (file_path, datetime.now().isoformat())
        _save_registry()
    return dl_id

def get(dl_id: str):
    with _DL_LOCK:
        entry = _DOWNLOADS.get(dl_id)
        return entry[0] if entry else None

def handler(args: dict) -> str:
    """create_download 工具 handler。"""
    path = args.get("path", "")
    if not path:
        return "[create_download] 失败: path 必填"
    from src.workspace import WorkspaceManager
    wm = WorkspaceManager()
    if not wm.is_set():
        return "[create_download] 失败: workspace 未设置"
    try:
        full = wm.resolve(path)
    except ValueError as e:
        return f"[create_download] 失败: {e}"
    if not os.path.exists(full):
        return f"[create_download] 失败: 文件不存在: {path}"
    if os.path.isdir(full):
        return f"[create_download] 失败: 是目录: {path}"
    try:
        dl_id = register(full)
        fname = os.path.basename(full)
        return f"[create_download] 成功: /api/download?file={path}（文件名: {fname}）"
    except Exception as e:
        return f"[create_download] 失败: {e}"

_load_registry()
