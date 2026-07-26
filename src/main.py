"""DD-SJTUClaw CLI. python3 -m src.main"""
import json, sys, os, argparse
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import SUPPORTED_MODELS, DEFAULT_MODEL
from src.llm_client import LLMBase, LLMDeepSeek, LLMDeepSeekReasoner, LLMMiniMax, LLMQwen, LLMClaw
from src.session import SessionStore
from src.context import ContextBuilder
from src.runtime import AgentRuntime
from src.memory import MemoryStore
from src.tools import ToolDefinition, ToolRegistry
from src.tools.current_time import handler as ch
from src.tools.list_dir import handler as lh
from src.tools.read_file import handler as rh
from src.tools.update_file import handler as uh
from src.tools.web_search import handler as wh
from src.tools.read_attachment import handler as rah
from src.tools.shell import handler_new as sn, handler_run as sr
from src.tools.download import handler as dh
from src.workspace import WorkspaceManager
from src.skill_registry import SkillRegistry

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYSTEM_CONFIG = os.path.join(PROJECT_ROOT, "config", "system.json")
SOUL_CONFIG = os.path.join(PROJECT_ROOT, "config", "soul.json")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
SKILLS_DIR = os.path.join(PROJECT_ROOT, "skills")

def load_system_prompt():
    try: return json.load(open(SYSTEM_CONFIG,"r",encoding="utf-8")).get("system_prompt","You are Claw.")
    except: return "You are Claw."
def load_soul():
    try: return json.load(open(SOUL_CONFIG,"r",encoding="utf-8")).get("text","")
    except: return ""

def create_tool_registry():
    r = ToolRegistry()
    r.register(ToolDefinition("current_time","get time",{}), ch)
    r.register(ToolDefinition("list_dir","list dir",{"type":"object","properties":{"path":{"type":"string"}},"required":[]}), lh)
    r.register(ToolDefinition("read_file","read file",{"type":"object","properties":{"path":{"type":"string"}},"required":[]}), rh)
    r.register(ToolDefinition("update_file","modify/create files in workspace",{"type":"object","properties":{"path":{"type":"string"},"operation":{"type":"string"},"content":{"type":"string"},"old_text":{"type":"string"},"new_text":{"type":"string"}},"required":["path","operation"]}), uh)
    r.register(ToolDefinition("new_shell","start persistent shell in workspace",{"type":"object","properties":{"cwd":{"type":"string"}},"required":[]}), sn)
    r.register(ToolDefinition("run_command","run command in current shell",{"type":"object","properties":{"command":{"type":"string"}},"required":["command"]}), sr); r.register(ToolDefinition("create_download","create downloadable link (/api/download/xxx). REQUIRED before providing any download URL. Supply workspace-relative file path. Returns /api/download/xxx which MUST be included verbatim in your reply",{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}), dh)
    r.register(ToolDefinition("web_search","search the web for information. Set source=\"cnki\" for Chinese academic papers",{"type":"object","properties":{"query":{"type":"string","description":"search keywords"},"source":{"type":"string","description":"web or cnki"},"max_results":{"type":"integer","description":"max results, default 5"}},"required":["query"]}), wh)
    r.register(ToolDefinition("read_attachment","read user-uploaded attachment files in current session",{"type":"object","properties":{"filename":{"type":"string","description":"attachment filename"}},"required":["filename"]}), rah)
    return r

MODEL_CLASS_MAP = {
    "deepseek-chat": LLMDeepSeek, "deepseek-reasoner": LLMDeepSeekReasoner,
    "minimax": LLMMiniMax, "minimax-m2.7": LLMMiniMax,
    "qwen": LLMQwen, "qwen3.6-27b": LLMQwen, "claw": LLMClaw,
}

class DialogueLogger:
    def __init__(self, model_name):
        os.makedirs(LOG_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = os.path.join(LOG_DIR, f"chat_{ts}.md")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(f"# DD-SJTUClaw\n- model: {model_name}\n- time: {datetime.now():%Y-%m-%d %H:%M:%S}\n\n---\n\n")
    def append(self, role, content):
        with open(self.path, "a", encoding="utf-8") as f:
            label = {"user":"User","assistant":"Claw","tool":"Tool"}.get(role, role)
            f.write(f"**{label}** ({datetime.now():%H:%M:%S}):\n\n{content}\n\n---\n\n")
    def finish(self):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(f"\n*ended {datetime.now():%Y-%m-%d %H:%M:%S}*\n")

def build_runtime(model_name=DEFAULT_MODEL, workspace=None):
    c = MODEL_CLASS_MAP.get(model_name); llm = c(model=model_name) if c else LLMBase(model=model_name)
    if workspace is None: workspace = WorkspaceManager()
    store = SessionStore(); mem = MemoryStore(); tools = create_tool_registry()
    skill_registry = SkillRegistry(SKILLS_DIR)
    ctx = ContextBuilder(load_system_prompt(), load_soul(), mem, tools, workspace=workspace, skill_registry=skill_registry)
    return AgentRuntime(store, ctx, llm, mem, tools), workspace

def run_cli(runtime, workspace):
    if not runtime.session_store.list_all():
        runtime.session_store.create("default", session_id="default")
    runtime.session_store.switch("default")
    print(f"=== DD-SJTUClaw ===\nModel: {runtime.llm_client.model}")
    if workspace.is_set(): print(f"Workspace: {workspace.get()}")
    print("Type /help for commands, /exit to quit\n")

    logger = DialogueLogger(runtime.llm_client.model)
    try:
        while True:
            try: inp = input("User> ")
            except (EOFError, KeyboardInterrupt): print(); break
            if not inp.strip(): continue
            if inp.strip().startswith("/"):
                r = _handle_cli_command(inp, runtime, workspace)
                if r == "EXIT": break
                print(r)
            else:
                logger.append("user", inp)
                print("Assistant> ", end="", flush=True)
                r = runtime.handle_message(inp)
                print(r)
                logger.append("assistant", r)
            print()
    finally:
        logger.finish()
        print(f"Log: {logger.path}")

def _handle_cli_command(inp, runtime, workspace):
    parts = inp.strip().split(maxsplit=2)
    cmd = parts[0].lower()
    if cmd == "/workspace":
        if len(parts) == 1: return workspace.info()
        sub = parts[1].lower()
        arg = parts[2] if len(parts) > 2 else ""
        if sub == "set":
            if not arg: return "[閻劍纭? /workspace set <path>]"
            try: workspace.set(arg); return f"Workspace set: {workspace.get()}"
            except ValueError as e: return f"[闁挎瑨顕 {e}"
        return f"[? /workspace [set <path>]]"
    return runtime.handle_message(inp)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("-d","--dialogue",action="store_true")
    p.add_argument("-s","--single",type=str)
    p.add_argument("-m","--model",type=str,default=DEFAULT_MODEL)
    p.add_argument("-w","--workspace",type=str,default="")
    args = p.parse_args()
    if args.dialogue:
        workspace = WorkspaceManager()
        if args.workspace:
            try: workspace.set(args.workspace); print(f"Workspace: {workspace.get()}")
            except ValueError as e: print(f"WARN: {e}")
        runtime, _ = build_runtime(args.model, workspace)
        run_cli(runtime, workspace)
    elif args.single:
        runtime, _ = build_runtime(args.model)
        print(runtime.llm_client.chat([{"role":"user","content":args.single}]))
    else:
        print("Usage: python3 -m src.main [-d | -s <q>] [-m <model>] [-w <workspace>]"); sys.exit(1)

if __name__ == "__main__": main()