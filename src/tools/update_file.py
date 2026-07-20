"""update_file: 统一文件修改工具 (create/overwrite/edit)。
所有操作限制在 workspace 内。"""

import os

def handler(args: dict) -> str:
    path = args.get("path", "")
    operation = args.get("operation", "overwrite")
    content = args.get("content", "")
    old_text = args.get("old_text", "")
    new_text = args.get("new_text", "")

    if not path: return "[update_file] 失败: path 必填"

    # workspace 解析 + 安全校验
    from src.workspace import WorkspaceManager
    wm = WorkspaceManager()
    if not wm.is_set():
        return "[update_file] 失败: workspace 未设置"
    try:
        full = wm.resolve(path)
    except ValueError as e:
        return f"[update_file] 失败: {e}"

    try:
        if operation == "create":
            if os.path.exists(full):
                return f"[update_file] 失败: 文件已存在: {path}"
            os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
            return f"[update_file] 成功 (create): {path}, {len(content)} 字符"

        elif operation == "overwrite":
            os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
            return f"[update_file] 成功 (overwrite): {path}, {len(content)} 字符"

        elif operation in ("edit", "replace"):
            if not os.path.exists(full):
                return f"[update_file] 失败: 文件不存在: {path}"
            if not old_text:
                return "[update_file] 失败: edit 需要 old_text 参数"
            with open(full, "r", encoding="utf-8") as f:
                original = f.read()
            if old_text not in original:
                return f"[update_file] 失败: 未找到匹配文本"
            updated = original.replace(old_text, new_text, 1)
            with open(full, "w", encoding="utf-8") as f:
                f.write(updated)
            return f"[update_file] 成功 (edit): {path}, 替换了 1 处"

        else:
            return f"[update_file] 失败: 未知 operation '{operation}' (支持: create/overwrite/edit)"

    except PermissionError as e:
        return f"[update_file] 失败: 无权限写入 {path}"
    except Exception as e:
        return f"[update_file] 失败: {e}"