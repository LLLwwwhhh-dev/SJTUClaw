"""Gateway Server - claw HTTP entry. python3 -m src.gateway"""
import base64, json, os, re, sys, argparse, traceback
from datetime import datetime
from urllib.parse import urlparse, parse_qs
from uuid import uuid4
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
from socketserver import ThreadingMixIn

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import DEFAULT_MODEL; from src.llm_client import LLMBase, LLMDeepSeek, LLMDeepSeekReasoner, LLMMiniMax, LLMQwen, LLMClaw
from src.session import SessionStore; from src.context import ContextBuilder; from src.runtime import AgentRuntime
from src.memory import MemoryStore; from src.tools import ToolDefinition, ToolRegistry
from src.tools.current_time import handler as ch; from src.tools.list_dir import handler as lh
from src.tools.read_file import handler as rh; from src.tools.update_file import handler as uh
from src.tools.shell import handler_new as sn, handler_run as sr, get_shell, set_shell, stop_shell, ShellSession; from src.tools.download import handler as dh
from src.tools.web_search import handler as wh
from src.tools.read_attachment import handler as rah
from src.file_reader import read_text, is_binary
from src.main import load_system_prompt, load_soul; from src.scheduler import SchedulerStore, start_scheduler
from src.workspace import WorkspaceManager; from src.skill_registry import SkillRegistry; from src.approval import ApprovalStore

MODEL_CLASS_MAP = {"deepseek-chat": LLMDeepSeek, "deepseek-reasoner": LLMDeepSeekReasoner, "minimax": LLMMiniMax, "minimax-m2.7": LLMMiniMax, "qwen": LLMQwen, "qwen3.6-27b": LLMQwen, "claw": LLMClaw}

def create_tool_registry():
    r = ToolRegistry()
    r.register(ToolDefinition("current_time","get time",{}), ch)
    r.register(ToolDefinition("list_dir","list dir",{"type":"object","properties":{"path":{"type":"string"}},"required":[]}), lh)
    r.register(ToolDefinition("read_file","read file",{"type":"object","properties":{"path":{"type":"string"}},"required":[]}), rh)
    r.register(ToolDefinition("update_file","create or modify files in the workspace. USE THIS TOOL whenever the user asks you to create/generate/write/save a file — do NOT output file content as a chat reply and claim the file was created. operation: create/overwrite/edit/replace. edit/replace needs old_text+new_text. create/overwrite needs content.",{"type":"object","properties":{"path":{"type":"string"},"operation":{"type":"string","description":"create | overwrite | edit | replace"},"content":{"type":"string","description":"file content for create/overwrite"},"old_text":{"type":"string","description":"text to search for (edit/replace)"},"new_text":{"type":"string","description":"replacement text (edit/replace)"}},"required":["path","operation"]}), uh)
    r.register(ToolDefinition("new_shell","start a persistent bash shell session for running commands, executing code, installing packages, compiling, testing, or any terminal-based operation",{"type":"object","properties":{"cwd":{"type":"string"}},"required":[]}), sn)
    r.register(ToolDefinition("run_command","execute a command in the persistent shell session (requires new_shell first)",{"type":"object","properties":{"command":{"type":"string"}},"required":["command"]}), sr)
    r.register(ToolDefinition("create_download","register a workspace file for download. Use only when user needs a permanent download link. For simple downloads, just output /api/download?file=PATH directly",{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}), dh)
    r.register(ToolDefinition("web_search","search the web for information. Set source=\"cnki\" for Chinese academic papers",{"type":"object","properties":{"query":{"type":"string","description":"search keywords"},"source":{"type":"string","description":"web or cnki"},"max_results":{"type":"integer","description":"max results, default 5"}},"required":["query"]}), wh)
    r.register(ToolDefinition("read_attachment","read user-uploaded attachment files in current session",{"type":"object","properties":{"filename":{"type":"string","description":"attachment filename"}},"required":["filename"]}), rah)
    return r

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def build_runtime(model_name=DEFAULT_MODEL, workspace=None):
    c = MODEL_CLASS_MAP.get(model_name)
    llm = c(model=model_name) if c else LLMBase(model=model_name)
    store = SessionStore()
    mem = MemoryStore()
    tools = create_tool_registry()
    if workspace is None: workspace = WorkspaceManager()
    skill_registry = SkillRegistry(os.path.join(PROJECT_ROOT, "skills"))
    ctx = ContextBuilder(load_system_prompt(), load_soul(), mem, tools, workspace=workspace, skill_registry=skill_registry)
    return AgentRuntime(store, ctx, llm, mem, tools, mode="gateway"), workspace

