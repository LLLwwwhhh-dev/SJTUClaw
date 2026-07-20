# PPT Master

此 skill 用于生成 PowerPoint 演示文稿。当用户需要制作答辩 PPT、项目汇报、课程展示、商业提案等幻灯片时使用。

适用场景：
- "帮我做一个毕业答辩 PPT"
- "生成一份项目汇报的幻灯片"
- "给我一个关于XXX主题的演示文稿"

## Instructions

### 工作目录

本 skill 的项目文件位于：
```
{workspace}/skills/ppt-master/ppt-master/
```

以下 `${PPT_DIR}` 均指此路径。

### 依赖检查

先确认依赖已安装：

```bash
pip3 install python-pptx Pillow cairosvg --break-system-packages
```

如果缺少，先安装再继续。

### 生成方式

**直接使用 python-pptx 库生成 PPT**，不要走 ppt-master 的复杂 SVG 管线。

核心步骤：

1. **确认主题和结构**：与用户确认 PPT 主题、页数、风格要求
2. **编写 Python 脚本**：使用 python-pptx 创建幻灯片，设置布局、标题、内容、图片等
3. **执行脚本生成 PPTX**：`python3 <脚本路径>`
4. **验证文件存在**：`ls -la <输出路径>`
5. **提供下载**：使用 `create_download` 工具创建下载链接

### python-pptx 示例结构

```python
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN
from pptx.dml.color import RGBColor

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)

# 每页幻灯片
slide_layout = prs.slide_layouts[6]  # 空白布局
slide = prs.slides.add_slide(slide_layout)

# 添加标题
left, top, width, height = Inches(1), Inches(0.5), Inches(11), Inches(1.5)
txBox = slide.shapes.add_textbox(left, top, width, height)
tf = txBox.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "标题"
p.font.size = Pt(44)
p.font.bold = True
p.font.color.rgb = RGBColor(0x1a, 0x1a, 0x2e)
p.alignment = PP_ALIGN.LEFT

# 添加内容
left2, top2 = Inches(1), Inches(2.5)
txBox2 = slide.shapes.add_textbox(left2, top2, Inches(11), Inches(4))
tf2 = txBox2.text_frame
tf2.word_wrap = True
p2 = tf2.paragraphs[0]
p2.text = "内容段落"
p2.font.size = Pt(20)
p2.space_after = Pt(12)

# 保存
prs.save("{workspace}/output.pptx")
print("PPT saved")
```

### 设计原则

- 使用 16:9 比例 (13.333 x 7.5 inches)
- 背景色建议深色主题（如 #1a1a2e）配浅色文字
- 标题 36-48pt，正文 18-24pt
- 每页信息量适中，避免大段文字
- 颜色搭配简洁，不超过 3-4 种主色

### 完成后

- `read_file` 验证文件存在
- `create_download` 创建下载链接
- 告知用户页数和文件路径
