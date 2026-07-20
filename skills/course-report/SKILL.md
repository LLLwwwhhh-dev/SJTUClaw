# Course Report

此 skill 用于生成大学课程报告草稿。当用户需要撰写课程小论文、课程学习总结、课程实验报告时，claw 应自动选择此 skill 来获取结构化写作指导和报告模板。

适用场景：
- 用户说"帮我写一篇XXX课程论文"
- 用户说"生成一份实验报告"
- 用户说"整理一下这门课的学习总结"
- 用户给出课程要求、主题、字数、参考材料，要求输出结构化草稿

## Instructions

### 第一阶段：信息收集

在开始写作之前，claw 必须先收集以下信息。如果用户没有提供，主动询问：

1. **报告类型**：课程小论文 / 学习总结 / 实验报告 — 这三种的结构差异很大
2. **课程名称**：用于封面和页眉
3. **主题/标题**：报告的核心题目
4. **字数要求**：如 2000 字、3000-5000 字
5. **参考材料**：用户提供的文本、网址、文件路径
6. **保存路径**：workspace 内的目标路径（如 `reports/XXX课程报告.md`）
7. **附加要求**：是否包含摘要、关键词、目录、参考文献格式等

如果用户一次性给出了足够的信息就直接进入下一阶段，不要反复确认已明确的内容。

### 第二阶段：参考资料处理

#### 用户提供的文本/文件
- 先通过 `read_file` 读取 workspace 内的文件
- 提取关键观点、数据、引用，在报告中标注来源

#### 用户提供的网址
- 使用 `new_shell` 启动 shell，然后通过 `run_command` 爬取网址内容：
  ```
  curl -sL --max-time 30 "https://example.com" | head -c 8000
  ```
- 如果 curl 不可用，尝试 `wget -qO- --timeout=30 "https://example.com" | head -c 8000`
- 将爬取到的文本保存在内存中（不需要写入文件），作为写作参考
- 如果爬取失败（超时、403、需要 JS 渲染），直接告知用户并跳过该网址，不编造内容
- 爬取内容超过 8000 字符时截断，优先保留正文段落

#### 参考资料整合原则
- 在报告末尾的"参考文献"章节列出所有引用的网址和文件
- 正文中引用他人观点或数据时标注来源
- 不要整段复制粘贴，用自己的语言归纳整合

### 第三阶段：报告结构生成

根据报告类型，使用以下结构。可以视主题调整章节数量。

#### 课程小论文结构
```
# 论文标题
## 摘要（150-300字）
## 关键词（3-5个）
## 1 引言
## 2 文献综述 / 背景分析
## 3 主体论述（2-4章，按逻辑递进）
## 4 结论
## 参考文献
```

#### 学习总结结构
```
# 课程名称 - 学习总结
## 1 课程概述
## 2 核心知识点梳理
## 3 重点难点分析
## 4 个人收获与思考
## 5 学习建议与展望
```

#### 实验报告结构
```
# 实验名称
## 1 实验目的
## 2 实验原理
## 3 实验设备与材料
## 4 实验步骤
## 5 实验数据与结果
## 6 分析与讨论
## 7 结论
```

### 第四阶段：草稿撰写

以下原则贯穿整个写作过程：

1. **学术风格**：语言正式但不空洞，避免口语化表达和情绪化形容词
2. **逻辑递进**：每章之间应有承接关系，不是孤立罗列
3. **数据支撑**：有具体数据或例子时不空谈
4. **适度引用**：引用参考资料时用自己的语言转述，不宜大段照搬
5. **字数控制**：在要求的字数范围内写作，各章节按重要性分配篇幅
6. **Markdown 格式**：使用 `#` `##` `###` 层级、列表、加粗、代码块等增强可读性
7. **占位符处理**：无法确定的内容用 `【待补充：XXX】` 标注，不要编造

章节内正文段落的写法：
- 每段 150-300 字，一个段落只讲一个观点
- 段落开头用主题句点明本段核心
- 段落主体用论证、举例、对比或引用支撑
- 段落结尾连接下一段或总结本段

### 第五阶段：输出与保存

#### Markdown 草稿生成
1. 完成全文后用 `update_file` 工具写入 workspace
2. 写入前确认保存路径，默认命名规则：`{课程名}_{报告类型}_{日期}.md`
3. 所有文件写入需经过已有的 approval 流程
4. 写入成功后向用户报告文件路径
5. 附上报告大纲和字数统计

#### PDF / 文档生成（可选）

生成优先级：weasyprint → pandoc → 仅 Markdown。

**方式一：weasyprint（推荐，纯 Python）**
```
python3 -c "
import markdown, weasyprint
md = open('报告.md', 'r', encoding='utf-8').read()
html = f'<html><head><meta charset="utf-8"><style>body{{font-family:SimSun,serif;max-width:800px;margin:40px auto;line-height:1.8;font-size:12pt}}h1{{font-size:18pt}}h2{{font-size:15pt}}pre{{background:#f5f5f5;padding:12px}}table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:6px}}</style></head><body>{markdown.markdown(md, extensions=["tables","fenced_code","codehilite"])}</body></html>'
weasyprint.HTML(string=html).write_pdf('报告.pdf')
print('PDF generated: 报告.pdf')
"
```

**方式二：pandoc（需要系统安装）**
```
pandoc 报告.md -o 报告.pdf --pdf-engine=xelatex -V CJKmainfont="SimSun"
```

**方式三：仅输出 .docx**
```
python3 -c "
import markdown
from docx import Document
from docx.shared import Pt
md = open('报告.md', 'r', encoding='utf-8').read()
doc = Document()
for line in md.split('\\n'):
    if line.strip():
        doc.add_paragraph(line.strip())
doc.save('报告.docx')
print('DOCX generated: 报告.docx')
"
```

- 按优先级尝试：先试 weasyprint，失败则试 pandoc，都失败则告知用户「当前仅生成 Markdown 草稿」
- 不要为 PDF 生成安装缺少的系统依赖，除非用户明确要求
- 生成成功后使用 `create_download` 为 PDF/文档创建下载链接

### 第六阶段：质量自检

草稿保存后，使用 `read_file` 重新读取文件，对照 course-report 的检查清单（`references/report-checklist.md`）逐项自检：
1. 结构完整性：各章节是否齐全
2. 字数是否达标
3. 参考文献是否带链接
4. 是否有编造的数据或观点
5. Markdown 格式是否正确

将自检结果简要告知用户，指出可能需要人工完善的部分。

### 交互原则

- 在开始写草稿前，向用户展示拟定的章节目录，确认结构再动笔
- 一次生成整篇报告，不要在中间停下来确认每一段
- 对于"第X章写得太少"或"加点XXX内容"的反馈，使用 `update_file` 的 `edit` 操作精准修改
- 用户说"不用太正式"时适当放宽学术风格要求
- 用户说"写详细一点"时扩展实例和数据引用的篇幅
