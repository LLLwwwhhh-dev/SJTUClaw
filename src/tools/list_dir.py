"""list_dir: 列出目录内容。支持 workspace 路径解析。"""
import os
MAX_FILES = 200
def handler(args: dict) -> str:
    path = args.get("path", ".")
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        try:
            from src.workspace import WorkspaceManager
            wm = WorkspaceManager()
            if wm.is_set():
                path = wm.resolve(path)
        except:
            pass
    if not os.path.exists(path): return f"[错误] 目录不存在: {path}"
    if not os.path.isdir(path): return f"[错误] 不是目录: {path}"
    try: items = sorted(os.listdir(path))
    except PermissionError: return f"[错误] 无权限: {path}"
    if len(items) > MAX_FILES:
        items = items[:MAX_FILES]; items.append(f"... 还有 {len(os.listdir(path)) - MAX_FILES} 项")
    lines = [f"目录: {path} ({len(items)} 项)"]
    for item in items:
        full = os.path.join(path, item)
        prefix = "[DIR]" if os.path.isdir(full) else "[FILE]"
        try: size = f" ({os.path.getsize(full):,}B)" if not os.path.isdir(full) else ""
        except OSError: size = ""
        lines.append(f"  {prefix} {item}{size}")
    return "\n".join(lines)