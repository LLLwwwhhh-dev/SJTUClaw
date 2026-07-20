"""
Workspace Manager — claw 的操作边界。

- 用户设置 workspace 目录
- 所有文件操作（读/写/执行）默认在 workspace 内
- 相对路径按 workspace 解析
- 拒绝 ../ 或绝对路径逃逸
"""

import os
from typing import Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKSPACE_FILE = os.path.join(PROJECT_ROOT, "data", "workspace.json")

class WorkspaceManager:
    def __init__(self):
        self._workspace: Optional[str] = None
        os.makedirs(os.path.dirname(WORKSPACE_FILE), exist_ok=True)
        self._load()

    def _load(self):
        import json
        try:
            with open(WORKSPACE_FILE, "r") as f:
                self._workspace = json.load(f).get("path")
        except (FileNotFoundError, json.JSONDecodeError):
            self._workspace = None

    def _save(self):
        import json
        with open(WORKSPACE_FILE, "w") as f:
            json.dump({"path": self._workspace}, f)

    def set(self, path: str):
        """设置 workspace 目录。目录必须存在。"""
        expanded = os.path.expanduser(path)
        if not os.path.exists(expanded):
            raise ValueError(f"目录不存在: {expanded}")
        if not os.path.isdir(expanded):
            raise ValueError(f"不是目录: {expanded}")
        self._workspace = os.path.abspath(expanded)
        self._save()

    def get(self) -> Optional[str]:
        return self._workspace

    def resolve(self, rel_path: str) -> str:
        """
        将相对路径解析为 workspace 内的绝对路径。
        拒绝逃逸 workspace 的路径。

        Args:
            rel_path: 相对路径

        Returns:
            绝对路径

        Raises:
            ValueError: workspace 未设置或路径逃逸
        """
        if not self._workspace:
            raise ValueError("Workspace 未设置，无法解析路径。请先设置 workspace。")
        resolved = os.path.normpath(os.path.join(self._workspace, rel_path))
        ws = os.path.normpath(self._workspace)
        if not resolved.startswith(ws + os.sep) and resolved != ws:
            raise ValueError(f"路径逃逸 workspace: {rel_path} → {resolved}")
        return resolved

    def is_set(self) -> bool:
        return self._workspace is not None

    def info(self) -> str:
        if not self._workspace:
            return "Workspace 未设置"
        return f"Workspace: {self._workspace}"