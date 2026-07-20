"""
Memory Store：跨 session 的长期记忆管理。
持久化到 data/memory.json，支持手动添加/查看/删除。
只有 /memory 命令可以修改记忆，普通对话不会自动改写。
memory_id 格式: "mem_001", "mem_002", ...
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime


MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "memory.json")


@dataclass
class MemoryItem:
    memory_id: str
    content: str
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


class MemoryStore:
    def __init__(self):
        self._items: list[MemoryItem] = []
        os.makedirs(os.path.dirname(MEMORY_FILE), exist_ok=True)
        self._load()

    def _next_id(self) -> str:
        max_n = 0
        for m in self._items:
            if m.memory_id.startswith("mem_"):
                try:
                    n = int(m.memory_id[4:])
                    max_n = max(max_n, n)
                except ValueError:
                    pass
        return f"mem_{max_n + 1:03d}"

    def _load(self):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                self._items = [MemoryItem(**item) for item in data]
        except (FileNotFoundError, json.JSONDecodeError):
            self._items = []

    def _save(self):
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump([{"memory_id": m.memory_id, "content": m.content, "created_at": m.created_at}
                       for m in self._items], f, ensure_ascii=False, indent=2)

    def add(self, content: str) -> MemoryItem:
        item = MemoryItem(memory_id=self._next_id(), content=content)
        self._items.append(item)
        self._save()
        return item

    def list_all(self) -> list[MemoryItem]:
        return list(self._items)

    def delete(self, memory_id: str):
        before = len(self._items)
        self._items = [m for m in self._items if m.memory_id != memory_id]
        if len(self._items) == before:
            raise ValueError(f"Memory not found: {memory_id}")
        self._save()
