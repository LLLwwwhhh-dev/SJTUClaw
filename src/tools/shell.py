"""Shell tools: new_shell + run_command. 持久 shell session, workspace 约束。"""

import subprocess, threading, time, os, re

_SHELL = None
_SHELL_LOCK = threading.Lock()

def _get_workspace():
    from src.workspace import WorkspaceManager
    wm = WorkspaceManager()
    if not wm.is_set(): return None, "workspace 未设置"
    return wm.get(), None

def handler_new(args: dict) -> str:
    global _SHELL
    ws, err = _get_workspace()
    if err: return f"[new_shell] 失败: {err}"
    cwd = args.get("cwd", ".")
    if os.path.isabs(cwd):
        return "[new_shell] 失败: cwd 必须是相对路径"
    try:
        wm = __import__("src.workspace", fromlist=["WorkspaceManager"]).WorkspaceManager()
        full = wm.resolve(cwd)
        if not os.path.isdir(full): return f"[new_shell] 失败: 目录不存在: {cwd}"
    except ValueError as e: return f"[new_shell] 失败: {e}"
    with _SHELL_LOCK:
        if _SHELL: _SHELL.stop()
        _SHELL = ShellSession()
        return _SHELL.start(full)

def handler_run(args: dict) -> str:
    global _SHELL
    command = args.get("command", "").strip()
    if not command: return "[run_command] 失败: command 必填"
    with _SHELL_LOCK:
        if not _SHELL: return "[run_command] 失败: 无活跃 shell, 请先调用 new_shell"
        ws, err = _get_workspace()
        if err: return f"[run_command] 失败: {err}"
        cwd_before, cerr = _SHELL.pwd()
        if cerr: return f"[run_command] 失败: {cerr}"
        wm = __import__("src.workspace", fromlist=["WorkspaceManager"]).WorkspaceManager()
        try: wm.resolve(cwd_before)
        except ValueError: return f"[run_command] 失败: shell 已离开 workspace ({cwd_before})"
        result, err = _SHELL.run(command)
        if err: return f"[run_command] 失败: {err}"
        cwd_after, _ = _SHELL.pwd()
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
            cwd=cwd, text=True, bufsize=1)
        self._cwd = cwd
        threading.Thread(target=reader, args=(self.proc.stdout,), daemon=True).start()
        threading.Thread(target=reader, args=(self.proc.stderr,), daemon=True).start()
        return f"Shell started in {cwd}"

    def run(self, command, timeout=30):
        marker = f"__MARK_{id(self)}"
        self._done = False; self._output = []

        try:
            self.proc.stdin.write(f"{command}\necho {marker}$?\necho __SHELL_END__\n")
            self.proc.stdin.flush()
        except Exception: self.stop(); return None, "Shell 已终止"

        start = time.time()
        while not self._done:
            if time.time() - start > timeout:
                return {"success":False, "command":command, "exit_code":-1, "stdout":"", "stderr":"", "timed_out":True, "truncated":False}, None
            time.sleep(0.1)

        with self._lock: output_text = ''.join(self._output)

        # 找 marker 位置，分离出口代码之后的输出
        exit_code = -1
        if marker in output_text:
            idx = output_text.index(marker)
            # marker 之前的是真实输出
            lines_before = output_text[:idx].rstrip()
            # marker 行: "__MARK_xxx0" 取最后一位数字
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