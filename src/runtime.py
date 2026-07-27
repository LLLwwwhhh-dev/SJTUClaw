"""Agent 运行时: 核心 agent loop (ReAct)。支持审批流程和 Skill 调用。"""
import json, re
from typing import Generator
from datetime import datetime

from src.session import SessionStore, COMPACTION_THRESHOLD
from src.tools.shell import set_progress_cb, clear_progress_cb
from src.context import ContextBuilder
from src.llm_client import LLMBase
from src.memory import MemoryStore
from src.approval import ApprovalStore, DANGEROUS_TOOLS

class AgentRuntime:
    def __init__(self, session_store, context_builder, llm_client, memory_store, tool_registry=None, mode="gateway"):
        self.session_store = session_store
        self.context_builder = context_builder
        self.llm_client = llm_client
        self.memory_store = memory_store
        self.tool_registry = tool_registry
        self.mode = mode
        self.debug = True  # "cli" or "gateway"
        self.approval_store = ApprovalStore()
        # Gateway 模式下存储 continuation
        self._continuations: dict[str, tuple] = {}
        # 记录本轮用户原始输入（供 skill usage 记录）
        self._current_user_input: str = ""
        self._denied_this_round: set = set()  # 本轮 agent loop 中已拒绝的工具

    def handle_message(self, u):
        self._current_user_input = u
        if self._is_command(u): return self._handle_command(u)
        return self._agent_loop(u)

    def handle_message_stream(self, u, on_progress=None):
        """流式版本：yield SSE 事件 dict。
        on_progress(tool_name, status, detail) 用于工具执行进度回调。
        """
        self._current_user_input = u
        if self._is_command(u):
            result = self._handle_command(u)
            yield {"type": "final", "content": result}
            return
        yield from self._agent_loop_stream(u, on_progress=on_progress)

    # ── 显式 skill 调用检测 ─────────────────────────────────

    def _detect_explicit_skill(self, text: str) -> tuple[str | None, str]:
        """检测显式 skill 调用。返回 (skill_name, remaining_input)。

        支持格式:
          $skill-name 用户任务
          /skill skill-name 用户任务
        """
        t = text.strip()
        registry = self.context_builder.skill_registry
        if not registry:
            return None, ""

        # $skill-name 格式
        if t.startswith("$"):
            parts = t[1:].split(None, 1)
            skill_name = parts[0]
            remaining = parts[1] if len(parts) > 1 else ""
            if registry.get(skill_name):
                return skill_name, remaining

        # /skill skill-name 格式
        if t.startswith("/skill "):
            parts = t[7:].split(None, 1)
            skill_name = parts[0]
            remaining = parts[1] if len(parts) > 1 else ""
            if registry.get(skill_name):
                return skill_name, remaining

        return None, ""

    # ── Agent Loop ─────────────────────────────────────────

    def _agent_loop(self, user_input, resume_approval=None):
        """原始版本，保持兼容。内部调用流式版本收集结果。"""
        result = None
        for event in self._agent_loop_stream(user_input, resume_approval=resume_approval):
            if event["type"] == "final":
                result = event["content"]
            elif event["type"] == "approval_required":
                return event["data"]  # 保持原有行为：直接返回 JSON
        return result or ""

    def _agent_loop_stream(self, user_input, resume_approval=None, on_progress=None):
        """流式 Agent Loop：yield 事件 dict。
        事件类型: token（LLM 输出的 token 片段）、tool_start、tool_end、final、approval_required、error
        """
        session = self._ensure_active_session()
        self._denied_this_round.clear()
        if resume_approval:
            for event in self._resume_from_approval_stream(session, resume_approval, on_progress):
                yield event
            return

        # 检测显式 skill 调用
        skill_name, actual_input = self._detect_explicit_skill(user_input)
        display_input = actual_input if actual_input else user_input

        if skill_name:
            # 显式调用：立即激活 skill
            ok = self.context_builder.activate_skill(skill_name, "explicit")
            if ok:
                session.add("user", display_input)
                notify = (f"[Skill] 显式激活: {skill_name}\n"
                          f"来源: explicit\n任务: {display_input}")
                session.add("tool", notify)
                session.add_skill_usage({
                    "skill_name": skill_name,
                    "source": "explicit",
                    "user_task": display_input,
                    "used_at": datetime.now().isoformat(),
                })
                self.session_store._save(session)
            else:
                session.add("user", user_input)
                self.session_store._save(session)
        else:
            session.add("user", user_input)
            self.session_store._save(session)

        # 核心循环（最多 10 轮，防止无限循环）
        max_loops = 10
        loop_count = 0
        while loop_count < max_loops:
            loop_count += 1
            messages = self.context_builder.build(session)
            try:
                gen = self.llm_client.chat_stream_collect(messages)
                content_parts = []
                for token in gen:
                    content_parts.append(token)
                    yield {"type": "token", "content": token}
                content = "".join(content_parts)
            except Exception as e:
                error = f"[调用失败] {e}"
                session.add("assistant", error)
                self.session_store._save(session)
                yield {"type": "error", "content": error}
                return

            parsed = self._parse_output(content)

            # ── use_skill: 模型自主选择 skill ──
            if parsed["type"] == "use_skill":
                skill_name = parsed["skill"]
                reason = parsed.get("reason", "")
                ok = self.context_builder.activate_skill(skill_name, "auto", reason)
                if ok:
                    notify = (f"[Skill] 自动激活: {skill_name}\n"
                              f"来源: auto\n原因: {reason}")
                    session.add("tool", notify)
                    session.add_skill_usage({
                        "skill_name": skill_name,
                        "source": "auto",
                        "auto_reason": reason,
                        "user_task": self._current_user_input,
                        "used_at": datetime.now().isoformat(),
                    })
                    self.session_store._save(session)
                else:
                    session.add("tool", f"[Skill] 自动激活失败: 未找到 skill '{skill_name}'")
                    self.session_store._save(session)
                continue  # 带着 skill 上下文重新进入循环

            # ── final ──
            if parsed["type"] == "final":
                if self.debug:
                    print(f"[agent] final, content length: {len(content) if content else 0}")
                full = content
                session.add("assistant", full)
                self.session_store._save(session)
                cr = self._auto_compact(session)
                if cr:
                    full += "\n" + cr
                yield {"type": "final", "content": full}
                return

            # ── tool_call ──
            if parsed["type"] == "tool_call":
                tool_name = parsed["tool"]
                if self.debug:
                    print(f"[agent] tool_call: {tool_name}, args keys: {list(parsed.get('args',{}).keys())}")
                if on_progress:
                    on_progress(tool_name, "start", str(parsed.get("args", {})))
                    set_progress_cb(lambda tn, st, dt: on_progress(tn, st, dt))
                yield {"type": "tool_start", "tool": tool_name, "args": parsed.get("args", {})}
                session.add("assistant", content)
                result = self._maybe_approve_and_execute(
                    tool_name, parsed.get("args", {}), session
                )
                if isinstance(result, dict) and result.get("approval_required"):
                    self._continuations[session.session_id] = (user_input,)
                    yield {"type": "approval_required", "data": json.dumps(result, ensure_ascii=False)}
                    return
                session.add("tool", result)
                if on_progress:
                    on_progress(tool_name, "end", result[:200] if len(result) > 200 else result)
                yield {"type": "tool_end", "tool": tool_name, "result_preview": (result[:200] if len(result) > 200 else result)}

            # ── tool_calls ──
            elif parsed["type"] == "tool_calls":
                session.add("assistant", content)
                for call in parsed.get("calls", [])[:5]:
                    result = self._maybe_approve_and_execute(
                        call["tool"], call.get("args", {}), session
                    )
                    if isinstance(result, dict) and result.get("approval_required"):
                        self._continuations[session.session_id] = (user_input,)
                        yield {"type": "approval_required", "data": json.dumps(result, ensure_ascii=False)}
                        return
                    session.add("tool", result)

            self.session_store._save(session)

        # 循环耗尽，强制结束
        session.add("assistant", "[系统] 处理步骤过多，已自动终止。请重新描述你的需求。")
        self.session_store._save(session)
        yield {"type": "final", "content": "[系统] 处理步骤过多，已自动终止。请重新描述你的需求。"}
        return

    def _maybe_approve_and_execute(self, tool_name, tool_args, session):
        if tool_name in DANGEROUS_TOOLS and tool_name in self._denied_this_round:
            return f"[已拒绝] 本轮已拒绝过 {tool_name}，不再重复请求审批"
        if tool_name in DANGEROUS_TOOLS:
            if self.mode == "cli":
                print(f"\n[审批] tool: {tool_name}, args: {tool_args}")
                c = input("批准? [y/N]: ").strip().lower()
                if c == 'y':
                    if self.tool_registry:
                        result = self.tool_registry.execute(tool_name, tool_args)
                        clear_progress_cb()
                        return f"[已批准] [{tool_name}]: {result}"
                    return f"[已批准] [{tool_name}]: [无 registry]"
                return f"[已拒绝] 用户拒绝了 {tool_name}"
            elif self.mode == "gateway":
                aid = self.approval_store.create(tool_name, tool_args, session.session_id)
                return {"approval_required": True, "approval_id": aid, "tool": tool_name, "args": tool_args, "session_id": session.session_id}
        if self.tool_registry:
            result = self.tool_registry.execute(tool_name, tool_args)
            clear_progress_cb()
            return f"[{tool_name}]: {result}"
        return f"[{tool_name}]: [无 registry]"

    def _resume_from_approval(self, session, resume_approval):
        """原始版本，保持兼容。"""
        result = None
        for event in self._resume_from_approval_stream(session, resume_approval):
            if event["type"] == "final":
                result = event["content"]
        return result or "[错误]"

    def _resume_from_approval_stream(self, session, resume_approval, on_progress=None):
        aid = resume_approval.get("approval_id", "")
        approved = resume_approval.get("approved", False)
        reason = resume_approval.get("reason", "")
        a = self.approval_store.get(aid)
        if not a or a.status != "pending":
            yield {"type": "error", "content": "审批不存在或已处理"}
            return
        if approved:
            self.approval_store.approve(aid)
            if on_progress:
                set_progress_cb(lambda tn, st, dt: on_progress(tn, st, dt))
            if self.tool_registry:
                result = self.tool_registry.execute(a.tool_name, a.tool_args)
                clear_progress_cb()
            else:
                result = "[无 registry]"
            session.add("tool", f"[已批准] [{a.tool_name}]: {result}")
        else:
            self.approval_store.deny(aid, reason)
            self._denied_this_round.add(a.tool_name)
            session.add("tool", f"[已拒绝] 用户拒绝了 {a.tool_name}" + (f": {reason}" if reason else ""))
        self.session_store._save(session)
        max_loops = 10
        loop_count = 0
        while loop_count < max_loops:
            loop_count += 1
            messages = self.context_builder.build(session)
            try:
                gen = self.llm_client.chat_stream_collect(messages)
                content_parts = []
                for token in gen:
                    content_parts.append(token)
                    yield {"type": "token", "content": token}
                content = "".join(content_parts)
            except Exception as e:
                error = f"[调用失败] {e}"
                session.add("assistant", error); self.session_store._save(session); yield {"type": "error", "content": error}; return
            parsed = self._parse_output(content)

            if parsed["type"] == "use_skill":
                skill_name = parsed["skill"]
                reason2 = parsed.get("reason", "")
                ok = self.context_builder.activate_skill(skill_name, "auto", reason2)
                if ok:
                    session.add("tool", f"[Skill] 自动激活: {skill_name}\n原因: {reason2}")
                    session.add_skill_usage({
                        "skill_name": skill_name, "source": "auto",
                        "auto_reason": reason2, "user_task": self._current_user_input,
                        "used_at": datetime.now().isoformat(),
                    })
                else:
                    session.add("tool", f"[Skill] 自动激活失败: 未找到 '{skill_name}'")
                self.session_store._save(session)
                continue

            if parsed["type"] == "final":
                session.add("assistant", content); self.session_store._save(session)
                cr = self._auto_compact(session)
                full = content + ("\n" + cr if cr else "")
                yield {"type": "final", "content": full}
                return
            if parsed["type"] == "tool_call":
                tn = parsed["tool"]
                if on_progress:
                    on_progress(tn, "start", str(parsed.get("args", {})))
                    set_progress_cb(lambda tn, st, dt: on_progress(tn, st, dt))
                yield {"type": "tool_start", "tool": tn, "args": parsed.get("args", {})}
                result = self._maybe_approve_and_execute(tn, parsed.get("args",{}), session)
                if isinstance(result, dict) and result.get("approval_required"):
                    yield {"type": "approval_required", "data": json.dumps(result, ensure_ascii=False)}
                    return
                session.add("tool", result)
                if on_progress:
                    on_progress(tn, "end", result[:200] if len(result) > 200 else result)
                yield {"type": "tool_end", "tool": tn, "result_preview": (result[:200] if len(result) > 200 else result)}
            elif parsed["type"] == "tool_calls":
                for call in parsed.get("calls",[])[:5]:
                    tn = call["tool"]
                    if on_progress:
                        on_progress(tn, "start", str(call.get("args", {})))
                    set_progress_cb(lambda tn, st, dt: on_progress(tn, st, dt))
                    yield {"type": "tool_start", "tool": tn, "args": call.get("args", {})}
                    result = self._maybe_approve_and_execute(tn, call.get("args",{}), session)
                    if isinstance(result, dict) and result.get("approval_required"):
                        yield {"type": "approval_required", "data": json.dumps(result, ensure_ascii=False)}
                        return
                    session.add("tool", result)
                    if on_progress:
                        on_progress(tn, "end", result[:200] if len(result) > 200 else result)
                    yield {"type": "tool_end", "tool": tn, "result_preview": (result[:200] if len(result) > 200 else result)}
            self.session_store._save(session)


        # 循环耗尽，强制结束
        session.add("assistant", "[系统] 处理步骤过多，已自动终止。请重新描述你的需求。")
        self.session_store._save(session)
        yield {"type": "final", "content": "[系统] 处理步骤过多，已自动终止。请重新描述你的需求。"}
        return

    def _parse_output(self, content):
        if not content or not content.strip(): return {"type":"final","content":content or ""}
        text = content

        # 尝试从 <function_call>...</function_call> 中提取 JSON
        fc_start = text.find("<function_call>")
        fc_end = text.find("</function_call>")
        if fc_start >= 0 and fc_end > fc_start:
            json_str = text[fc_start + len("<function_call>"):fc_end].strip()
            try:
                obj = json.loads(json_str)
                if "type" in obj:
                    return obj
            except:
                pass

        # 尝试直接解析纯 JSON
        try:
            obj = json.loads(text.strip())
            if "type" in obj:
                return obj
        except:
            pass

        # 扫描找 {"type": "tool_call" ...} 模式（处理花括号内嵌代码的情况）
        import re
        m = re.search(r'\{"type"\s*:\s*"(tool_call|tool_calls|use_skill)"', text)
        if m:
            start = m.start()
            # 从 start 往前找到最近的完整 JSON 对象开始
            # 简单策略：从 start 开始，找匹配的闭合花括号
            d = 0
            brace_start = text.rfind('{', 0, start + 1)
            if brace_start >= 0:
                for j in range(brace_start, len(text)):
                    if text[j] == '{': d += 1
                    elif text[j] == '}': d -= 1
                    if d == 0:
                        try:
                            obj = json.loads(text[brace_start:j+1])
                            if "type" in obj and obj["type"] in ("tool_call","tool_calls","final","use_skill"):
                                return obj
                        except:
                            pass
                        break

        return {"type":"final","content":content}

    def _auto_compact(self, session):
        if session.message_count <= COMPACTION_THRESHOLD: return ""
        ok, msg = self.compact_session(session); return msg if ok else ""

    def compact_session(self, session):
        from src.session import KEEP_RECENT
        if session.message_count <= COMPACTION_THRESHOLD: return False, ""
        old_count = session.message_count - KEEP_RECENT
        old = session.messages[:-KEEP_RECENT] if KEEP_RECENT > 0 else []
        if not old: return False, ""
        old_text = "\n".join(f"[{m.role}] {m.content}" for m in old)
        existing = f"\n已有摘要：\n{session.summary}" if session.summary else ""
        prompt = f"""摘要生成器。保留: 任务、要求、未解决问题、重要事实。删除: 寒暄、重复。{existing}\n对话:\n{old_text}\n摘要:"""
        try: summary = self.llm_client.chat([{"role":"user","content":prompt}])
        except Exception as e: return False, f"[compaction 失败] {e}"
        if not summary or not summary.strip(): return False, "[空摘要]"
        session.summary = summary.strip()
        session.messages = session.messages[-KEEP_RECENT:] if KEEP_RECENT > 0 else []
        session.updated_at = datetime.now().isoformat()
        try: self.session_store._save(session)
        except: return False, "[保存失败]"
        return True, f"Compacted {session.session_id}. Old: {old_count}, Recent: {session.message_count}\nSummary:\n{session.summary}"

    def _ensure_active_session(self):
        s = self.session_store.get_active(); return s if s else self.session_store.create()
    def _is_command(self, u): return u.strip().startswith("/")
    def _handle_command(self, u):
        p = u.strip().split(maxsplit=2)
        c = p[0].lower(); a1 = p[1] if len(p)>1 else ""
        if c in ("/exit","/quit"): return "EXIT"
        if c in ("/help","/?"): return "/exit /session new|list|switch|delete /memory add|list|delete /skill list|name /compact"
        if c == "/session": return self._session_cmd(a1, p[2] if len(p)>2 else "")
        if c == "/memory": return self._memory_cmd(a1, p[2] if len(p)>2 else "")
        if c == "/skill": return self._skill_cmd(a1, p[2] if len(p)>2 else "")
        if c == "/compact":
            s = self.session_store.get_active()
            if not s: return "[无会话]"
            return self.compact_session(s)[1]
        # 检查是否是显式 skill 调用 (/skill-name ...)
        if c.startswith("/skill-") or (len(c) > 1 and self.context_builder.skill_registry and self.context_builder.skill_registry.get(c[1:])):
            skill_name = c[1:]
            remaining = a1 + (" " + p[2] if len(p) > 2 else "")
            if self.context_builder.skill_registry.get(skill_name):
                self.context_builder.activate_skill(skill_name, "explicit")
                session = self._ensure_active_session()
                session.add_skill_usage({
                    "skill_name": skill_name, "source": "explicit",
                    "user_task": remaining if remaining else u,
                    "used_at": datetime.now().isoformat(),
                })
                return f"[Skill] 已激活: {skill_name}\n提示: 当前 session 已加载 {skill_name} 的完整指令。"
        return f"[? {c}]"
    def _skill_cmd(self, a, arg):
        """处理 /skill 命令。"""
        registry = self.context_builder.skill_registry
        if not registry:
            return "[Skill] skill 系统未配置（skills/ 目录不存在或为空）"

        if a == "list":
            skills = registry.list_all()
            if not skills:
                return "[Skill] 无可用 skill"
            lines = ["[可用 Skills]"]
            for s in skills:
                extras = []
                if s.has_assets: extras.append("含模板")
                if s.has_references: extras.append("含参考资料")
                tag = f" ({', '.join(extras)})" if extras else ""
                lines.append(f"  {s.name}: {s.description}{tag}")
            return "\n".join(lines)


        if a == "show" and arg:
            # /skill show <name> → 查看 skill 详细信息
            info = registry.get(arg)
            if not info:
                return f"[Skill] 未找到: {arg}"
            full = registry.load_full(arg)
            parts = [f"[Skill: {info.name}]", f"描述: {info.description}"]
            if info.has_assets:
                parts.append("资源: 含模板")
            if info.has_references:
                parts.append("资源: 含参考资料")
            parts.append(f"\n{full}")
            return "\n".join(parts)

        if a == "usage":
            # /skill usage → 查看当前 session 的 skill 使用记录
            session = self._ensure_active_session()
            if not session or not session.skill_usages:
                return "[Skill] 当前 session 无 skill 使用记录"
            lines = ["[Skill 使用记录]"]
            for i, u in enumerate(session.skill_usages, 1):
                src_label = "显式调用" if u.get("source") == "explicit" else "自动选择"
                lines.append(f"  {i}. [{src_label}] {u.get("skill_name","?")}")
                lines.append(f"     任务: {u.get("user_task","?")[:80]}")
                lines.append(f"     时间: {u.get("used_at","?")[:19]}")
                if u.get("auto_reason"):
                    lines.append(f"     原因: {u["auto_reason"][:120]}")
            return "\n".join(lines)

        if a and not arg:
            # /skill skill-name → 显示详情
            info = registry.get(a)
            if not info:
                return f"[Skill] 未找到: {a}"
            full = registry.load_full(a)
            return f"[Skill: {info.name}]\n描述: {info.description}\n\n{full}"

        if a and arg:
            # /skill skill-name 用户任务 → 显式调用
            info = registry.get(a)
            if not info:
                return f"[Skill] 未找到: {a}"
            ok = self.context_builder.activate_skill(a, "explicit")
            if not ok:
                return f"[Skill] 加载失败: {a}"
            session = self._ensure_active_session()
            session.add_skill_usage({
                "skill_name": a, "source": "explicit",
                "user_task": arg, "used_at": datetime.now().isoformat(),
            })
            self.session_store._save(session)
            # 继续走 agent loop
            return self._agent_loop(arg)

        return "[/skill list | /skill <name> | /skill <name> <任务>]"
    def _session_cmd(self, a, arg):
        if a == "new": s = self.session_store.create(title=arg or "new"); return f"Created: {s.session_id}"
        if a == "list":
            ss = self.session_store.list_all()
            return "\n".join(["Sessions:"] + [f"{'*' if s.session_id==self.session_store.active_id else ' '} {s.session_id} {s.title}" for s in ss]) if ss else "No sessions"
        if a == "switch" and arg:
            try: self.session_store.switch(self._resolve_id(arg)); return f"Switched: {arg}"
            except ValueError as e: return f"[{e}]"
        if a == "delete" and arg:
            try: self.session_store.delete(self._resolve_id(arg)); return f"Deleted"
            except ValueError as e: return f"[{e}]"
        return "[/session new|list|switch|delete]"
    def _memory_cmd(self, a, arg):
        if a == "add" and arg: m = self.memory_store.add(arg); return f"[mem] {m.memory_id}: {m.content}"
        if a == "list":
            items = self.memory_store.list_all()
            return "\n".join(["[mem]"]+[f"  {m.memory_id} {m.created_at[:10]} {m.content}" for m in items]) if items else "[no mem]"
        if a == "delete" and arg:
            try: self.memory_store.delete(arg); return f"[deleted] {arg}"
            except ValueError as e: return f"[{e}]"
        return "[/memory add|list|delete]"
    def _resolve_id(self, arg):
        try:
            s = self.session_store.get_by_index(int(arg))
            if s: return s.session_id
        except: pass
        return arg if arg in self.session_store._sessions else (_ for _ in ()).throw(ValueError(f"未找到: {arg}"))