WP = os.path.join(PROJECT_ROOT, "web", "index.html")
WEB_HTML = open(WP, "r", encoding="utf-8").read() if os.path.exists(WP) else "<h1>WebChat</h1>"
def _adir(sid):
    p = os.path.join(PROJECT_ROOT, "data", "sessions", sid, "attachments")
    os.makedirs(p, exist_ok=True)
    return p
def _apath(sid): return os.path.join(_adir(sid), "meta.json")
def _aload(sid):
    try:
        return json.load(open(_apath(sid), "r", encoding="utf-8"))
    except:
        return []
def _asave(sid, d): json.dump(d, open(_apath(sid), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

class GatewayHandler(BaseHTTPRequestHandler):
    runtime = None
    scheduler_store = None
    workspace = None
    _session_locks = {}  # session_id -> threading.Lock

    def log_message(self, f, *a): print(f"[gw] {a[0]}")
    def _send(self, b, ct, s=200):
        try:
            self.send_response(s)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-cache, no-store, must-revalidate"); self.send_header("Pragma", "no-cache"); self.send_header("Expires", "0")
            self.end_headers()
            self.wfile.write(b)
        except:
            pass
    def _json(self, d, s=200): self._send(json.dumps(d, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", s)
    def _html(self, h, s=200): self._send(h.encode("utf-8"), "text/html; charset=utf-8", s)
    def _err(self, m, s=400): self._json({"error": m}, s)
    def _body(self):
        l = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(l)) if l else {}
    def _q(self): return parse_qs(urlparse(self.path).query)

    def do_GET(self):
        try:
            p = urlparse(self.path).path
            q = self._q()
            if p.startswith("/api/download"):
                f = q.get("file", [None])[0]
                if f:
                    return self._dl_serve(f)
                dl_id = p.rstrip("/").split("/")[-1]
                if dl_id and dl_id != "download":
                    return self._download_file(p)
                return self._err("missing download id or file parameter")

            if p in ("/","/index.html"):
                return self._html(WEB_HTML)
            if p == "/health":
                return self._json({"status":"ok"})
            if p == "/sessions":
                return self._json({"sessions":[s.to_dict() for s in self.runtime.session_store.list_all()]})
            if p == "/messages":
                sid = q.get("session_id",[None])[0]
                store = self.runtime.session_store
                if sid:
                    store.reload(sid)
                else:
                    active = store.get_active()
                    if active:
                        store.reload(active.session_id)
                s = store.get(sid) if sid else store.get_active()
                return self._json({"messages":s.to_list() if s else[],"session_id":s.session_id if s else"","title":s.title if s else"","message_count":s.message_count if s else 0})
            if p == "/attachments/raw":
                return self._araw(q)
            if p == "/attachments":
                sid = q.get("session_id",[None])[0]
                s = self.runtime.session_store.get(sid) if sid else self.runtime.session_store.get_active()
                return self._json({"attachments":_aload(s.session_id) if s else[]})
            if p == "/skills":
                reg = self.runtime.context_builder.skill_registry
                if not reg:
                    return self._json({"skills":[]})
                return self._json({"skills":[{"name":s.name,"description":s.description,"has_assets":s.has_assets,"has_references":s.has_references} for s in reg.list_all()]})
            if p == "/skill-detail":
                name = q.get("name",[None])[0]
                if not name:
                    return self._err("name required")
                reg = self.runtime.context_builder.skill_registry
                if not reg:
                    return self._err("skill system not configured", 404)
                info = reg.get(name)
                if not info:
                    return self._err(f"skill not found: {name}", 404)
                full = reg.load_full(name)
                return self._json({"name":info.name,"description":info.description,"full":full,"has_assets":info.has_assets,"has_references":info.has_references})
            if p == "/skill-usage":
                sid = q.get("session_id",[None])[0]
                s = self.runtime.session_store.get(sid) if sid else self.runtime.session_store.get_active()
                return self._json({"skill_usages":s.skill_usages if s else[]})
            if p == "/workspace":
                return self._json({"workspace":self.workspace.get(),"is_set":self.workspace.is_set(),"info":self.workspace.info()})
            if p == "/shell/status":
                sid = q.get("session_id",[None])[0]
                return self._shs(sid)
            if p == "/workspace/read":
                return self._fr(q)
            if p == "/workspace/list":
                return self._fl(q)
            if p == "/memory/list":
                return self._ml()

            self._err("not found", 404)
        except Exception as e:
            traceback.print_exc()
            self._err(str(e), 500)

    def do_POST(self):
        try:
            b = self._body()
            p = urlparse(self.path).path
            if p == "/chat/stream": return self._chat_stream(b)
            if p == "/chat": return self._chat(b)
            if p == "/sessions": return self._cs(b)
            if p == "/sessions/switch": return self._sw(b)
            if p == "/sessions/delete": return self._ds(b)
            if p == "/sessions/rename": return self._rn(b)
            if p == "/attachments/upload": return self._up(b)
            if p == "/attachments/delete": return self._adel(b)
            if p == "/shell/start":
                sid = b.get("session_id","")
                return self._sh_start(sid)
            if p == "/shell/run":
                sid = b.get("session_id","")
                cmd = b.get("command","")
                return self._sh_run(sid, cmd)
            if p == "/shell/stop":
                sid = b.get("session_id","")
                return self._sh_stop(sid)
            if p == "/scheduler/create": return self._sc(b)
            if p == "/scheduler/list": return self._sl()
            if p == "/scheduler/cancel": return self._sx(b)
            if p == "/scheduler/delete": return self._sd(b)
            if p == "/workspace/set": return self._ws(b)
            if p == "/approval/respond/stream": return self._ar_stream(b)
            if p == "/approval/respond": return self._ar(b)
            if p == "/memory/list": return self._ml()
            if p == "/memory/add": return self._ma(b)
            if p == "/memory/delete": return self._md(b)
            self._err("not found", 404)
        except Exception as e:
            traceback.print_exc()
            self._err(str(e), 500)

    def _chat_stream(self, b):
        """SSE streaming 版本的 chat 端点。"""
        msg = b.get("message","").strip()
        if not msg:
            return self._err("message required")
        sid = b.get("session_id")
        store = self.runtime.session_store
        if sid:
            s = store.get(sid)
            if not s:
                s = store.create(session_id=sid)
            store._active_id = s.session_id
        else:
            s = store.get_active()
            if not s:
                s = store.create("default", session_id="default")

        lock = self._session_locks.setdefault(s.session_id, threading.Lock())
        acquired = lock.acquire(blocking=False)
        if not acquired:
            # 同一 session 正在处理中，返回繁忙状态
            self._json({"type":"busy","content":"上一个请求正在处理中，请稍候...","session_id":s.session_id})
            return

        try:
            store.reload(s.session_id)
            s = store.get(s.session_id) or s
            store._active_id = s.session_id
            atts = _aload(s.session_id)
            if atts:
                msg += "\n\n[附件 — 用户上传了以下文件，请使用 read_attachment 工具逐个读取它们的内容]\n"+"\n".join(f"- {a['filename']} ({a['size']}B)" for a in atts)

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.wfile.flush()

            def on_progress(tool_name, status, detail):
                try:
                    data = json.dumps({"type":"tool_progress","tool":tool_name,"status":status,"detail":detail}, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except:
                    pass

            for event in self.runtime.handle_message_stream(msg, on_progress=on_progress):
                try:
                    data = json.dumps(event, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except BrokenPipeError:
                    break

        except Exception as e:
            traceback.print_exc()
            try:
                self.wfile.write(f"data: {{\"type\":\"error\",\"content\":\"{str(e)}\"}}\n\n".encode("utf-8"))
                self.wfile.flush()
            except:
                pass
        finally:
            lock.release()

    def _chat(self, b):
        msg = b.get("message","").strip()
        if not msg:
            return self._err("message required")
        sid = b.get("session_id")
        store = self.runtime.session_store
        if sid:
            s = store.get(sid)
            if not s:
                s = store.create(session_id=sid)
            store._active_id = s.session_id
        else:
            s = store.get_active()
            if not s:
                s = store.create("default", session_id="default")
        # 防止并发请求导致 session 状态错乱
        lock = self._session_locks.setdefault(s.session_id, threading.Lock())
        with lock:
            store.reload(s.session_id)
            # 重新加载最新 session（可能被其他线程更新过）
            s = store.get(s.session_id) or s
            store._active_id = s.session_id
            atts = _aload(s.session_id)
            if atts:
                msg += "\n\n[附件 — 用户上传了以下文件，请使用 read_attachment 工具逐个读取它们的内容]\n"+"\n".join(f"- {a['filename']} ({a['size']}B)" for a in atts)
            r = self.runtime.handle_message(msg)
            try:
                data = json.loads(r)
                if data.get("approval_required"):
                    return self._json(data)
            except:
                pass
            self._json({"type":"final","content":r,"session_id":s.session_id,"message_count":s.message_count})

    def _ar_stream(self, b):
        """SSE streaming 版本的审批响应端点。"""
        aid = b.get("approval_id","")
        approved = b.get("approved",False)
        reason = b.get("reason","")
        if not aid:
            return self._err("approval_id required")
        s = self.runtime.session_store.get_active()
        if not s:
            return self._err("no active session", 404)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.wfile.flush()

        def on_progress(tool_name, status, detail):
            try:
                data = json.dumps({"type":"tool_progress","tool":tool_name,"status":status,"detail":detail}, ensure_ascii=False)
                self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
            except:
                pass

        try:
            for event in self.runtime._agent_loop_stream("", resume_approval={"approval_id":aid,"approved":approved,"reason":reason}, on_progress=on_progress):
                try:
                    data = json.dumps(event, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except BrokenPipeError:
                    break
        except Exception as e:
            traceback.print_exc()
            try:
                self.wfile.write(f"data: {{\"type\":\"error\",\"content\":\"{str(e)}\"}}\n\n".encode("utf-8"))
                self.wfile.flush()
            except:
                pass

    def _ar(self, b):
        aid = b.get("approval_id","")
        approved = b.get("approved",False)
        reason = b.get("reason","")
        if not aid:
            return self._err("approval_id required")
        s = self.runtime.session_store.get_active()
        if not s:
            return self._err("no active session", 404)
        result = self.runtime._agent_loop("", resume_approval={"approval_id":aid,"approved":approved,"reason":reason})
        try:
            data = json.loads(result)
            if data.get("approval_required"):
                return self._json(data)
        except:
            pass
        self._json({"type":"final","content":result,"session_id":s.session_id,"message_count":s.message_count})

    def _cs(self, b):
        s = self.runtime.session_store.create(b.get("title","new"))
        self._json({"session_id":s.session_id})
    def _sw(self, b):
        sid = b.get("session_id","")
        if not sid:
            return self._err("session_id required")
        try:
            self.runtime.session_store.switch(sid)
            self._json({"active_session":sid})
        except ValueError as e:
            self._err(str(e), 404)
    def _fl(self, q):
        """List directory for frontend file browser."""
        import os
        path = q.get("path",[None])[0] or "."
        path = os.path.expanduser(path)
        if not os.path.isabs(path):
            path = self.workspace.resolve(path) if self.workspace.is_set() else path
        if not os.path.exists(path):
            return self._err(f"path not found: {path}", 404)
        if not os.path.isdir(path):
            return self._err(f"not a directory: {path}", 400)
        try:
            items = sorted(os.listdir(path))
        except PermissionError:
            return self._err("permission denied", 403)
        entries = []
        for name in items:
            full = os.path.join(path, name)
            try:
                is_dir = os.path.isdir(full)
            except OSError:
                is_dir = False
            entry = {"name": name, "type": "dir" if is_dir else "file"}
            if not is_dir:
                try:
                    entry["size"] = os.path.getsize(full)
                except OSError:
                    entry["size"] = 0
            entries.append(entry)
        self._json({"path": path, "entries": entries, "count": len(entries)})

    def _fr(self, q):
        """Read file content for frontend preview (supports txt/docx/pdf)."""
        import os
        path = q.get("path",[None])[0]
        if not path:
            return self._err("path required")
        path = os.path.expanduser(path)
        if not os.path.isabs(path):
            path = self.workspace.resolve(path) if self.workspace.is_set() else path
        if not os.path.exists(path):
            return self._err(f"file not found: {path}", 404)
        if os.path.isdir(path):
            return self._err(f"is a directory: {path}", 400)
        try:
            if is_binary(path):
                return self._err("binary file", 400)
            content = read_text(path)
            ext = os.path.splitext(path)[1].lstrip(".")
            self._json({"path":path,"content":content,"ext":ext,"size":len(content)})
        except PermissionError:
            self._err("permission denied", 403)
        except Exception as e:
            self._err(str(e), 500)


    def _dl_serve(self, file_path_str):
        """Serve a workspace file directly by its relative path."""
        if not self.workspace or not self.workspace.is_set():
            return self._err("workspace not set")
        try:
            full = self.workspace.resolve(file_path_str)
        except ValueError as e:
            return self._err(str(e))
        if not os.path.exists(full):
            return self._err(f"file not found: {file_path_str}", 404)
        if os.path.isdir(full):
            return self._err("cannot download directory", 400)
        self._send_file(full)

    def _download_file(self, path_str):
        """Download route: /api/download/<id>"""
        from src.tools.download import get as get_download
        clean = path_str.rstrip("/")
        dl_id = clean.split("/")[-1]
        if not dl_id:
            return self._err("missing download id")
        file_path = get_download(dl_id)
        if not file_path:
            return self._err("download not found or expired", 404)
        if not os.path.exists(file_path):
            return self._err("file no longer exists", 404)
        self._send_file(file_path)

    def _send_file(self, file_path):
        """Stream a file as HTTP download response."""
        import mimetypes
        fsize = os.path.getsize(file_path)
        fname = os.path.basename(file_path)
        mime, _ = mimetypes.guess_type(file_path)
        if not mime:
            mime = "application/octet-stream"
        try:
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(fsize))
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except Exception:
            traceback.print_exc()


    def _ds(self, b):
        sid = b.get("session_id","")
        if not sid:
            return self._err("session_id required")
        try:
            self.runtime.session_store.delete(sid)
            self._json({"deleted":sid})
        except ValueError as e:
            self._err(str(e), 404)
    def _rn(self, b):
        sid = b.get("session_id","")
        title = b.get("title","").strip()
        if not sid:
            return self._err("session_id required")
        if not title:
            return self._err("title required")
        try:
            self.runtime.session_store.rename(sid, title)
            self._json({"session_id":sid,"title":title})
        except ValueError as e:
            self._err(str(e), 404)

    def _up(self, b):
        fn = b.get("filename","")
        data = b.get("data","")
        sid = b.get("session_id","")
        s = self.runtime.session_store.get(sid) if sid else self.runtime.session_store.get_active()
        if not s:
            return self._err("session not found", 404)
        if not fn or not data:
            return self._err("filename + data required")
        sf = re.sub(r'[<>:"/\\|?*]','_',fn)
        try:
            c = base64.b64decode(data)
        except:
            return self._err("invalid base64")
        if len(c) > 5*1024*1024:
            return self._err(">5MB")
        aid = uuid4().hex[:8]
        open(os.path.join(_adir(s.session_id), f"{aid}-{sf}"), "wb").write(c)
        m = _aload(s.session_id)
        e = {"id":aid,"filename":sf,"size":len(c),"type":fn.split(".")[-1] if "." in fn else"unknown","uploaded_at":datetime.now().isoformat()}
        m.append(e)
        _asave(s.session_id, m)
        self._json(e)

    def _araw(self, q):
        """Read attachment content for preview (supports txt/docx/pdf)."""
        sid = q.get("session_id",[None])[0]
        aid = q.get("id",[None])[0]
        if not sid or not aid:
            return self._err("session_id and id required")
        meta = _aload(sid)
        entry = next((e for e in meta if e["id"] == aid), None)
        if not entry:
            return self._err("attachment not found", 404)
        path = os.path.join(_adir(sid), f"{aid}-{entry['filename']}")
        if not os.path.exists(path):
            return self._err("file not found", 404)
        try:
            if is_binary(path):
                return self._err("binary file cannot preview", 400)
            content = read_text(path)
            ext = entry["filename"].split(".")[-1] if "." in entry["filename"] else ""
            self._json({"filename": entry["filename"], "content": content, "ext": ext, "size": len(content)})
        except PermissionError:
            self._err("permission denied", 403)
        except Exception as e:
            self._err(str(e), 500)

    def _adel(self, b):
        """Delete an attachment."""
        sid = b.get("session_id","")
        aid = b.get("id","")
        if not sid or not aid:
            return self._err("session_id and id required")
        meta = _aload(sid)
        entry = next((e for e in meta if e["id"] == aid), None)
        if entry:
            path = os.path.join(_adir(sid), f"{aid}-{entry['filename']}")
            try: os.remove(path)
            except: pass
        meta = [e for e in meta if e["id"] != aid]
        _asave(sid, meta)
        self._json({"deleted": aid})

    def _sc(self, b):
        content = b.get("content","").strip()
        st = b.get("schedule_type","once")
        config = b.get("schedule_config",{})
        sid = b.get("session_id","default")
        if not content:
            return self._err("content required")
        if not self.runtime.session_store.get(sid):
            return self._err(f"session not found: {sid}", 404)
        try:
            task = self.scheduler_store.create(content, st, config, sid)
        except ValueError as e:
            return self._err(str(e))
        self._json({"task_id":task.task_id,"next_run":task.next_run,"status":task.status,"session_id":sid})
    def _sl(self):
        tasks = self.scheduler_store.list_all()
        self._json({"tasks":[{"task_id":t.task_id,"content":t.content,"schedule_type":t.schedule_type,"schedule_config":t.schedule_config,"next_run":t.next_run,"status":t.status,"session_id":t.session_id,"execution_history":t.execution_history,"created_at":t.created_at} for t in tasks]})
    def _sx(self, b):
        tid = b.get("task_id","")
        try:
            self.scheduler_store.cancel(tid)
            self._json({"cancelled":tid,"note":"cancelled"})
        except ValueError as e:
            self._err(str(e), 404)
    def _sd(self, b):
        tid = b.get("task_id","")
        self.scheduler_store.delete(tid)
        self._json({"deleted":tid,"note":"deleted"})
    def _ws(self, b):
        path = b.get("path", "")
        if not path:
            return self._err("path required")
        try:
            self.workspace.set(path)
            return self._json({"workspace": self.workspace.get(), "info": self.workspace.info()})
        except ValueError as e:
            return self._err(str(e), 400)

    def _sh_start(self, sid):
        """启动 shell 会话。"""
        ws, err = __import__("src.tools.shell", fromlist=["_get_workspace"])._get_workspace()
        if err: return self._err(err, 400)
        cwd = self.workspace.get() if self.workspace and self.workspace.is_set() else ws
        key = sid or "default"
        try:
            shell = ShellSession()
            result = shell.start(cwd)
            set_shell(key, shell)
            self._json({"status": "started", "cwd": cwd, "session_id": key})
        except Exception as e:
            self._err(str(e), 500)

    def _sh_run(self, sid, cmd):
        """在 shell 中执行命令。"""
        if not cmd: return self._err("command required", 400)
        key = sid or "default"
        shell = get_shell(key)
        if not shell:
            # 自动启动 shell
            ws, err = __import__("src.tools.shell", fromlist=["_get_workspace"])._get_workspace()
            if err: return self._err(err, 400)
            cwd = self.workspace.get() if self.workspace and self.workspace.is_set() else ws
            shell = ShellSession()
            shell.start(cwd)
            set_shell(key, shell)
        result, err = shell.run(cmd)
        if err: return self._err(err, 500)
        cwd_after, _ = shell.pwd()
        self._json({
            "success": result["success"],
            "command": result["command"],
            "exit_code": result["exit_code"],
            "stdout": result.get("stdout", ""),
            "stderr": result.get("stderr", ""),
            "timed_out": result.get("timed_out", False),
            "truncated": result.get("truncated", False),
            "cwd": cwd_after,
        })

    def _shs(self, sid):
        """查询 shell 状态。"""
        key = sid or "default"
        shell = get_shell(key)
        if not shell:
            return self._json({"active": False, "cwd": "", "session_id": key})
        cwd, _ = shell.pwd() if shell.alive else ("", "stopped")
        self._json({
            "active": shell.alive,
            "cwd": cwd,
            "session_id": key,
        })

    def _sh_stop(self, sid):
        """停止 shell 会话。"""
        key = sid or "default"
        stop_shell(key)
        self._json({"status": "stopped", "session_id": key})

    def _ml(self):
        """列出所有长期记忆。"""
        import traceback
        try:
            mem_store = self.runtime.memory_store
            items = mem_store.list_all()
            result = []
            for m in items:
                d = {"memory_id": m.memory_id, "content": m.content, "created_at": m.created_at}
                if hasattr(m, 'updated_at'):
                    d["updated_at"] = m.updated_at
                result.append(d)
            self._json({"memories": result})
        except Exception as e:
            traceback.print_exc()
            self._err(str(e), 500)

    def _ma(self, b):
        """添加长期记忆。"""
        content_text = b.get("content", "").strip()
        if not content_text:
            return self._err("content required")
        try:
            mem = self.runtime.memory_store.add(content_text)
            self._json({"memory_id": mem.memory_id, "content": mem.content})
        except Exception as e:
            self._err(str(e), 500)

    def _md(self, b):
        """删除长期记忆。"""
        mid = b.get("memory_id", "").strip()
        if not mid:
            return self._err("memory_id required")
        try:
            self.runtime.memory_store.delete(mid)
            self._json({"deleted": mid})
        except ValueError as e:
            self._err(str(e), 404)
        except Exception as e:
            self._err(str(e), 500)


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    """Multi-threaded HTTP server to handle concurrent requests."""
    daemon_threads = True

def main():
    p = argparse.ArgumentParser()
    p.add_argument("-p","--port",type=int,default=8765)
    p.add_argument("-m","--model",type=str,default=DEFAULT_MODEL)
    p.add_argument("-w","--workspace",type=str,default="")
    args = p.parse_args()
    print(f"[gw] http://localhost:{args.port} model={args.model}")
    workspace = WorkspaceManager()
    if args.workspace:
        try:
            workspace.set(args.workspace)
            print(f"[gw] workspace: {args.workspace}")
        except ValueError as e:
            print(f"[gw] WARN: {e}")
    runtime, _ = build_runtime(args.model, workspace)
    if not runtime.session_store.list_all():
        runtime.session_store.create("default", session_id="default")
    GatewayHandler.runtime = runtime
    GatewayHandler.workspace = workspace
    sstore = SchedulerStore()
    GatewayHandler.scheduler_store = sstore
    start_scheduler(runtime, sstore)
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), GatewayHandler)
    print("[gw] Ctrl+C to stop\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[gw] stopped")

if __name__ == "__main__": main()

