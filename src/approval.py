"""Approval Store: 管理危险 tool 的审批请求。支持 CLI 和 Gateway 两种模式。"""
import json, os, time, threading
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

@dataclass
class ApprovalRequest:
    approval_id: str
    tool_name: str
    tool_args: dict
    session_id: str
    status: str = "pending"  # pending / approved / denied
    reason: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())

class ApprovalStore:
    """审批存储。全局单例，CLI 和 Gateway 共用。"""
    _instance = None
    def __new__(cls): 
        if cls._instance is None: cls._instance = super().__new__(cls); cls._instance._init()
        return cls._instance
    def _init(self):
        self._lock = threading.Lock()
        self._items: dict[str, ApprovalRequest] = {}
        self._continuations: dict[str, callable] = {}  # session_id -> continuation fn
    def create(self, tool_name: str, tool_args: dict, session_id: str) -> str:
        aid = uuid4().hex[:8]
        with self._lock:
            self._items[aid] = ApprovalRequest(approval_id=aid, tool_name=tool_name, tool_args=tool_args, session_id=session_id)
        return aid
    def get(self, aid: str) -> ApprovalRequest | None:
        return self._items.get(aid)
    def approve(self, aid: str):
        with self._lock:
            if aid in self._items: self._items[aid].status = "approved"
    def deny(self, aid: str, reason: str = ""):
        with self._lock:
            if aid in self._items: self._items[aid].status = "denied"; self._items[aid].reason = reason
    def list_pending(self) -> list[ApprovalRequest]:
        return [a for a in self._items.values() if a.status == "pending"]

DANGEROUS_TOOLS = {"update_file", "run_command", "new_shell"}