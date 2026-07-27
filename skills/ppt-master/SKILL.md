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

**使用 ppt-master 的 SVG→PPTX 管线生成 PPT**。ppt-master 是一个 AI 驱动的多格式内容生成系统，将源文档转换为高质量 SVG 页面并通过多角色协作导出为 PPTX。

核心管线：`源文档 → 创建项目 → [模板] → 策略师 → [图片生成] → 执行器 → 实时预览 → 质检 → 后处理 → 导出 PPTX`

核心步骤：

1. **加载 ppt-master skill**：读取 `${PPT_DIR}/skills/ppt-master/SKILL.md` 获取完整工作流指令
2. **确认主题和结构**：与用户确认 PPT 主题、页数、风格要求
3. **按 ppt-master 管线执行**：严格遵循 ppt-master skill 中定义的串行管线（策略师 → 执行器 → 质检 → 导出）
4. **生成 PPTX**：通过 ppt-master 管线最终输出 .pptx 文件到 workspace
5. **验证并提供下载**：确认文件存在后使用 `create_download` 创建下载链接

### 关键约束

**必须遵守 ppt-master skill 的全局执行纪律：**

- 严格串行执行，不可跨阶段打包
- 策略师确认阶段为 ⛔ 阻塞点，必须等待用户明确确认
- SVG 必须手写，禁止脚本批量生成
- 页面必须逐页顺序生成，禁止分组批处理
- 每页生成前必须 `read_file <project_path>/spec_lock.md` 获取设计规范

### 设计原则（继承自 ppt-master）

- 宽屏 16:9 比例
- 遵循 ppt-master 的模板系统和设计规范
- 颜色、字体、图标来自 spec_lock.md，不可凭空编造
- 每页信息量适中，避免大段文字

### 完成后

- `read_file` 验证文件存在
- `create_download` 创建下载链接
- 告知用户页数和文件路径

### 在线预览

生成完成后，可在 `${PPT_DIR}/index.html` 打开 ppt-master Web 界面进行在线预览和翻页查看。
