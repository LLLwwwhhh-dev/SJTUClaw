"""Skill Registry: 扫描 skills/ 目录，管理可用 skill 列表。

职责:
- 扫描 skills/ 目录，识别每个 skill 的 SKILL.md
- 维护可用 skill 列表（名称 + 描述）
- 生成轻量 skill 索引供 context builder 使用
- 按名称加载完整 skill 内容（指令 + 参考资料）
- 不负责执行任务，只提供 skill 信息和内容
"""

import os
from dataclasses import dataclass
from typing import Optional


@dataclass
class SkillInfo:
    """Skill 基本信息（轻量，放入索引）。"""
    name: str
    description: str
    path: str
    has_assets: bool = False
    has_references: bool = False


class SkillRegistry:
    """Skill 注册中心。

    扫描 skills/ 目录，维护可用 skill 列表。
    不负责执行任务 —— 真正的执行由 AgentRuntime 完成。
    """

    def __init__(self, skills_dir: str):
        self._skills_dir = skills_dir
        self._skills: dict[str, SkillInfo] = {}
        self._scan()

    # ── 扫描 ──────────────────────────────────────────────

    def _scan(self):
        """扫描 skills/ 目录，加载所有 SKILL.md。"""
        if not os.path.isdir(self._skills_dir):
            return
        for entry in sorted(os.listdir(self._skills_dir)):
            skill_dir = os.path.join(self._skills_dir, entry)
            if not os.path.isdir(skill_dir):
                continue
            skill_md = os.path.join(skill_dir, "SKILL.md")
            if not os.path.isfile(skill_md):
                continue
            info = self._parse_skill_info(entry, skill_dir, skill_md)
            if info:
                self._skills[info.name] = info

    def _parse_skill_info(
        self, dir_name: str, skill_dir: str, skill_md_path: str
    ) -> Optional[SkillInfo]:
        """解析 SKILL.md，提取 name 和 description。"""
        try:
            with open(skill_md_path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception:
            return None

        desc = self._extract_description(content)
        if not desc:
            return None

        return SkillInfo(
            name=dir_name,
            description=desc,
            path=skill_dir,
            has_assets=os.path.isdir(os.path.join(skill_dir, "assets")),
            has_references=os.path.isdir(os.path.join(skill_dir, "references")),
        )

    def _extract_description(self, content: str) -> str:
        """从 SKILL.md 提取描述文本。

        取标题后的第一段有效文字（跳过 # 开头行，取到空行为止）。
        """
        lines = content.strip().split("\n")
        desc_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                if desc_lines:
                    break
                continue
            if stripped.startswith("#"):
                if desc_lines:
                    break
                continue
            desc_lines.append(stripped)
            if len(" ".join(desc_lines)) > 200:
                break
        return " ".join(desc_lines)[:300] if desc_lines else ""

    # ── 查询 ──────────────────────────────────────────────

    def list_all(self) -> list[SkillInfo]:
        """返回所有可用 skill。"""
        return list(self._skills.values())

    def get(self, name: str) -> Optional[SkillInfo]:
        """按名称查找 skill。"""
        return self._skills.get(name)

    # ── 索引 ──────────────────────────────────────────────

    def build_index(self) -> str:
        """生成轻量 skill 索引文本。

        只包含 name 和 description，供 context builder 放入系统提示。
        模型据此判断是否需要使用某个 skill。
        """
        skills = self.list_all()
        if not skills:
            return ""

        lines = ["\n[可用 Skills]"]
        for s in skills:
            extras = []
            if s.has_assets:
                extras.append("含模板")
            if s.has_references:
                extras.append("含参考资料")
            tag = f" ({', '.join(extras)})" if extras else ""
            lines.append(f"- {s.name}: {s.description}{tag}")

        lines.append("")
        lines.append(
            '如需使用 skill，输出 JSON：'
            '{"type":"use_skill","skill":"skill-name","reason":"为什么需要这个 skill"}'
        )
        return "\n".join(lines)

    # ── 加载 ──────────────────────────────────────────────

    def load_full(self, name: str) -> Optional[str]:
        """加载 skill 的完整内容（SKILL.md + 参考资料）。

        仅在 skill 被选中后调用，避免每次请求都加载全部内容。
        """
        info = self.get(name)
        if not info:
            return None

        skill_md = os.path.join(info.path, "SKILL.md")
        try:
            with open(skill_md, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception:
            return None

        parts = [content]

        # 加载参考资料
        refs_dir = os.path.join(info.path, "references")
        if os.path.isdir(refs_dir):
            for ref_file in sorted(os.listdir(refs_dir)):
                ref_path = os.path.join(refs_dir, ref_file)
                try:
                    with open(ref_path, "r", encoding="utf-8") as f:
                        parts.append(f"\n## 参考资料: {ref_file}\n\n{f.read()}")
                except Exception:
                    pass

        return "\n".join(parts)

    def build_skill_context(
        self, name: str, source: str, reason: str = "",
        workspace_path: str = ""
    ) -> Optional[str]:
        """构建 skill 完整上下文文本。

        包含：skill 名称、描述、适用场景、指令、参考资料。
        调用来源：explicit 或 auto。
        供 context builder 注入当轮 agent loop。
        """
        info = self.get(name)
        if not info:
            return None

        full = self.load_full(name)
        if not full:
            return None

        lines = [
            f"[当前激活 Skill: {info.name}]",
            f"描述: {info.description}",
            f"调用来源: {source}",
        ]
        if reason:
            lines.append(f"选择原因: {reason}")
        lines.append("")
        lines.append(full)

        result = "\n".join(lines)
        # 解析 {workspace} 模板变量
        if workspace_path:
            result = result.replace("{workspace}", workspace_path)
        return result
