# SJTUClaw

基于 SJTU LLM API（OpenAI 兼容协议）的智能编程助手框架。支持 ReAct Agent Loop、工具调用、技能系统、会话管理、定时任务和 Web 交互界面。

## 功能概览

- **多模型支持** — DeepSeek / DeepSeek Reasoner / MiniMax / Qwen，一键切换
- **ReAct Agent Loop** — 模型自主判断何时调用工具，循环执行直到任务完成
- **7 个内置工具** — 文件读写、目录浏览、持久 Shell、下载链接、时间查询
- **Workspace 沙箱** — 所有操作限定在工作目录内，防路径逃逸
- **危险操作审批** — 文件写入和 Shell 执行需用户确认（CLI 交互式 / Web 审批卡片）
- **Skill 技能系统** — 可复用的任务说明和模板，支持显式调用和模型自主选择
- **会话管理** — 多会话切换、自动摘要压缩（compaction）
- **长期记忆** — 跨会话持久化记忆
- **定时任务** — 单次 / 间隔 / 每日执行
- **Web 管理界面** — 聊天面板、技能管理、任务调度、工作区浏览、Shell 终端
- **对话日志** — 自动保存 Markdown 格式日志

## 架构

```
用户输入（CLI / Web）
        │
        ▼
   AgentRuntime（ReAct Loop）
        │
   ┌────┼────────────┐
   ▼    ▼            ▼
Context  LLM Client  Tool Registry
Builder  (OpenAI)    ├─ current_time
  │                  ├─ list_dir
  ├─ System Prompt   ├─ read_file
  ├─ Soul (人格)     ├─ update_file  ⚠审批
  ├─ Skill Index     ├─ new_shell    ⚠审批
  ├─ Skill Context   ├─ run_command  ⚠审批
  ├─ Workspace       └─ create_download
  ├─ Memory
  ├─ Summary
  └─ Messages
        │
        ▼
   Session Store ─── Compaction
   Skill Registry ── skills/
   Approval Store ── 危险工具审批
   Scheduler ─────── 定时任务
```

## 快速开始

### 1. 环境准备

```bash
# 克隆项目
git clone <repo-url>
cd SJTUClaw

# 创建虚拟环境并安装依赖
python3 -m venv SJTUClaw
source SJTUClaw/bin/activate
pip install -r requirements.txt
```

### 2. 配置 API

编辑项目根目录的 `.env` 文件：

```env
LLM_API_KEY=你的API密钥
LLM_BASE_URL=https://models.sjtu.edu.cn/api/v1
LLM_MODEL=deepseek-chat
```

### 3. 启动

**CLI 交互模式：**

```bash
python3 -m src.main -d

# 指定模型
python3 -m src.main -d -m deepseek-reasoner

# 指定 workspace
python3 -m src.main -d -w /home/user/projects
```

**单次提问：**

```bash
python3 -m src.main -s "解释一下 ReAct Agent 的工作原理"
```

**Web 服务：**

```bash
python3 -m src.gateway -p 8765                     # 默认端口 8765
python3 -m src.gateway -p 3000 -m qwen3.6-27b     # 指定端口和模型
python3 -m src.gateway -w /home/user/projects      # 指定 workspace
```

浏览器打开 `http://localhost:8765`。

## CLI 命令

在 CLI 交互模式下可用：

| 命令 | 说明 |
|------|------|
| `/help` | 查看所有命令 |
| `/exit`, `/quit` | 退出 |
| `/session new [title]` | 创建新会话 |
| `/session list` | 列出所有会话 |
| `/session switch <id>` | 切换会话 |
| `/session delete <id>` | 删除会话 |
| `/memory add <内容>` | 添加长期记忆 |
| `/memory list` | 查看所有记忆 |
| `/memory delete <id>` | 删除记忆 |
| `/compact` | 手动触发会话摘要压缩 |
| `/skill list` | 查看可用 skill |
| `/skill show <name>` | 查看 skill 详细信息 |
| `/skill <name> <任务>` | 显式调用 skill |
| `/skill usage` | 查看 skill 使用记录 |
| `$<skill-name> <任务>` | 快捷调用 skill |

## Web 管理界面

Web 界面提供 6 个功能面板：

| 面板 | 功能 |
|------|------|
| **Chat** | 聊天面板，支持消息发送、文件上传、模型自动选择 skill |
| **Skills** | 查看可用 skill 列表，点击查看详情，输入任务一键调用 |
| **Tasks** | 创建定时任务（单次 / 间隔 / 每天），查看执行历史 |
| **Workspace** | 设置工作目录，浏览文件列表 |
| **Shell** | 持久 Shell 终端，在 workspace 内执行命令 |
| **Downloads** | 管理 workspace 内生成文件的下载链接 |

## 技能系统（Skills）

Skill 是一组可复用的任务说明、代码模板和参考资料。每个 skill 是一个独立目录：

