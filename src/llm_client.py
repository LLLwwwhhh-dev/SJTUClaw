"""
LLM 客户端模块。
基于 OpenAI 兼容协议封装 LLM API 调用。
通过类继承体系支持多种模型。

核心变更: chat() 和 chat_stream() 现在接收完整的 messages 列表，
不再内部拼接 system prompt。上下文组装由 ContextBuilder 负责。
"""

import time
from typing import Optional, Generator

from openai import OpenAI

from src.config import API_BASE_URL, load_api_key, DEFAULT_MODEL


class LLMBase:
    """LLM 客户端基类"""

    def __init__(self, api_key: Optional[str] = None, model: str = DEFAULT_MODEL):
        self.api_key = api_key or load_api_key()
        self.model = model
        self.client = OpenAI(
            api_key=self.api_key,
            base_url=API_BASE_URL,
        )

    def _retry(self, fn, name="chat"):
        """Retry on 429 with 5s wait, up to 3 attempts."""
        import openai
        for attempt in range(3):
            try:
                return fn()
            except openai.APIStatusError as e:
                if e.status_code == 429 and attempt < 2:
                    time.sleep(5)
                    continue
                raise
        return fn()  # shouldn't reach here

    def chat(self, messages: list[dict]) -> str:
        """发送 messages 给模型，返回完整回复。"""
        return self._retry(lambda: self.client.chat.completions.create(
            model=self.model, messages=messages, timeout=120,
        ), "chat").choices[0].message.content

    def chat_stream(self, messages: list[dict]) -> Generator[str, None, None]:
        """流式发送 messages，逐 token yield。"""
        stream = self._retry(lambda: self.client.chat.completions.create(
            model=self.model, messages=messages, stream=True,
        ), "chat_stream")
        for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta is not None:
                yield delta

    def chat_stream_collect(self, messages: list[dict]):
        """流式发送 messages，返回逐 token 的 generator。调用方自行收集完整文本。"""
        stream = self._retry(lambda: self.client.chat.completions.create(
            model=self.model, messages=messages, stream=True, timeout=120,
        ), "chat_stream_collect")
        def _gen():
            for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta is not None:
                    yield delta
        return _gen()


class LLMDeepSeek(LLMBase):
    def __init__(self, api_key=None, model="deepseek-chat"):
        super().__init__(api_key=api_key, model=model)


class LLMDeepSeekReasoner(LLMBase):
    def __init__(self, api_key=None, model="deepseek-reasoner"):
        super().__init__(api_key=api_key, model=model)


class LLMMiniMax(LLMBase):
    def __init__(self, api_key=None, model="minimax-m2.7"):
        super().__init__(api_key=api_key, model=model)


class LLMQwen(LLMBase):
    def __init__(self, api_key=None, model="qwen3.6-27b"):
        super().__init__(api_key=api_key, model=model)


class LLMClaw(LLMBase):
    def __init__(self, api_key=None, model="claw"):
        super().__init__(api_key=api_key, model=model)
