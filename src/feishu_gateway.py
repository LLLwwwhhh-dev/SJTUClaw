"""Feishu Gateway — 飞书 Bot 接入服务（WebSocket 长连接模式）。

通过飞书长连接接收事件，无需公网 IP。
    python3 -m src.feishu_gateway
    python3 -m src.feishu_gateway -m deepseek-reasoner -w /home/user/projects
"""

import base64
import hashlib
import json
import os
import re
import sys
import argparse
import time
import socket
import ssl
import struct
import threading
from datetime import datetime
from threading import Lock, Thread

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import DEFAULT_MODEL
from src.main import build_runtime
from src.runtime import AgentRuntime
from src.workspace import WorkspaceManager
from src.scheduler import SchedulerStore, start_scheduler
from src.approval import ApprovalStore

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))



def _load_env_vars() -> dict:
    """加载 .env 文件，返回键值对。"""
    env_path = os.path.join(PROJECT_ROOT, ".env")
    result = {}
    if not os.path.exists(env_path):
        return result
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            result[key.strip()] = val.strip()
    return result
EVENT_MESSAGE = "im.message.receive_v1"


class FeishuConfig:
    """飞书应用配置，从环境变量读取。"""
    def __init__(self):
        self.app_id = self._get("FEISHU_APP_ID")
        self.app_secret = self._get("FEISHU_APP_SECRET")
        self.encrypt_key = self._get("FEISHU_ENCRYPT_KEY")

    @staticmethod
    def _get(key: str) -> str:
        """先从 os.environ 读，失败则从 .env 文件读。"""
        val = os.environ.get(key, "")
        if val:
            return val
        return _load_env_vars().get(key, "")

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_secret)


class FeishuTokenManager:
    """tenant_access_token 管理（2h 自动刷新）。"""

    TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"

    def __init__(self, app_id: str, app_secret: str):
        self._app_id = app_id
        self._app_secret = app_secret
        self._token = ""
        self._expire_at = 0.0
        self._lock = Lock()

    def get(self) -> str:
        if self._token and time.time() < self._expire_at - 60:
            return self._token
        return self._refresh()

    def _refresh(self) -> str:
        import urllib.request
        with self._lock:
            if self._token and time.time() < self._expire_at - 60:
                return self._token
            data = json.dumps({"app_id": self._app_id, "app_secret": self._app_secret}).encode("utf-8")
            req = urllib.request.Request(self.TOKEN_URL, data=data,
                headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                code = body.get("code", -1)
                if code != 0:
                    print(f"[feishu] token 获取失败: code={code}, msg={body.get('msg')}")
                    return ""
                self._token = body["tenant_access_token"]
                self._expire_at = time.time() + body.get("expire", 7200)
                print("[feishu] token 已刷新")
                return self._token
            except Exception as e:
                print(f"[feishu] token 请求异常: {e}")
                return ""


class FeishuMessageAPI:
    """飞书消息 API（发送/回复文本、卡片消息）。"""

    SEND_MSG_URL = "https://open.feishu.cn/open-apis/im/v1/messages"
    REPLY_MSG_URL = "https://open.feishu.cn/open-apis/im/v1/messages/{message_id}/reply"

    def __init__(self, token_manager: FeishuTokenManager):
        self._token = token_manager

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token.get()}",
                "Content-Type": "application/json; charset=utf-8"}

    def _post(self, url: str, body: dict) -> dict | None:
        import urllib.request
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=self._headers(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"[feishu] API 请求失败: {e}")
            return None

    def send_text(self, receive_id: str, content: str, msg_type: str = "open_id") -> bool:
        body = {"receive_id": receive_id, "msg_type": "text",
                "content": json.dumps({"text": content}, ensure_ascii=False)}
        result = self._post(f"{self.SEND_MSG_URL}?receive_id_type={msg_type}", body)
        return result is not None and result.get("code", -1) == 0

    def reply_text(self, message_id: str, content: str) -> bool:
        url = self.REPLY_MSG_URL.format(message_id=message_id)
        body = {"msg_type": "text",
                "content": json.dumps({"text": content}, ensure_ascii=False)}
        result = self._post(url, body)
        return result is not None and result.get("code", -1) == 0

    def reply_card(self, message_id: str, card_json: dict) -> bool:
        url = self.REPLY_MSG_URL.format(message_id=message_id)
        body = {"msg_type": "interactive", "card": card_json}
        result = self._post(url, body)
        return result is not None and result.get("code", -1) == 0

    def send_card(self, receive_id: str, card_json: dict, msg_type: str = "open_id") -> bool:
        body = {"receive_id": receive_id, "msg_type": "interactive", "card": card_json}
        result = self._post(f"{self.SEND_MSG_URL}?receive_id_type={msg_type}", body)
        return result is not None and result.get("code", -1) == 0


