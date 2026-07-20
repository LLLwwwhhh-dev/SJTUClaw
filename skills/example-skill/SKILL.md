# Example Skill

此 skill 演示 skill 系统的基本功能。当用户要求创建 Python 脚本、编写测试代码或进行代码审查时，模型可以自动选择此 skill 来获取格式化指导和最佳实践。

## Instructions

### 代码风格
1. 使用 4 空格缩进。
2. 函数和类使用 docstring。
3. 变量名使用 snake_case，类名使用 PascalCase。

### 文件结构
1. 在 `src/` 下创建模块。
2. 每个模块包含对应的 `__init__.py`。
3. 测试文件放在独立的 `tests/` 目录。

### 输出格式
1. 先给出完整的代码。
2. 然后简要说明关键设计决策。