```
skills/<skill-name>/
├── SKILL.md          # 必需：skill 名称 + 描述 + 指令
├── assets/           # 可选：模板文件
└── references/       # 可选：检查清单、参考资料
```

### 调用方式

1. **显式调用** — `$skill-name 任务` 或 `/skill skill-name 任务`
2. **自动选择** — 模型看到 skill 索引后自主判断是否需要，输出 `use_skill` JSON 激活

每次 skill 使用都会记录到 session（名称、来源、任务、时间）。

### 已内置 Skills

| Skill | 说明 |
|-------|------|
| `course-report` | 课程报告生成（小论文 / 学习总结 / 实验报告），支持 Markdown + PDF/DOCX 导出 |
| `ppt-master` | PowerPoint 生成，基于 [hugohe3/ppt-master](https://github.com/hugohe3/ppt-master) 的 SVG→PPTX 管线 |
| `arxiv-research` | 学术论文检索，基于 LangChain ArxivLoader 搜索/加载/综述 arXiv 论文 |
| `example-skill` | 演示用，展示 skill 系统的基本格式 |

### 添加自定义 Skill

1. 在 `skills/` 下创建 `your-skill/SKILL.md`
2. 写清楚 description（模型据此判断何时使用）和 instructions（详细步骤）
3. 可选添加 `assets/` 模板和 `references/` 参考资料
4. 重启服务即可被识别

## 内置工具（Tools）

| 工具 | 功能 | 审批 |
|------|------|:----:|
| `current_time` | 获取当前日期时间 | |
| `list_dir` | 列出目录内容（≤200 项） | |
| `read_file` | 读取文本文件（≤5000 字符） | |
| `update_file` | 创建/覆盖/编辑文件 | ⚠ |
| `new_shell` | 启动持久 Bash 会话 | ⚠ |
| `run_command` | 在持久 Shell 中执行命令 | ⚠ |
| `create_download` | 为 workspace 文件创建下载链接 | |

⚠ 标记的工具需经过审批流程（CLI 下交互式确认，Web 下审批卡片）。

## 项目结构

```
SJTUClaw/
├── .env                        # API 配置（密钥、地址、模型）
├── requirements.txt            # Python 依赖清单
├── README.md                   # 本文件
├── config/
│   ├── system.json             # 系统提示词
│   └── soul.json               # 人格描述
├── skills/                     # Skill 目录
│   ├── course-report/          # 课程报告 skill
│   ├── ppt-master/             # PPT 生成 skill
│   ├── arxiv-research/         # 论文检索 skill
│   └── example-skill/          # 示例 skill
├── src/
│   ├── main.py                 # CLI 入口
│   ├── gateway.py              # HTTP 服务入口
│   ├── runtime.py              # ReAct Agent Loop
│   ├── config.py               # 配置加载
│   ├── llm_client.py           # LLM 客户端（OpenAI 兼容）
│   ├── context.py              # 上下文构建器
│   ├── session.py              # 会话存储与 Compaction
│   ├── memory.py               # 长期记忆
│   ├── workspace.py            # Workspace 沙箱管理
│   ├── approval.py             # 审批流程
│   ├── scheduler.py            # 定时任务
│   ├── skill_registry.py       # Skill 注册中心
│   └── tools/                  # 内置工具
│       ├── current_time.py
│       ├── list_dir.py
│       ├── read_file.py
│       ├── update_file.py
│       ├── shell.py
│       └── download.py
├── data/                       # 持久化数据
│   ├── sessions/               # 会话文件
│   ├── memory.json             # 长期记忆
│   ├── scheduler.json          # 定时任务
│   └── workspace.json          # Workspace 配置
├── logs/                       # 对话日志 (*.md)
└── web/
    └── index.html              # Web 管理界面
```

## 支持的模型

| 模型 ID | 说明 |
|---------|------|
| `deepseek-chat` | DeepSeek V3.2（常规） |
| `deepseek-reasoner` | DeepSeek V3.2（思考） |
| `minimax-m2.7` | MiniMax-M2.7 |
| `qwen3.6-27b` | Qwen3.6-27B |
| `claw` | Claw |

通过 `.env` 的 `LLM_MODEL` 设置默认模型，或启动时用 `-m` 参数覆盖。

## 开发

```bash
# 运行 CLI
python3 -m src.main -d

# 运行 Web 服务（开发模式）
python3 -m src.gateway -p 8765

# 添加新工具
# 1. 在 src/tools/ 下创建 handler 函数
# 2. 在 src/main.py 的 create_tool_registry() 中注册
# 3. 如需要审批，将工具名加入 src/approval.py 的 DANGEROUS_TOOLS

# 添加新 Skill
# 1. 在 skills/ 下创建目录和 SKILL.md
# 2. 重启服务即可
```

## License

MIT