def _build_approval_card(approval_id: str, tool_name: str, tool_args: dict, session_id: str) -> dict:
    """构建飞书审批卡片。"""
    args_preview = json.dumps(tool_args, ensure_ascii=False)
    if len(args_preview) > 500:
        args_preview = args_preview[:500] + "\u2026"
    return {
        "header": {"title": {"tag": "plain_text", "content": "\u26a0 危险操作审批"}, "template": "warning"},
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md",
                "content": f"**工具**: `{tool_name}`\n**参数**:\n```json\n{args_preview}\n```"}},
            {"tag": "action", "actions": [
                {"tag": "button", "text": {"tag": "plain_text", "content": "\u2705 批准"}, "type": "primary",
                 "value": json.dumps({"action": "approve", "approval_id": approval_id, "session_id": session_id}, ensure_ascii=False)},
                {"tag": "button", "text": {"tag": "plain_text", "content": "\u274c 拒绝"}, "type": "danger",
                 "value": json.dumps({"action": "deny", "approval_id": approval_id, "session_id": session_id}, ensure_ascii=False)},
            ]},
        ],
    }


class FeishuHandler:
    """飞书事件处理器。

    处理消息接收、卡片回调，内部调用 AgentRuntime.handle_message()。
    """

    def __init__(self, runtime: AgentRuntime, message_api: FeishuMessageAPI):
        self.runtime = runtime
        self.api = message_api
        self.approval_store = ApprovalStore()
        self._session_map: dict[str, str] = {}
        self._seen_messages: set[str] = set()  # 去重：已处理的 message_id
        self._handle_lock = Lock()  # 串行化消息处理，防止 session 切换冲突

    def handle_event(self, body: dict) -> None:
        """入口：分派飞书 WebSocket 事件。"""
        event = body.get("event", {})
        event_type = event.get("type", "")
        if event_type == EVENT_MESSAGE:
            self._handle_message_event(event)
        else:
            print(f"[feishu] 未处理事件: {event_type}")

    def handle_card_action(self, body: dict) -> None:
        """处理卡片按钮回调（审批）。"""
        action = body.get("action", {})
        value_str = action.get("value", "{}")
        try:
            value = json.loads(value_str)
        except json.JSONDecodeError:
            print(f"[feishu] 卡片回调解析失败: {value_str}")
            return

        card_action = value.get("action", "")
        approval_id = value.get("approval_id", "")
        session_id = value.get("session_id", "")
        if card_action not in ("approve", "deny"):
            return

        print(f"[feishu] 审批回调: {card_action} {approval_id}")
        approved = card_action == "approve"

        try:
            if session_id and session_id in self.runtime.session_store._sessions:
                self.runtime.session_store.switch(session_id)
        except ValueError:
            pass

        resume = {"approval_id": approval_id, "approved": approved,
                  "reason": "" if approved else "用户在飞书中拒绝了该操作"}
        try:
            reply = self.runtime.handle_message(json.dumps(resume, ensure_ascii=False))
        except Exception as e:
            reply = f"\u274c 处理出错: {e}"

        status = "\u2705 已批准并执行" if approved else "\u274c 已拒绝"
        open_id = body.get("open_id", "")
        if open_id:
            self.api.send_text(open_id, f"{status}\n\n{reply[:2000]}")

    def _handle_message_event(self, event: dict) -> None:
        """处理消息事件：提取文本 → agent loop → 回复。"""
        message = event.get("message", {})
        message_id = message.get("message_id", "")

        # 去重：同一个 message_id 只处理一次（防止长连接 + HTTP 回调同时触发）
        if message_id:
            if message_id in self._seen_messages:
                print(f"[feishu] 跳过重复消息: {message_id}")
                return
            self._seen_messages.add(message_id)
            # 定期清理，避免无限增长（保留最近 1000 条）
            if len(self._seen_messages) > 1000:
                self._seen_messages = set(list(self._seen_messages)[-500:])

        chat_type = message.get("chat_type", "p2p")

        sender = event.get("sender", {})
        sender_id = sender.get("sender_id", {})
        open_id = sender_id.get("open_id", "")

        chat_id = message.get("chat_id", "") if chat_type == "group" else open_id
        message_id = message.get("message_id", "")

        # 群聊 @Bot 检测
        if chat_type == "group":
            mentions = message.get("mentions", [])
            bot_id = self._get_bot_open_id()
            if bot_id and not any(m.get("id", {}).get("open_id") == bot_id for m in mentions):
                return

        text = self._extract_text(message)
        if not text:
            self.api.reply_text(message_id, "[SJTUClaw] 目前只支持文本消息，请发送文字指令。")
            return

        print(f"[feishu] 消息: chat={chat_id}, text={text[:80]}\u2026")

        # 串行处理：加锁防止多个并发消息导致 session 切换混乱
        with self._handle_lock:
            # 先回一条"思考中"（不加锁也可以发，但放锁内更安全）
            self.api.reply_text(message_id, "\U0001f914 思考中\u2026")

            # 映射 session
            session_id = self._ensure_session(chat_id)

            try:
                reply = self.runtime.handle_message(text)
            except Exception as e:
                reply = f"\u274c 处理出错: {e}"

            # 审批请求 → 卡片
            try:
                parsed = json.loads(reply)
                if isinstance(parsed, dict) and parsed.get("approval_required"):
                    card = _build_approval_card(
                        parsed["approval_id"], parsed.get("tool", "?"),
                        parsed.get("args", {}), parsed.get("session_id", session_id))
                    self.api.reply_card(message_id, card)
                    return
            except (json.JSONDecodeError, TypeError):
                pass

            self.api.reply_text(message_id, reply)

    def push_notification(self, open_id: str, content: str) -> bool:
        """主动推送通知（定时任务等场景使用）。"""
        return self.api.send_text(open_id, content)

    def _extract_text(self, message: dict) -> str:
        msg_type = message.get("message_type", "text")
        content = message.get("content", "{}")
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return content
        if msg_type == "text":
            text = parsed.get("text", "")
            text = re.sub(r"@_\w+\s*", "", text).strip()
            return re.sub(r"@所有人\s*", "", text).strip()
        if msg_type == "post":
            post = parsed.get("content", parsed)
            if isinstance(post, list):
                parts = []
                for block in post:
                    if isinstance(block, list):
                        for item in block:
                            if isinstance(item, dict) and item.get("tag") == "text":
                                parts.append(item.get("text", ""))
                return "".join(parts)
        return ""

    def _get_bot_open_id(self) -> str:
        return ""

    def _ensure_session(self, chat_id: str) -> str:
        if chat_id in self._session_map:
            sid = self._session_map[chat_id]
            if self.runtime.session_store.get(sid):
                self.runtime.session_store.switch(sid)
                return sid
        sid = f"feishu_{chat_id}"
        existing = self.runtime.session_store.get(sid)
        if existing:
            self._session_map[chat_id] = sid
            self.runtime.session_store.switch(sid)
            return sid
        self.runtime.session_store.create(title=f"飞书-{chat_id}", session_id=sid)
        self._session_map[chat_id] = sid
        print(f"[feishu] 新 session: {sid}")
        return sid


