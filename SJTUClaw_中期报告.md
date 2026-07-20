

<div style="text-align: center;">

# **SJTUClaw 中期报告**

**——基于大语言模型的智能编程助手框架**



<br>

## 一、项目概述

SJTUClaw 是一个基于 SJTU LLM API（OpenAI 兼容协议）的智能编程助手框架。项目采用 ReAct Agent Loop 架构，使大语言模型能够自主判断何时调用工具、激活技能、执行任务，直至完成用户目标。系统同时提供 CLI 和 Web 两种交互模式。

## 二、已实现功能

按开发推进顺序，当前已完成以下核心功能：

**Step 1 — 多模型接入。** 基于 OpenAI 兼容协议封装 LLM 客户端，通过类继承体系支持 DeepSeek V3.2、DeepSeek Reasoner、MiniMax-M2.7、Qwen3.6-27B 四种模型，可通过参数一键切换。

**Step 2 — ReAct Agent Loop。** 实现思考-行动-观察循环：模型输出 JSON 格式的 `tool_call`、`tool_calls` 或 `use_skill` 指令，runtime 解析后执行对应操作并将结果反馈给模型，循环直至模型输出 `final` 回复。

**Step 3 — 工具系统。** 内置 9 个工具：时间查询、目录浏览、文件读写（create/overwrite/edit）、持久化 Shell 会话与命令执行、工作区文件下载、DuckDuckGo 网络搜索、会话附件读取。工具通过自研的 `ToolDefinition` + `ToolRegistry` 注册，模型的工具调用协议以 JSON 形式嵌入 system prompt。

**Step 4 — 会话管理与 Compaction。** 支持多会话切换，每个会话独立 JSON 持久化。当消息数超过 20 条阈值时自动触发摘要压缩（保留最近 6 条），由 LLM 提取关键信息生成摘要，解决长对话的上下文窗口限制。

**Step 5 — 技能系统。** 已内置 4 个 Skill：课程报告生成（结构化六阶段流程，支持 MD/PDF/DOCX 导出）、PPT 生成（集成 ppt-master 的 SVG→PPTX 管线）、学术论文检索（基于 LangChain ArxivLoader）、示例 Skill。支持显式调用（`$skill-name`）和模型自主选择两种激活方式。

**Step 6 — 长期记忆与定时任务。** 长期记忆跨会话持久化，支持手动增删查。定时任务支持单次、间隔和每日三种模式，后台线程每 30 秒扫描执行。

**Step 7 — 双模式交互。** CLI 模式提供交互式对话和会话/记忆/技能管理命令；Web 模式提供基于多线程 HTTP 服务器的管理界面，包含聊天、技能管理、任务调度、工作区浏览、Shell 终端、附件管理六个功能面板。

**Step 8 — 安全机制。** 所有文件操作限定在用户设定的 workspace 沙箱内，拒绝路径逃逸。文件写入和 Shell 执行需经过审批流程：CLI 下交互式确认，Web 下通过审批卡片机制。

## 三、模块划分与核心数据结构

### 3.1 模块架构

项目采用分层模块化设计：

| 层级 | 模块 | 文件 |
|------|------|------|
| 入口层 | CLI / Web Gateway | `main.py` / `gateway.py` |
| 核心层 | Agent Runtime、Context Builder | `runtime.py` / `context.py` |
| 能力层 | LLM Client、Tool Registry、Skill Registry | `llm_client.py` / `tools/` / `skill_registry.py` |
| 数据层 | Session Store、Memory Store、Scheduler、Approval | `session.py` / `memory.py` / `scheduler.py` / `approval.py` |
| 安全层 | Workspace Manager | `workspace.py` |
| 配置层 | 环境配置、人格配置 | `config.py` / `config/` |

### 3.2 核心数据结构

**Session** — 会话对象，包含 `session_id`、`title`、消息列表（`List[Message]`）、摘要（`summary`）、技能使用记录（`skill_usages`）。消息以 `Message(role, content, timestamp)` 存储，通过 `add_skill_usage()` 记录每次技能调用。

**AgentRuntime** — 运行时核心，持有 `SessionStore`、`ContextBuilder`、`LLMClient`、`ToolRegistry`、`ApprovalStore`。其 `_agent_loop()` 方法通过 JSON 解析器区分 `tool_call`、`use_skill`、`final` 三种输出类型，驱动循环执行。

**ContextBuilder** — 上下文组装器，每次 LLM 请求前组装 system prompt，包含：系统指令 → 人格描述 → workspace 信息 → 会话摘要 → 长期记忆 → Skill 索引（轻量）→ 激活的 Skill 完整上下文 → 工具列表与调用协议。

**SkillRegistry** — 扫描 `skills/` 目录，维护 `SkillInfo(name, description, path, has_assets, has_references)` 列表，提供 `build_index()`（轻量索引）和 `load_full()`（完整加载含参考资料）两级加载。

**ScheduledTask** — 定时任务对象，包含 `task_id`、`content`、`schedule_type`（once/interval/daily）、`schedule_config`、`next_run`、`status`、`execution_history`。

## 四、尚未完成的部分与后续计划

当前项目在以下几个方面仍需完善：

**前端界面完善。** 当前 Web 前端为单文件 HTML（512 行），功能面板基本可用但交互体验较为基础。计划后续优化消息渲染、增加流式输出支持、完善附件预览和文件管理体验。

**Skill 生态扩展。** 目前仅内置 4 个 Skill，覆盖面有限。计划逐步加入更多实用 Skill，例如代码审查、数据可视化、自动化测试生成等，丰富 agent 的能力边界。

**飞书接入与远程控制。** 计划接入飞书开放平台，使用户可通过飞书 Bot 与 SJTUClaw 交互，支持远程触发任务、接收通知、审批危险操作，实现跨终端的智能助手体验。

**网络数据爬取能力。** 当前 `web_search` 工具仅基于 DuckDuckGo API 返回摘要信息，对需要深度爬取网页全文内容的场景支持不足。计划增强爬取模块，支持指定 URL 的内容提取、JavaScript 渲染页面抓取、结构化数据解析等能力。

<br>



*报告日期：2026 年 7 月*


