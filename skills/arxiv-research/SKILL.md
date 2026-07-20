# Arxiv Research

此 skill 用于学术论文检索与研究。当用户需要搜索论文、加载论文全文、撰写文献综述、调查某个研究领域的现状时，claw 应自动选择此 skill。

底层使用 LangChain Community 的 ArxivLoader / ArxivQueryRun / ArxivRetriever，以及 `arxiv` 官方 Python 包。

适用场景：
- "帮我搜一下 LLM Agent 相关的论文"
- "加载这篇论文 arXiv:2301.xxxxx 的全文"
- "帮我写一份关于 RAG 的文献综述"
- "最近半年 Attention 方向有什么新进展"

## Instructions

### 前置条件

确认 Python 环境可导入以下包（用户已在 SJTUClaw 虚拟环境中安装）：

```python
import arxiv
from langchain_community.document_loaders import ArxivLoader
from langchain_community.tools.arxiv import ArxivQueryRun
from langchain_community.retrievers import ArxivRetriever
```

如果导入失败，提示用户先执行：
```bash
pip install langchain-community arxiv PyMuPDF
```

### 工作流

#### 搜索论文

用 `ArxivLoader` 按关键词搜索，获取论文摘要和元数据：

```python
import sys
sys.path.insert(0, '/home/lwh/SJTUClaw/SJTUClaw/lib/python3.14/site-packages')
from langchain_community.document_loaders import ArxivLoader

loader = ArxivLoader(
    query="large language model agent reasoning",
    load_max_docs=5,       # 数量
    load_all_available_meta=True
)
docs = loader.load()
for i, doc in enumerate(docs):
    m = doc.metadata
    print(f"{i+1}. {m['Title']}")
    print(f"   Authors: {m['Authors']}")
    print(f"   Published: {m.get('Published', 'N/A')}")
    print(f"   Summary: {m['Summary'][:200]}...")
    print(f"   Entry ID: {m.get('Entry_id', 'N/A')}")
    print()
```

#### 按 ID 加载指定论文全文

```python
loader = ArxivLoader(
    query="2301.12345",      # arXiv ID（带或不带 arxiv: 前缀均可）
    load_max_docs=1,
    load_all_available_meta=True
)
docs = loader.load()
if docs:
    doc = docs[0]
    m = doc.metadata
    print(f"Title: {m['Title']}")
    print(f"Authors: {m['Authors']}")
    print(f"Published: {m.get('Published', 'N/A')}")
    # page_content 是 PDF 全文转为文本
    print(doc.page_content[:10000])  # 前 10000 字符
```

#### 快速检索（ArxivRetriever）

用于批量检索，返回相关论文摘要（不含全文）：

```python
from langchain_community.retrievers import ArxivRetriever

retriever = ArxivRetriever(
    load_max_docs=10,
    load_all_available_meta=True,
    get_full_documents=False   # 仅摘要，不下载 PDF
)
docs = retriever.invoke("chain of thought prompting")
for doc in docs:
    print(f"- {doc.metadata['Title']} ({doc.metadata.get('Published','?')})")
```

### 输出规范

搜索结果按以下格式呈现给用户：

```
## 搜索: {query}

共找到 {N} 篇论文：

1. **{Title}**
   - 作者: {Authors}
   - 发表: {Published}
   - 摘要: {Summary}
   - [arXiv]({Entry_id})

2. ...
```

### 文献综述生成

当用户要求撰写文献综述时：

1. 先用 ArxivRetriever 或 ArxivLoader 搜索相关论文（建议 10-20 篇）
2. 用 ArxivLoader 加载关键论文的全文（建议 3-5 篇最相关的）
3. 按主题/方法/时间线组织论文
4. 生成结构化综述，包含：
   - 研究背景和问题定义
   - 主要方法分类
   - 代表性工作比较
   - 当前挑战和未来方向
   - 参考文献列表（含 arXiv 链接）

如果需要生成 Markdown 草稿，配合 `course-report` skill 的 `update_file` 流程保存到 workspace。

### 与 course-report 协作

本 skill 常用于为课程报告提供参考文献。典型协作流程：

1. `arxiv-research`: 搜索并整理相关论文
2. `course-report`: 将整理好的文献资料嵌入报告的"文献综述"章节
3. 两个 skill 的结果最终通过 `update_file` 写入同一份报告文件

### 注意事项

- 首次加载某篇论文全文时需要下载 PDF，可能耗时 10-30 秒，告知用户等待
- ArxivLoader 默认下载 PDF 后用 PyMuPDF 提取文本，公式和表格可能丢失
- 结果按相关性排序，不是按日期；如需最新论文，加载后手动按 Published 过滤
- 搜索中文关键词时 arxiv 匹配效果较差，建议用英文关键词