# ═══════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════
# main（基于飞书官方 SDK lark-oapi）
# ═══════════════════════════════════════════════════════════
import lark_oapi as lark
from lark_oapi.event.dispatcher_handler import EventDispatcherHandler
from lark_oapi.api.im.v1 import P2ImMessageReceiveV1


def main():
    p = argparse.ArgumentParser(description="SJTUClaw 飞书 Bot 网关（WebSocket 长连接）")
    p.add_argument("-m", "--model", type=str, default=DEFAULT_MODEL)
    p.add_argument("-w", "--workspace", type=str, default="")
    args = p.parse_args()

    fs_config = FeishuConfig()
    if not fs_config.configured:
        print("[feishu] FATAL: 未配置 FEISHU_APP_ID / FEISHU_APP_SECRET")
        print("[feishu] 请在 .env 或环境变量中设置后重试")
        sys.exit(1)

    # runtime
    workspace = WorkspaceManager()
    if args.workspace:
        try:
            workspace.set(args.workspace)
            print(f"[feishu] workspace: {args.workspace}")
        except ValueError as e:
            print(f"[feishu] WARN: {e}")

    runtime, _ = build_runtime(args.model, workspace)
    if not runtime.session_store.list_all():
        runtime.session_store.create("default", session_id="default")

    # 消息 API + 事件处理器（保留原业务逻辑）
    token_mgr = FeishuTokenManager(fs_config.app_id, fs_config.app_secret)
    msg_api = FeishuMessageAPI(token_mgr)
    handler = FeishuHandler(runtime, msg_api)

    # 定时任务
    sstore = SchedulerStore()
    start_scheduler(runtime, sstore)

    # 将 SDK 的 P2ImMessageReceiveV1 转为老代码的 dict 格式
    def on_message(data: P2ImMessageReceiveV1) -> None:
        try:
            raw = json.loads(lark.JSON.marshal(data))
            event = raw.get("event", {})
            wrapped = {
                "event": {
                    "type": EVENT_MESSAGE,
                    "message": event.get("message", {}),
                    "sender": event.get("sender", {}),
                }
            }
            handler.handle_event(wrapped)
        except Exception as e:
            print(f"[feishu] 消息处理异常: {e}")

    # 注册事件 → 构建分发器
    event_dispatcher = (
        EventDispatcherHandler.builder(
            fs_config.encrypt_key or "",
            ""
        )
        .register_p2_im_message_receive_v1(on_message)
        .build()
    )

    # SDK WebSocket 客户端（官方处理握手、心跳、重连）
    client = lark.ws.Client(
        app_id=fs_config.app_id,
        app_secret=fs_config.app_secret,
        event_handler=event_dispatcher,
    )

    print(f"[feishu] 启动飞书 WebSocket 长连接 (模型: {args.model})")
    print("[feishu] 无需公网 IP，无需配置回调地址")
    print("[feishu] Ctrl+C 停止\n")

    try:
        client.start()
    except KeyboardInterrupt:
        print("\n[feishu] 已停止")


if __name__ == "__main__":
    main()
