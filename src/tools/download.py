"""create_download: 为 workspace 内文件创建可下载链接（支持持久化恢复）。"""

import os, json, time
from datetime import datetime
from uuid import uuid4

_DOWNLOADS = {}  # {download_id: (file_path, created_at)}
_DL_LOCK = __import__("threading").Lock()
_DL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "downloads")

def _save_registry():
    """持久化下载注册表到磁盘。"""
    try:
        with open(os.path.join(_DL_DIR, "registry.json"), "w") as f:
            json.dump({k: {"path": v[0], "created_at": v[1]} for k, v in _DOWNLOADS.items()}, f, ensure_ascii=False, indent=2)
    except: pass

def _load_registry():
    """服务器重启后从磁盘恢复下载注册表。"""
    p = os.path.join(_DL_DIR, "registry.json")
    if os.path.exists(p):
        try:
            data = json.load(open(p, "r"))
            for k, v in data.items():
                _DOWNLOADS[k] = (v["path"], v.get("created_at", ""))
        except: pass

def register(file_path: str) -> str:
    """注册一个下载，返回 download_id。"""
    os.makedirs(_DL_DIR, exist_ok=True)
    with _DL_LOCK:
        dl_id = uuid4().hex[:8]
        _DOWNLOADS[dl_id] = (file_path, datetime.now().isoformat())
        _save_registry()
    return dl_id

def get(dl_id: str) -> str | None:
    """根据 download_id 获取文件路径（支持持久化恢复）。"""
    with _DL_LOCK:
        entry = _DOWNLOADS.get(dl_id)
        return entry[0] if entry else None

def handler(args: dict) -> str:
    """为 workspace 文件创建下载链接。返回 /api/download/xxx 格式 URL，需原样包含在回复中。"""
    path = args.get("path", "")
    if not path: return "[create_download] 失败: path 必填"

    from src.workspace import WorkspaceManager
    wm = WorkspaceManager()
    if not wm.is_set(): return "[create_download] 失败: workspace 未设置"

    try: full = wm.resolve(path)
    except ValueError as e: return f"[create_download] 失败: {e}"

    if not os.path.exists(full): return f"[create_download] 失败: 文件不存在: {path}"
    if os.path.isdir(full): return f"[create_download] 失败: 是目录: {path}"

    try:
        dl_id = register(full)
        fname = os.path.basename(full)
        return f"[create_download] 成功: /api/download/{dl_id}（文件名: {fname}，路径: {path}）"
    except Exception as e:
        return f"[create_download] 失败: {e}"

_load_registry()
