"""
DD-SJTUClaw 配置模块
从 .env 文件读取 API 配置信息（API Key、Base URL、模型选择），避免敏感信息泄露。
"""

import os

# -- .env 加载器 -------------------------------------------------
def _load_env() -> dict:
    """加载项目根目录下的 .env 文件，返回键值对字典。"""
    # config.py 在 src/ 下，.env 在项目根目录
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
    env_vars = {}
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                env_vars[key.strip()] = val.strip()
    return env_vars


_env = _load_env()

# API 基础地址（优先从 .env 读取，否则使用默认值）
API_BASE_URL = _env.get("LLM_BASE_URL", "https://models.sjtu.edu.cn/api/v1")

# 默认使用的模型（优先从 .env 读取）
DEFAULT_MODEL = _env.get("LLM_MODEL", "deepseek-chat")

# 支持的模型列表（key 为 API 模型 ID，value 为显示名称）
SUPPORTED_MODELS = {
    "deepseek-chat": "DeepSeek V3.2 (常规)",
    "deepseek-reasoner": "DeepSeek V3.2 (思考)",
    "minimax-m2.7": "MiniMax-M2.7",
    "qwen3.6-27b": "Qwen3.6-27B",
    "claw": "Claw",
}


def load_api_key() -> str:
    """从 .env 文件加载 API Key"""
    key = _env.get("LLM_API_KEY")
    if not key:
        raise ValueError(
            "API Key 未配置\n"
            "请在 .env 文件中设置 LLM_API_KEY=your_api_key_here"
        )
    return key
