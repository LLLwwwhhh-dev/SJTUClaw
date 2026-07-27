"""
会话数据层：消息、会话、会话仓库。
每个 session 独立持久化为 data/sessions/{session_id}.json。
支持 summary、compaction 和 skill 使用记录。
"""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "sessions")
COMPACTION_THRESHOLD = 30
KEEP_RECENT = 10


@dataclass
class Message:
    role: str
    content: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    def to_dict(self) -> dict:
        return {"role": self.role, "content": self.content, "timestamp": self.timestamp}
    @classmethod
    def from_dict(cls, data: dict) -> "Message":
        return cls(role=data["role"], content=data["content"],
                   timestamp=data.get("timestamp", datetime.now().isoformat()))


@dataclass
class Session:
    session_id: str
    title: str = "新会话"
    messages: list = field(default_factory=list)
    summary: str = ""
    skill_usages: list = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    def add(self, role: str, content: str):
        self.messages.append(Message(role=role, content=content))
        self.updated_at = datetime.now().isoformat()
    def to_list(self) -> list[dict]:
        return [msg.to_dict() for msg in self.messages]
    @property
    def message_count(self) -> int:
        return len(self.messages)
    def to_dict(self) -> dict:
        return {"session_id": self.session_id, "title": self.title,
                "messages": [m.to_dict() for m in self.messages],
                "summary": self.summary, "created_at": self.created_at,
                "updated_at": self.updated_at,
                "skill_usages": self.skill_usages}
    @classmethod
    def from_dict(cls, data: dict) -> "Session":
        return cls(session_id=data["session_id"], title=data.get("title", "新会话"),
                   messages=[Message.from_dict(m) for m in data.get("messages", [])],
                   summary=data.get("summary", ""),
                   skill_usages=data.get("skill_usages", []),
                   created_at=data.get("created_at", datetime.now().isoformat()),
                   updated_at=data.get("updated_at", datetime.now().isoformat()))

    def add_skill_usage(self, usage: dict):
        """记录一次 skill 使用。usage 包含: skill_name, source, user_task, auto_reason, used_at。"""
        self.skill_usages.append(usage)


class SessionStore:
    def __init__(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self._sessions: dict[str, Session] = {}
        self._active_id: Optional[str] = None
        self._load_all()

    def _next_session_id(self) -> str:
        if not self._sessions:
            return "default"
        max_n = 1
        for sid in self._sessions:
            m = re.match(r"session_(\d+)", sid)
            if m:
                max_n = max(max_n, int(m.group(1)))
        return f"session_{max_n + 1:03d}"

    def _file_path(self, session_id: str) -> str:
        return os.path.join(DATA_DIR, f"{session_id}.json")

    def _save(self, session: Session):
        try:
            with open(self._file_path(session.session_id), "w", encoding="utf-8") as f:
                json.dump(session.to_dict(), f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[保存失败] {session.session_id}: {e}")

    def _load_all(self):
        if not os.path.exists(DATA_DIR):
            return
        for filename in sorted(os.listdir(DATA_DIR)):
            if not filename.endswith(".json"):
                continue
            filepath = os.path.join(DATA_DIR, filename)
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                session = Session.from_dict(data)
                self._sessions[session.session_id] = session
            except Exception as e:
                backup = filepath + ".bak"
                try:
                    os.rename(filepath, backup)
                except Exception:
                    pass
                print(f"[解析失败] {filename} 已跳过 (备份: {backup})，原因: {e}")

    def create(self, title: str = "新会话", session_id: Optional[str] = None) -> Session:
        sid = session_id or self._next_session_id()
        session = Session(session_id=sid, title=title)
        self._sessions[sid] = session
        self._active_id = sid
        self._save(session)
        return session

    def get(self, session_id: str) -> Optional[Session]:
        return self._sessions.get(session_id)

    def get_by_index(self, index: int) -> Optional[Session]:
        sessions = self.list_all()
        if 1 <= index <= len(sessions):
            return sessions[index - 1]
        return None

    def get_active(self) -> Optional[Session]:
        if self._active_id:
            return self._sessions.get(self._active_id)
        return None

    def list_all(self) -> list[Session]:
        return sorted(self._sessions.values(), key=lambda s: s.created_at)

    def switch(self, session_id: str) -> Session:
        if session_id not in self._sessions:
            raise ValueError(f"Session not found: {session_id}")
        self._active_id = session_id
        return self._sessions[session_id]

    def rename(self, session_id: str, title: str):
        if session_id not in self._sessions:
            raise ValueError(f"Session not found: {session_id}")
        self._sessions[session_id].title = title
        self._sessions[session_id].updated_at = datetime.now().isoformat()
        self._save(self._sessions[session_id])

    def delete(self, session_id: str):
        if session_id not in self._sessions:
            raise ValueError(f"Session not found: {session_id}")
        del self._sessions[session_id]
        if self._active_id == session_id:
            self._active_id = None
        try:
            os.remove(self._file_path(session_id))
        except Exception:
            pass

    def reload(self, session_id: str):
        """从磁盘重新加载指定 session，原地更新内存中的对象。

        用于多进程场景（CLI + Web 同时运行）下同步对方的写入。
        """
        filepath = self._file_path(session_id)
        if not os.path.exists(filepath):
            return  # 文件不存在，保持内存状态不变
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            fresh = Session.from_dict(data)
        except Exception:
            return  # 解析失败，保持内存状态不变
        existing = self._sessions.get(session_id)
        if existing is None:
            self._sessions[session_id] = fresh
        else:
            # 原地更新，保证外部持有的引用也反映最新数据
            existing.title = fresh.title
            existing.messages.clear()
            existing.messages.extend(fresh.messages)
            existing.summary = fresh.summary
            existing.skill_usages.clear()
            existing.skill_usages.extend(fresh.skill_usages)
            existing.updated_at = fresh.updated_at

    def reload_all(self):
        """从磁盘重新加载所有 session。"""
        self._load_all()

    @property
    def active_id(self) -> Optional[str]:
        return self._active_id