"""Shell tools: new_shell + run_command. 持久 shell session，支持多 session 隔离。"""

import subprocess, threading, time, os, re, select


# progress callback for streaming shell output to frontend during execution
_progress_cb = None

def set_progress_cb(cb):
    global _progress_cb
    _progress_cb = cb

def clear_progress_cb():
    global _progress_cb
    _progress_cb = None

_SHELLS: dict[str, 'ShellSession'] = {}
_SHELLS_LOCK = threading.Lock()
_DEFAULT_KEY = 'agent'  # agent 工具调用默认使用的 key

def get_shell(key: str = None):
    key = key or _DEFAULT_KEY
    with _SHELLS_LOCK:
        return _SHELLS.get(key)

def stop_shell(key: str = None):
    key = key or _DEFAULT_KEY
    with _SHELLS_LOCK:
        s = _SHELLS.pop(key, None)
        if s: s.stop()

def set_shell(key: str, shell: 'ShellSession'):
    with _SHELLS_LOCK:
        old = _SHELLS.pop(key, None)
        if old: old.stop()
        _SHELLS[key] = shell

def _get_workspace():
    from src.workspace import WorkspaceManager
    wm = WorkspaceManager()
    if not wm.is_set(): return None, "workspace 未设置"
    return wm.get(), None

def _resolve_cwd(cwd: str):
    try:
        wm = __import__("src.workspace", fromlist=["WorkspaceManager"]).WorkspaceManager()
        return wm.resolve(cwd), None
    except ValueError as e:
        return None, str(e)

def handler_new(args: dict) -> str:
    cwd = args.get("cwd", ".")
    session_id = args.get("session_id", "")
    ws, err = _get_workspace()
    if err: return f"[new_shell] 失败: {err}"
    full, rerr = _resolve_cwd(cwd)
    if rerr: return f"[new_shell] 失败: {rerr}"
    if not os.path.isdir(full): return f"[new_shell] 失败: 目录不存在: {cwd}"
    key = session_id if session_id else _DEFAULT_KEY
    shell = ShellSession()
    result = shell.start(full)
    set_shell(key, shell)
    return result

def handler_run(args: dict) -> str:
    command = args.get("command", "").strip()
    if not command: return "[run_command] 失败: command 必填"
    session_id = args.get("session_id", "")
    key = session_id if session_id else _DEFAULT_KEY
    shell = get_shell(key)
    if not shell: return "[run_command] 失败: 无活跃 shell, 请先调用 new_shell"
    ws, err = _get_workspace()
    if err: return f"[run_command] 失败: {err}"
    cwd_before, cerr = shell.pwd()
    if cerr: return f"[run_command] 失败: {cerr}"
    try:
        wm = __import__("src.workspace", fromlist=["WorkspaceManager"]).WorkspaceManager()
        wm.resolve(cwd_before)
    except ValueError:
        return f"[run_command] 失败: shell 已离开 workspace ({cwd_before})"
    result, err = shell.run(command)
    if err: return f"[run_command] 失败: {err}"
    if isinstance(result, dict) and result.get("timed_out"):
        return f"[run_command] 超时: shell 已被终止，请重新调用 new_shell 再试（命令: {command[:100]}）"
    cwd_after, _ = shell.pwd()
    parts = [
        f"[run_command] {'成功' if result['success'] else '失败'} command: {result['command']} cwd: {cwd_after}",
        f"exit_code: {result['exit_code']} {'[超时]' if result.get('timed_out') else ''} {'[截断]' if result.get('truncated') else ''}",
    ]
    if result.get("stdout"): parts.append(f"\nstdout:\n{result['stdout']}")
    if result.get("stderr"): parts.append(f"\nstderr:\n{result['stderr']}")
    return "\n".join(parts)


class ShellSession:
    def __init__(self):
        self.proc = None; self._done = False; self._output = []
        self._lock = threading.Lock(); self._cwd = ""

    def start(self, cwd):
        self._output = []; self._done = False
        def reader(stream):
            for line in iter(stream.readline, ''):
                with self._lock: self._output.append(line)
                if '__SHELL_END__' in line: self._done = True
        self.proc = subprocess.Popen(
            ['/bin/bash', '--norc'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=cwd, text=True, bufsize=0)
        self._cwd = cwd
        threading.Thread(target=reader, args=(self.proc.stdout,), daemon=True).start()
        threading.Thread(target=reader, args=(self.proc.stderr,), daemon=True).start()
        # send newline to trigger bash prompt output
        try: self.proc.stdin.write("\n"); self.proc.stdin.flush()
        except: pass
        return f"Shell started in {cwd}"

    def run(self, command, timeout=60):
        marker = f"__MARK_{id(self)}"
        self._done = False; self._output = []

        # drain residual pipe data from previous (possibly timed-out) command
        try:
            while True:
                r, _, _ = select.select([self.proc.stdout, self.proc.stderr], [], [], 0.05)
                if not r: break
                for s in r:
                    try:
                        data = s.read(4096)
                        if data: self._output.append(data)
                    except: pass
        except: pass
        self._output = []

        try:
            self.proc.stdin.write(f"{command}\necho {marker}$?\necho __SHELL_END__\n")
            self.proc.stdin.flush()
        except Exception: self.stop(); return None, "Shell 已终止"

        start = time.time()
        elapsed_start = start
        while not self._done:
            elapsed = time.time() - start
            if elapsed > timeout:
                if _progress_cb:
                    _progress_cb("run_command", "running", f"timeout after {timeout}s — killing shell")
                self.stop()
                return {"success":False, "command":command, "exit_code":-1, "stdout":"", "stderr":"shell killed after timeout", "timed_out":True, "truncated":False}, None
            if _progress_cb:
                with self._lock:
                    cur_out = "".join(self._output)
                preview = (cur_out[-100:] if len(cur_out) > 100 else cur_out) or "waiting for output..."
                _progress_cb("run_command", "running", f"[{int(elapsed)}s] {preview}")
            time.sleep(1)

        with self._lock: output_text = ''.join(self._output)

        exit_code = -1
        if marker in output_text:
            idx = output_text.index(marker)
            lines_before = output_text[:idx].rstrip()
            marker_rest = output_text[idx+len(marker):]
            m = re.match(r'(\d+)', marker_rest)
            if m: exit_code = int(m.group(1))
            output_text = lines_before

        output_text = output_text.replace('__SHELL_END__', '').strip()
        stdout = output_text[:5000]; truncated = len(output_text) > 5000

        return {"success":exit_code==0, "command":command, "exit_code":exit_code,
                "stdout":stdout, "stderr":"", "timed_out":False, "truncated":truncated}, None

    def pwd(self):
        if not self.proc: return "", "无 shell"
        result, err = self.run("pwd", timeout=5)
        if err: return "", err
        return result.get("stdout", "").strip(), None

    def stop(self):
        if self.proc:
            try: self.proc.kill(); self.proc.wait(timeout=2)
            except: pass
            self.proc = None

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None
