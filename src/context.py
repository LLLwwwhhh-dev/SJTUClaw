"""上下文构建：system + soul + workspace + memory + skill + summary + history."""
from datetime import datetime
from src.session import Session

class ContextBuilder:
    """构建每次 LLM 请求的消息列表。
    
    支持 skill system:
    - 轻量 skill 索引始终加入 system prompt
    - 当 skill 被激活后，完整 skill 上下文加入 system prompt
    """

    def __init__(self, system_prompt: str, soul: str, memory_store, tool_registry=None, workspace=None, skill_registry=None):
        self.system_prompt = system_prompt
        self.soul = soul
        self.memory_store = memory_store
        self.tool_registry = tool_registry
        self.workspace = workspace
        self.skill_registry = skill_registry
        self._active_skill_name = None
        self._active_skill_context = None

    def activate_skill(self, name: str, source: str, reason: str = ""):
        """激活一个 skill，后续 build() 会包含其完整上下文。"""
        if not self.skill_registry:
            return False
        # 传入 workspace 路径以解析 SKILL.md 中的 {workspace} 模板变量
        ws_path = self.workspace.get() if self.workspace and self.workspace.is_set() else ""
        ctx = self.skill_registry.build_skill_context(name, source, reason, workspace_path=ws_path)
        if not ctx:
            return False
        self._active_skill_name = name
        self._active_skill_context = ctx
        return True

    def deactivate_skill(self):
        """取消激活当前 skill。"""
        self._active_skill_name = None
        self._active_skill_context = None

    def build(self, session: Session) -> list[dict]:
        parts = [self.system_prompt]
        if self.soul:
            parts.append(self.soul)
        # 注入当前准确时间，防止 LLM 自己编造日期
        now = datetime.now()
        parts.append(f"\n[当前时间] {now.strftime('%Y-%m-%d %H:%M:%S')} (星期{['一','二','三','四','五','六','日'][now.weekday()]})\n")
        if self.workspace and self.workspace.is_set():
            parts.append(f"\n[当前 workspace]\n{self.workspace.get()}")
        if session.summary:
            parts.append(f"\n[当前会话摘要]\n{session.summary}")
        memories = self.memory_store.list_all()
        if memories:
            parts.append("\n[用户长期记忆]")
            for m in memories:
                parts.append(f"({m.memory_id}) {m.content}")
        # Skill index (轻量，始终包含)
        if self.skill_registry:
            idx = self.skill_registry.build_index()
            if idx:
                parts.append(idx)
        # 当前激活的 skill 完整上下文
        if self._active_skill_context:
            parts.append(f"\n{self._active_skill_context}")
        if self.tool_registry:
            parts.append(self.tool_registry.build_prompt_section())
        system_content = "\n\n".join(parts)
        messages = [{"role": "system", "content": system_content}]
        messages.extend(session.to_list())
        return messages
