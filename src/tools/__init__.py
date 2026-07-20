"""
Tool System: Tool 定义、Tool Registry、Tool 执行。

Tool 是 runtime 暴露给模型的一组只读能力。
- ToolDefinition: 给模型看的 tool 说明（name, description, parameters）
- ToolRegistry: 注册、查找、执行 tool 的仓库
- 模型只能请求调用 tool，真正的执行由 runtime 完成
"""

import json
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class ToolDefinition:
    """Tool 的定义，用于告诉模型这个 tool 能做什么"""
    name: str                        # 唯一名称，如 "current_time"
    description: str                 # 能力说明，模型据此判断何时调用
    parameters: dict = field(default_factory=dict)  # JSON Schema 参数格式
    safety_level: str = "read_only"  # 本 Step 全部为 read_only


class ToolRegistry:
    """Tool 仓库：注册 tool，根据名称查找并执行。

    设计原则:
    - definition 给模型看
    - handler 由 runtime 执行
    - 模型不能直接执行 handler
    """

    def __init__(self):
        self._tools: dict[str, tuple[ToolDefinition, Callable]] = {}

    def register(self, definition: ToolDefinition, handler: Callable):
        """注册一个 tool"""
        self._tools[definition.name] = (definition, handler)

    def get_definitions(self) -> list[ToolDefinition]:
        """获取所有 tool 定义（用于告诉模型有哪些可用的 tool）"""
        return [d for d, _ in self._tools.values()]

    def get_definition(self, name: str) -> ToolDefinition | None:
        """根据名称获取单个 tool 定义"""
        entry = self._tools.get(name)
        return entry[0] if entry else None

    def execute(self, name: str, args: dict) -> str:
        """
        执行指定 tool，返回结果字符串。

        成功: 返回 handler 的执行结果
        失败: 返回错误信息（但不会抛出异常）
        """
        entry = self._tools.get(name)
        if not entry:
            return self._error(f"未知工具: {name}")

        definition, handler = entry

        # 校验参数（简单检查必填字段）
        required = definition.parameters.get("required", [])
        for key in required:
            if key not in args:
                return self._error(f"缺少必填参数: {key}")

        try:
            result = handler(args)
            return result
        except Exception as e:
            return self._error(f"工具执行失败: {e}")

    def _error(self, msg: str) -> str:
        """统一错误格式"""
        return f"[工具错误] {msg}"

    def build_prompt_section(self) -> str:
        """生成要放入 system message 的 tool 说明部分"""
        lines = ["\n[可用工具]"]
        for d, _ in self._tools.values():
            params_desc = json.dumps(d.parameters, ensure_ascii=False)
            lines.append(f"\n- {d.name}")
            lines.append(f"  描述: {d.description}")
            if params_desc and params_desc != "{}":
                lines.append(f"  参数: {params_desc}")

        lines.append("""
[工具调用协议]
当用户要求执行任何实际操作（创建文件、运行命令、搜索信息等）时，你必须调用工具，不能只用文字回复。只有在纯粹的知识问答、解释说明时才可以输出纯文本。

需要调用工具时，只输出 JSON（前后不要加其他文字）：

单个工具: {"type":"tool_call","tool":"工具名","args":{参数}}
多个工具: {"type":"tool_calls","calls":[{"tool":"t1","args":{...}},{"tool":"t2","args":{...}}]}

不需要工具时，直接输出正常回复文本。每次最多 5 个工具调用。""")
        return "\n".join(lines)